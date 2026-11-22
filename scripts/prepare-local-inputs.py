#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reconstruct all local private inputs into $SOURCE for PixelOS seventeen on rothko:
  1. Device prebuilts (IMS / audio / modem) -> device/xiaomi/rothko/prebuilts/
  2. Vendor / ODM proprietary blobs (CN GMS excluded, all binary fixups applied) -> vendor/xiaomi/rothko/
  3. Kernel image, DTB, DTBO, IKCONFIG, and kernel modules -> device/xiaomi/rothko-kernel/
  4. LHDC headers (EvoX-LHDC) + stock BT APEX encoder .so files -> external/liblhdc/

Supports:
  --hash-mode strict   Enforce exact OS3.0.307.0.WNNCNXM SHA256 locks.
  --hash-mode relaxed  Allow newer compatible firmware (e.g. OS3.0.308.0.WNNCNXM)
                       while still running every binary/symbol/ELF fixup with its
                       internal pattern assertions and strict LHDC header checks.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

EXCLUDED_CN_GMS = {
    "product/etc/permissions/cn.google.services.xml",
    "product/priv-app/GmsCore/GmsCore.apk",
    "product/priv-app/GooglePlayServicesUpdater/GooglePlayServicesUpdater.apk",
    "system_ext/priv-app/GoogleServicesFramework/GoogleServicesFramework.apk",
}

LHDC_HEADERS_REPO = "https://github.com/EvoX-LHDC/external_liblhdc.git"
LHDC_HEADERS_COMMIT = "7add548047836e7ee711babb8cd138751ac69654"
LHDC_LIBS = ("liblhdc.so", "liblhdcBT_enc.so", "liblhdcv5.so", "liblhdcv5BT_enc.so")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def safe_rel(value: str) -> Path:
    p = PurePosixPath(value)
    if p.is_absolute() or ".." in p.parts or str(p) in ("", "."):
        raise ValueError(f"Unsafe relative path: {value}")
    return Path(str(p))


def copy_file_with_mode(src: Path, dst: Path, mode: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink():
        dst.unlink()
    if dst.is_file() and sha256_file(src) == sha256_file(dst):
        dst.chmod(mode)
        return
    tmp = dst.with_name(f".{dst.name}.tmp")
    shutil.copyfile(src, tmp)
    tmp.chmod(mode)
    tmp.replace(dst)


def populate_device_prebuilts(source: Path, stock_dump: Path, hash_mode: str) -> None:
    device = source / "device/xiaomi/rothko"
    patchelf = source / "prebuilts/extract-tools/linux-x86/bin/patchelf-0_18"
    if not patchelf.is_file():
        sys_pe = shutil.which("patchelf")
        if not sys_pe:
            raise FileNotFoundError(f"patchelf not found at {patchelf} or on PATH")
        patchelf = Path(sys_pe)

    manifest = json.loads((device / "device-prebuilts.json").read_text())
    print(f"==> [1/4] Preparing {len(manifest['files'])} device prebuilts (mode={hash_mode})...")

    if hash_mode == "strict":
        with tempfile.TemporaryDirectory(prefix="rothko-dev-stage-") as td:
            stage = Path(td) / "device"
            subprocess.run(
                [
                    sys.executable,
                    str(device / "extract-device-prebuilts.py"),
                    "--stock-dump",
                    str(stock_dump),
                    "--patchelf",
                    str(patchelf),
                    "--output",
                    str(stage),
                ],
                check=True,
            )
            for row in manifest["files"]:
                rel = safe_rel(row["destination"])
                copy_file_with_mode(stage / rel, device / rel, int(row["mode"], 8))
        print(f"    Verified and populated {len(manifest['files'])} strict device prebuilts.")
        return

    # Relaxed mode (e.g. 308): copy from stock_dump, apply exact patchelf_steps, populate device/prebuilts/
    changed = 0
    for row in manifest["files"]:
        src = (stock_dump / safe_rel(row["source"])).resolve(strict=True)
        if not src.is_relative_to(stock_dump) or not src.is_file():
            raise ValueError(f"Device prebuilt source missing or escapes stock_dump: {row['source']}")
        if sha256_file(src) != row["source_sha256"]:
            changed += 1
        dst = device / safe_rel(row["destination"])
        mode = int(row["mode"], 8)
        steps = row.get("patchelf_steps", [])
        if not steps:
            copy_file_with_mode(src, dst, mode)
        else:
            with tempfile.TemporaryDirectory(prefix="rothko-pe-") as td:
                work = Path(td) / dst.name
                shutil.copyfile(src, work)
                for step in steps:
                    subprocess.run([str(patchelf), *step, str(work)], check=True)
                copy_file_with_mode(work, dst, mode)
    print(f"    Populated {len(manifest['files'])} device prebuilts ({changed} differed from 307 baseline).")


def populate_vendor_blobs(
    repo_root: Path,
    source: Path,
    stock_dump: Path,
    apex_input: Path | None,
    hash_mode: str,
) -> None:
    device = source / "device/xiaomi/rothko"
    vendor = source / "vendor/xiaomi/rothko"
    extract_utils_dir = source / "tools/extract-utils"
    if not extract_utils_dir.is_dir():
        raise FileNotFoundError(f"tools/extract-utils not found at {extract_utils_dir}")

    print(f"==> [2/4] Extracting vendor/ODM proprietary blobs via extract-utils (mode={hash_mode})...")
    expected_lock = json.loads((repo_root / "integration-metadata/vendor-payload-lock.json").read_text())["files"]
    expected_lock = {k: v for k, v in expected_lock.items() if k not in EXCLUDED_CN_GMS}

    with tempfile.TemporaryDirectory(prefix="rothko-vendor-stage-") as td:
        stage = Path(td) / "vendor"
        stage.mkdir(parents=True, exist_ok=False)

        # Load extract_utils + device/xiaomi/rothko/extract-files.py in-process
        sys.path.insert(0, str(extract_utils_dir))
        sys.path.insert(0, str(device))
        import extract_utils.tools as eu_tools
        from extract_utils.source import DiskSource

        # Ensure extract_utils uses $SOURCE/prebuilts/extract-tools
        eu_tools.android_root = str(source)

        spec = importlib.util.spec_from_file_location("rothko_extract_files", device / "extract-files.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        eu_mod = mod.module

        # Point output into temporary stage directory
        eu_mod.vendor_path = str(stage)
        eu_mod.device_path = str(device)
        eu_mod.parse(regenerate=False, section=None)

        pf = eu_mod.proprietary_files
        selected = {f.dst for f in pf.file_list.files}
        if hash_mode == "strict" and selected != set(expected_lock):
            missing = set(expected_lock) - selected
            extra = selected - set(expected_lock)
            raise ValueError(f"Strict mode file list mismatch (missing={len(missing)}, extra={len(extra)})")

        apex_resolved = apex_input.resolve(strict=True) if apex_input else None

        class GuardedDiskSource(DiskSource):
            def _copy_file_path(self, path, target):
                if not (stock_dump / path).is_file():
                    return False
                cand = (stock_dump / path).resolve()
                allowed_apex = apex_resolved is not None and path.startswith("apex/") and cand.is_relative_to(apex_resolved)
                if not cand.is_relative_to(stock_dump) and not allowed_apex:
                    raise ValueError(f"Source copy escapes stock_dump: {path}")
                return super()._copy_file_path(path, target)

        src_obj = GuardedDiskSource(str(stock_dump))
        ok = eu_mod.process(
            src_obj,
            kang=False,
            no_cleanup=False,
            extract_factory=False,
            section=None,
            allow_prohibited_files=False,
        )
        if not ok:
            raise RuntimeError("extract-utils reported missing vendor payloads")

        eu_mod.write_makefiles(legacy=False, extract_factory=False)

        # Verify hashes in strict mode; count diffs in relaxed mode
        changed = 0
        payload_modes = json.loads((vendor / "payload-modes.json").read_text())
        for rel_dst in sorted(selected):
            staged_file = stage / "proprietary" / safe_rel(rel_dst)
            if not staged_file.is_file():
                raise RuntimeError(f"Expected extracted vendor file missing: {rel_dst}")
            digest = sha256_file(staged_file)
            exp = expected_lock.get(rel_dst)
            if exp and digest != exp:
                if hash_mode == "strict":
                    raise RuntimeError(f"Strict hash mismatch for vendor payload: {rel_dst}")
                changed += 1
            mode_str = payload_modes.get("proprietary/" + rel_dst)
            mode = int(mode_str, 8) if mode_str else (staged_file.stat().st_mode & 0o777)
            copy_file_with_mode(staged_file, vendor / "proprietary" / safe_rel(rel_dst), mode)

        # In strict mode also check generated makefiles match our staged vendor makefiles
        for mk_name in ("Android.bp", "Android.mk", "rothko-vendor.mk", "BoardConfigVendor.mk"):
            gen_path = stage / mk_name
            ref_path = vendor / mk_name
            if gen_path.is_file() and ref_path.is_file():
                if sha256_file(gen_path) != sha256_file(ref_path):
                    if hash_mode == "strict":
                        raise RuntimeError(f"Generated vendor metadata differs from repo reference: {mk_name}")
                    print(f"    NOTE: Regenerated {mk_name} differs slightly from 307 reference; keeping repo version.")

    print(f"    Populated {len(selected)} vendor/ODM payloads ({changed} differed from 307 baseline).")


def populate_kernel_artifacts(
    source: Path,
    stock_dump: Path,
    stock_artifacts: Path,
    stock_images: Path,
    hash_mode: str,
) -> None:
    kernel_dir = source / "device/xiaomi/rothko-kernel"
    recipe = json.loads((kernel_dir / "extraction-recipe.json").read_text())
    roots = {"dump": stock_dump, "artifacts": stock_artifacts, "images": stock_images}
    print(f"==> [3/4] Populating kernel artifacts into {kernel_dir} (mode={hash_mode})...")

    if hash_mode == "strict":
        for row in recipe["files"]:
            src = (roots[row["input"]] / safe_rel(row["source"])).resolve(strict=True)
            if sha256_file(src) != row["sha256"] or src.stat().st_size != row["bytes"]:
                raise ValueError(f"Strict kernel input mismatch: {row['path']}")
            copy_file_with_mode(src, kernel_dir / safe_rel(row["path"]), int(row["mode"], 8))
        print(f"    Verified and populated {len(recipe['files'])} strict kernel artifacts.")
        return

    # Relaxed mode: copy fixed core artifacts + sync entire module directories so modules.load matches *.ko
    core_map = [
        (stock_artifacts / "boot/kernel", kernel_dir / "Image.lz4", 0o644),
        (stock_artifacts / "vendor_boot/dtb", kernel_dir / "dtb/rothko.dtb", 0o644),
        (stock_images / "dtbo.img", kernel_dir / "dtbo.img", 0o644),
        (stock_artifacts / "kernel-config.txt", kernel_dir / "kernel.config", 0o644),
    ]
    for src, dst, mode in core_map:
        if not src.is_file():
            raise FileNotFoundError(f"Missing required kernel artifact: {src}")
        copy_file_with_mode(src, dst, mode)

    module_dirs = [
        (stock_artifacts / "vendor_boot/vendor_ramdisk00-files/lib/modules", kernel_dir / "vendor_ramdisk"),
        (stock_dump / "vendor_dlkm/lib/modules", kernel_dir / "vendor_dlkm"),
        (stock_dump / "system_dlkm/lib/modules", kernel_dir / "system_dlkm"),
    ]
    total_mod_files = 0
    for src_dir, dst_dir in module_dirs:
        if not src_dir.is_dir():
            raise FileNotFoundError(f"Missing kernel module directory: {src_dir}")
        if dst_dir.exists():
            shutil.rmtree(dst_dir)
        dst_dir.mkdir(parents=True, exist_ok=True)
        for item in sorted(src_dir.rglob("*")):
            if item.is_file():
                # Flatten nested kernel-version subdirs if present (e.g. lib/modules/6.1.xx/*.ko -> *.ko)
                copy_file_with_mode(item, dst_dir / item.name, 0o644)
                total_mod_files += 1

    print(f"    Populated 4 core kernel artifacts + {total_mod_files} kernel module/metadata files.")


def populate_lhdc_inputs(repo_root: Path, source: Path, stock_bt_lib64: Path, hash_mode: str) -> None:
    lhdc_meta = repo_root / "integration-metadata/lhdc"
    lhdc_dst = source / "external/liblhdc"
    print(f"==> [4/4] Staging LHDC Bluetooth APEX inputs -> {lhdc_dst} (mode={hash_mode})...")

    expected_sums: dict[str, str] = {}
    for line in (lhdc_meta / "SHA256SUMS").read_text().splitlines():
        line = line.strip()
        if line:
            digest, rel = line.split(None, 1)
            expected_sums[rel] = digest

    # Fast path if already staged and valid
    if lhdc_dst.is_dir():
        all_ok = True
        for rel, exp in expected_sums.items():
            p = lhdc_dst / rel
            if not p.is_file():
                all_ok = False
                break
            if (hash_mode == "strict" or not rel.startswith("lib64/")) and sha256_file(p) != exp:
                all_ok = False
                break
        if all_ok:
            print("    Existing external/liblhdc verified; retaining.")
            return
        shutil.rmtree(lhdc_dst)

    with tempfile.TemporaryDirectory(prefix=".rothko-lhdc-", dir=str(source / "external")) as td:
        tmp = Path(td)
        staged = tmp / "staged"
        (staged / "lib64").mkdir(parents=True, exist_ok=True)
        headers_repo = tmp / "headers"
        subprocess.run(["git", "init", "-q", str(headers_repo)], check=True)
        subprocess.run(
            ["git", "-C", str(headers_repo), "fetch", "--depth=1", LHDC_HEADERS_REPO, LHDC_HEADERS_COMMIT],
            check=True,
        )
        tar_path = tmp / "headers.tar"
        subprocess.run(
            ["git", "-C", str(headers_repo), "archive", "-o", str(tar_path), "FETCH_HEAD", "inc", "include"],
            check=True,
        )
        subprocess.run(["tar", "-xf", str(tar_path), "-C", str(staged)], check=True)
        shutil.copy2(lhdc_meta / "Android.bp", staged / "Android.bp")

        for lib in LHDC_LIBS:
            src_lib = stock_bt_lib64 / lib
            if not src_lib.is_file():
                raise FileNotFoundError(f"Missing LHDC encoder library: {src_lib}")
            copy_file_with_mode(src_lib, staged / "lib64" / lib, 0o644)

        for rel, exp in expected_sums.items():
            p = staged / rel
            if not p.is_file():
                raise FileNotFoundError(f"Missing staged LHDC file: {rel}")
            actual = sha256_file(p)
            if actual != exp:
                if hash_mode == "strict" or not rel.startswith("lib64/"):
                    raise ValueError(f"LHDC SHA256 mismatch for {rel}: {actual} != {exp}")
                print(f"    NOTE (relaxed): {rel} differs from 307 ({actual[:16]}... != {exp[:16]}...)")

        shutil.move(str(staged), str(lhdc_dst))
    print("    Staged external/liblhdc successfully.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True, help="PixelOS Android source root ($SOURCE)")
    parser.add_argument("--stock-root", type=Path, help="Unpacked stock root containing dump/, artifacts/, images/, bt-lib64/")
    parser.add_argument("--stock-dump", type=Path, help="Override STOCK_DUMP path")
    parser.add_argument("--stock-artifacts", type=Path, help="Override STOCK_ARTIFACTS path")
    parser.add_argument("--stock-images", type=Path, help="Override STOCK_IMAGES path")
    parser.add_argument("--stock-bt-lib64", type=Path, help="Override STOCK_BT_LIB64 path")
    parser.add_argument("--apex-input", type=Path, help="Explicit external com.android.vndk.v34 path if symlinked outside dump/")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--hash-mode", choices=("strict", "relaxed"), default="relaxed")
    args = parser.parse_args()

    repo = args.repo_root.resolve(strict=True)
    source = args.source_root.resolve(strict=True)

    if args.stock_root:
        root = args.stock_root.resolve(strict=True)
        stock_dump = (args.stock_dump or (root / "dump")).resolve(strict=True)
        stock_artifacts = (args.stock_artifacts or (root / "artifacts")).resolve(strict=True)
        stock_images = (args.stock_images or (root / "images")).resolve(strict=True)
        stock_bt_lib64 = (args.stock_bt_lib64 or (root / "bt-lib64")).resolve(strict=True)
    else:
        for req in ("stock_dump", "stock_artifacts", "stock_images", "stock_bt_lib64"):
            if getattr(args, req) is None:
                parser.error("Provide either --stock-root or all four --stock-* arguments")
        stock_dump = args.stock_dump.resolve(strict=True)
        stock_artifacts = args.stock_artifacts.resolve(strict=True)
        stock_images = args.stock_images.resolve(strict=True)
        stock_bt_lib64 = args.stock_bt_lib64.resolve(strict=True)

    populate_device_prebuilts(source, stock_dump, args.hash_mode)
    populate_vendor_blobs(repo, source, stock_dump, args.apex_input, args.hash_mode)
    populate_kernel_artifacts(source, stock_dump, stock_artifacts, stock_images, args.hash_mode)
    populate_lhdc_inputs(repo, source, stock_bt_lib64, args.hash_mode)

    print("\nAll private stock inputs reconstructed cleanly. Do NOT commit extracted payloads.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
