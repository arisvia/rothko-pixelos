#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify and reconstruct all local OS3.0.308.0.WNNCNXM private inputs into $SOURCE:
  1. Device prebuilts (IMS / audio / modem) -> device/xiaomi/rothko/prebuilts/
  2. Vendor / ODM proprietary blobs (CN GMS excluded, all fixups applied) -> vendor/xiaomi/rothko/
  3. Kernel image, DTB, DTBO, IKCONFIG, and kernel modules -> device/xiaomi/rothko-kernel/
  4. LHDC headers (EvoX-LHDC) + stock BT APEX encoder .so files -> external/liblhdc/

Modes:
  --verify-only   Validate all 4,420 raw stock inputs, modules.load* lists,
                  binary/regex/beauty fixups, and changed-ELF DT_NEEDED entries
                  against OS3.0.308.0.WNNCNXM without touching $SOURCE.
  (default)       Extract and strictly verify all inputs into --source-root.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

TARGET_FIRMWARE = "OS3.0.308.0.WNNCNXM"
LHDC_HEADERS_REPO = "https://github.com/EvoX-LHDC/external_liblhdc.git"
LHDC_HEADERS_COMMIT = "7add548047836e7ee711babb8cd138751ac69654"
LHDC_LIBS = ("liblhdc.so", "liblhdcBT_enc.so", "liblhdcv5.so", "liblhdcv5BT_enc.so")

REGEX_FIXUP_SPECS = [
    (
        "vendor/etc/init/android.hardware.sensors-service-multihal-rothko.rc",
        "sensors_multihal_rc_regex",
        [(r"/vendor/bin/hw/android\.hardware\.sensors-service\.multihal(?=\s|$)", "/vendor/bin/hw/android.hardware.sensors-service.multihal-rothko")],
    ),
    (
        "odm/etc/init/vendor.xiaomi.hw.touchfeature-service.rc",
        "touchfeature_rc_regex",
        [
            (r"\nservice toucheventcheck[\s\S]*\Z", "\n"),
            (r"(?m)^    (?:wait /dev/kmsg|start touch-kmsg-init-sh)\n", ""),
        ],
    ),
    (
        "odm/etc/vintf/manifest/vendor.xiaomi.hardware.vibratorfeature.service.xml",
        "vibrator_vintf_regex",
        [("IVibrator/vibratorfeature", "IVibrator/default")],
    ),
    (
        "vendor/etc/vintf/manifest/manifest_media_c2_V1_2_default.xml",
        "dolby_c2_vintf_regex",
        [(r"(?m)^[ \t]*<fqname>@1\.0::IComponentStore/dolby</fqname>\r?\n", "")],
    ),
    (
        "odm/etc/init/vendor.novatek.hardware.visdisplaysrv-service.rc",
        "visdisplaysrv_rc_regex",
        [
            (r"\r\n", "\n"),
            (r"(?m)^    ##disabled\r?$", "    disabled"),
            ("chmod 0666 /dev/vis_display_spidev", "chmod 0660 /dev/vis_display_spidev"),
        ],
    ),
]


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


def resolve_stock_file(path: Path, root: Path) -> Path:
    """Resolve symlinks and Windows Cygwin `!<symlink>` stubs safely within root."""
    root_resolved = root.resolve(strict=True)
    cur = path
    for _ in range(5):
        if cur.is_symlink():
            target = os.readlink(cur)
            cur = (root_resolved / target.lstrip("/")) if target.startswith("/") else (cur.parent / target)
            cur = cur.resolve(strict=True)
            continue
        if not cur.is_file():
            raise FileNotFoundError(f"Stock file missing: {cur}")
        with cur.open("rb") as f:
            head = f.read(10)
        if head != b"!<symlink>":
            resolved = cur.resolve(strict=True)
            if not resolved.is_relative_to(root_resolved):
                raise ValueError(f"Resolved path escapes root ({root_resolved}): {resolved}")
            return resolved
        raw = cur.read_bytes()[10:]
        if raw.startswith(b"\xff\xfe"):
            target = raw[2:].decode("utf-16-le").rstrip("\x00")
        else:
            target = raw.decode("utf-8", errors="replace").rstrip("\x00")
        cur = (root_resolved / target.lstrip("/")) if target.startswith("/") else (cur.parent / target)
        cur = cur.resolve(strict=True)
    raise RuntimeError(f"Too many symlink hops resolving {path}")


def read_elf64_dynamic(path: Path) -> tuple[str | None, list[str], bytes]:
    data = path.read_bytes()
    if data[:6] != b"\x7fELF\x02\x01":
        raise ValueError(f"Expected little-endian ELF64: {path}")
    e_shoff = struct.unpack_from("<Q", data, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    secs = [struct.unpack_from("<IIQQQQIIQQ", data, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr = secs[e_shstrndx]
    shstr_bytes = data[shstr[4] : shstr[4] + shstr[5]]
    named = {shstr_bytes[s[0] :].split(b"\x00", 1)[0]: s for s in secs}
    dyn = named.get(b".dynamic")
    dynstr = named.get(b".dynstr")
    if not dyn or not dynstr:
        raise ValueError(f"Missing .dynamic/.dynstr sections in {path}")
    strtab = data[dynstr[4] : dynstr[4] + dynstr[5]]
    soname: str | None = None
    needed: list[str] = []
    for off in range(dyn[4], dyn[4] + dyn[5], 16):
        tag, val = struct.unpack_from("<qQ", data, off)
        if tag == 0:
            break
        if tag == 1:
            needed.append(strtab[val:].split(b"\x00", 1)[0].decode("utf-8", errors="replace"))
        elif tag == 14:
            soname = strtab[val:].split(b"\x00", 1)[0].decode("utf-8", errors="replace")
    return soname, needed, strtab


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


def expected_elf_rewrites(device_dir: Path, dst: str) -> dict[str, str]:
    runtime_compat = json.loads((device_dir / "stock-runtime-compat.json").read_text(encoding="utf-8"))
    repls = dict(runtime_compat.get("consumers", {}).get(dst, {}))
    if dst == "vendor/lib64/hw/audio.primary.mediatek.so":
        repls["libalsautils.so"] = "libalsautils-v34.so"
    return repls


def verify_stock_inputs(
    repo_root: Path,
    stock_root: Path,
    stock_dump: Path,
    stock_artifacts: Path,
    stock_images: Path,
    stock_bt_lib64: Path,
) -> dict:
    device_dir = repo_root / "device/xiaomi/rothko"
    vendor_dir = repo_root / "vendor/xiaomi/rothko"
    kernel_dir = repo_root / "kernel-extraction"
    meta_dir = repo_root / "integration-metadata"

    vprop = stock_dump / "vendor/build.prop"
    detected_fw = "unknown"
    if vprop.is_file():
        for line in vprop.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("ro.vendor.build.version.incremental="):
                detected_fw = line.split("=", 1)[1].strip()
                break
    if detected_fw not in ("unknown", TARGET_FIRMWARE):
        raise RuntimeError(f"Expected {TARGET_FIRMWARE}, got {detected_fw} in {vprop}")

    # 1. Device prebuilts (778)
    dev_manifest = json.loads((device_dir / "device-prebuilts.json").read_text(encoding="utf-8"))
    for row in dev_manifest["files"]:
        src = resolve_stock_file(stock_dump / safe_rel(row["source"]), stock_dump)
        actual = sha256_file(src)
        if actual != row["source_sha256"]:
            raise RuntimeError(f"Device prebuilt SHA256 mismatch for {row['source']}: {actual} != {row['source_sha256']}")

    # 2. Vendor blobs (3,057) + lockfile integrity
    provenance = json.loads((vendor_dir / "PUBLIC_PROVENANCE.json").read_text(encoding="utf-8"))
    lock = json.loads((meta_dir / "vendor-payload-lock.json").read_text(encoding="utf-8"))
    if lock.get("firmware") != TARGET_FIRMWARE:
        raise RuntimeError(f"vendor-payload-lock.json firmware mismatch: {lock.get('firmware')}")
    prov_by_dst = {row["destination"]: row for row in provenance["files"]}
    pending_elfs = lock.get("pending_patchelf_308", {})
    if (set(lock["files"]) | set(pending_elfs)) != set(prov_by_dst) or not set(lock["files"]).isdisjoint(pending_elfs):
        raise RuntimeError("vendor-payload-lock.json destination set does not match PUBLIC_PROVENANCE.json")

    for row in provenance["files"]:
        src = resolve_stock_file(stock_dump / safe_rel(row["copied_source"]), stock_dump)
        actual = sha256_file(src)
        if actual != row["stock_sha256"]:
            raise RuntimeError(f"Vendor stock SHA256 mismatch for {row['destination']}: {actual} != {row['stock_sha256']}")

    # 3. Kernel artifacts (581) + modules.load*
    recipe = json.loads((kernel_dir / "extraction-recipe.json").read_text(encoding="utf-8"))
    roots = {"dump": stock_dump, "artifacts": stock_artifacts, "images": stock_images}
    for row in recipe["files"]:
        src = resolve_stock_file(roots[row["input"]] / safe_rel(row["source"]), stock_root)
        actual = sha256_file(src)
        size = src.stat().st_size
        if actual != row["sha256"] or size != row["bytes"]:
            raise RuntimeError(f"Kernel artifact mismatch for {row['path']}: sha={actual} bytes={size}")

    mod_dirs = {
        "vendor_ramdisk": stock_artifacts / "vendor_boot/vendor_ramdisk00-files/lib/modules",
        "vendor_dlkm": stock_dump / "vendor_dlkm/lib/modules",
        "system_dlkm": stock_dump / "system_dlkm/lib/modules",
    }
    mod_loads: dict[str, dict[str, int]] = {}
    for mod_name, mod_dir in mod_dirs.items():
        present = {p.name for p in mod_dir.rglob("*") if p.is_file()}
        mod_loads[mod_name] = {}
        for load_file in ("modules.load", "modules.load.recovery"):
            matches = list(mod_dir.rglob(load_file))
            if not matches:
                continue
            entries = [
                ln.strip()
                for ln in matches[0].read_text(encoding="utf-8", errors="replace").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            missing = [e for e in entries if Path(e).name not in present]
            if missing:
                raise RuntimeError(f"Missing .ko in {mod_name}/{load_file}: {missing}")
            mod_loads[mod_name][load_file] = len(entries)

    # 4. LHDC encoders (4)
    lhdc_count = 0
    for line in (meta_dir / "lhdc/SHA256SUMS").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        exp_sha, rel_path = line.split(None, 1)
        if not rel_path.startswith("lib64/"):
            continue
        lhdc_count += 1
        src_lib = stock_bt_lib64 / rel_path.removeprefix("lib64/")
        if not src_lib.is_file() or sha256_file(src_lib) != exp_sha:
            raise RuntimeError(f"LHDC encoder mismatch or missing: {src_lib}")

    # 5. Dry-run all 6 binary fixups, 5 regex fixups, beauty fixup, and pending ELF DT_NEEDED checks
    sys.path.insert(0, str(device_dir))
    import audio_param_fixup
    import beauty_region_fixup
    import displayfeature_startup_fixup
    import nfc_manifest_fixup
    import vibrator_instance_fixup
    import allocator_v2_isolation
    import tinyxml2_isolation

    runtime_compat = json.loads((device_dir / "stock-runtime-compat.json").read_text(encoding="utf-8"))
    direct_checks = [
        ("vendor/bin/hw/vendor.xiaomi.hardware.displayfeature_aidl-service", lambda b: displayfeature_startup_fixup.transform(b)),
        ("odm/bin/hw/vendor.xiaomi.hardware.vibratorfeature.service", lambda b: vibrator_instance_fixup.adapt_instance(b)),
        ("vendor/etc/vintf/manifest/nfc-service-tms.xml", lambda b: nfc_manifest_fixup.restore(b)),
        ("vendor/etc/audio_param/HpImpedance_AudioParam.xml", lambda b: audio_param_fixup.repair(b)),
    ]
    for dst, fn in direct_checks:
        src = resolve_stock_file(stock_dump / safe_rel(prov_by_dst[dst]["copied_source"]), stock_dump)
        fn(src.read_bytes())

    with tempfile.TemporaryDirectory(prefix="rothko-fixup-verify-") as td:
        for iso_key, iso_mod in (
            ("symbol_namespace_isolation", tinyxml2_isolation),
            ("allocator_v2_symbol_isolation", allocator_v2_isolation),
        ):
            for dst in runtime_compat.get(iso_key, {}).get("targets", []):
                src = resolve_stock_file(stock_dump / safe_rel(prov_by_dst[dst]["copied_source"]), stock_dump)
                tmp_file = Path(td) / src.name
                shutil.copy2(src, tmp_file)
                iso_mod.isolate_symbols(tmp_file)

        gl_src = resolve_stock_file(stock_dump / safe_rel(prov_by_dst["odm/etc/camera/beauty/beauty_config_gl.json"]["copied_source"]), stock_dump)
        cn_src = resolve_stock_file(stock_dump / safe_rel(prov_by_dst["odm/etc/camera/beauty/beauty_config_cn.json"]["copied_source"]), stock_dump)
        beauty_dir = Path(td) / "beauty"
        beauty_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cn_src, beauty_dir / "beauty_config_cn.json")
        gl_tmp = beauty_dir / "beauty_config_gl.json"
        shutil.copy2(gl_src, gl_tmp)
        beauty_region_fixup.blob_fixup_beauty_gl_to_cn(None, None, str(gl_tmp))
        if sha256_file(gl_tmp) != sha256_file(cn_src):
            raise RuntimeError("beauty_region_fixup did not reproduce beauty_config_cn.json")

    for dst, kind, steps in REGEX_FIXUP_SPECS:
        src = resolve_stock_file(stock_dump / safe_rel(prov_by_dst[dst]["copied_source"]), stock_dump)
        raw_text = src.read_text(encoding="utf-8", errors="replace")
        cur_text = raw_text
        for pat, repl in steps:
            cur_text = re.sub(pat, repl, cur_text)
        if cur_text == raw_text:
            raise RuntimeError(f"Regex fixup {kind} made no changes on {dst}")

    for dst in pending_elfs:
        src = resolve_stock_file(stock_dump / safe_rel(prov_by_dst[dst]["copied_source"]), stock_dump)
        _, needed, _ = read_elf64_dynamic(src)
        needed_set = set(needed)
        repls = expected_elf_rewrites(device_dir, dst)
        missing = [old for old in repls if old not in needed_set]
        if missing:
            raise RuntimeError(f"Pending ELF {dst} missing expected DT_NEEDED entries: {missing}")

    return {
        "firmware": detected_fw,
        "device_prebuilts": len(dev_manifest["files"]),
        "vendor_blobs": len(provenance["files"]),
        "vendor_locked_post_fixup": len(lock["files"]),
        "vendor_pending_patchelf": len(pending_elfs),
        "kernel_artifacts": len(recipe["files"]),
        "lhdc_encoders": lhdc_count,
        "module_loads": mod_loads,
        "fixups_verified": True,
    }


def write_verify_reports(summary: dict, json_out: Path | None, md_out: Path | None) -> None:
    lines = [
        f"# Rothko Stock Input Verification (`{summary['firmware']}`)",
        "",
        f"- **Device prebuilts**: {summary['device_prebuilts']} verified",
        f"- **Vendor / ODM blobs**: {summary['vendor_blobs']} verified (`{summary['vendor_locked_post_fixup']}` finalized locks, `{summary['vendor_pending_patchelf']}` pending `patchelf-0_18` locks)",
        f"- **Kernel / DTB / DTBO / modules**: {summary['kernel_artifacts']} verified (all `modules.load*` entries resolved)",
        f"- **LHDC BT APEX encoders**: {summary['lhdc_encoders']} verified",
        f"- **Binary / Regex / Beauty / ELF DT_NEEDED checks**: PASS",
        "",
    ]
    md_text = "\n".join(lines)
    print(md_text)
    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        with json_out.open("w", encoding="utf-8", newline="\n") as jf:
            jf.write(json.dumps(summary, indent=2) + "\n")
    if md_out:
        md_out.parent.mkdir(parents=True, exist_ok=True)
        with md_out.open("w", encoding="utf-8", newline="\n") as mf:
            mf.write(md_text + "\n")
    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        with open(gh_summary, "a", encoding="utf-8") as sf:
            sf.write(md_text + "\n")


def populate_device_prebuilts(source: Path, stock_dump: Path) -> None:
    device = source / "device/xiaomi/rothko"
    patchelf = source / "prebuilts/extract-tools/linux-x86/bin/patchelf-0_18"
    if not patchelf.is_file():
        sys_pe = shutil.which("patchelf")
        if not sys_pe:
            raise FileNotFoundError(f"patchelf not found at {patchelf} or on PATH")
        patchelf = Path(sys_pe)

    manifest = json.loads((device / "device-prebuilts.json").read_text(encoding="utf-8"))
    print(f"==> [1/4] Preparing {len(manifest['files'])} strict device prebuilts...")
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
    print(f"    Verified and populated {len(manifest['files'])} device prebuilts.")


def populate_vendor_blobs(
    repo_root: Path,
    source: Path,
    stock_dump: Path,
    apex_input: Path | None,
    finalize_patchelf_lock: bool,
) -> None:
    device = source / "device/xiaomi/rothko"
    vendor = source / "vendor/xiaomi/rothko"
    extract_utils_dir = source / "tools/extract-utils"
    if not extract_utils_dir.is_dir():
        raise FileNotFoundError(f"tools/extract-utils not found at {extract_utils_dir}")

    print("==> [2/4] Extracting vendor/ODM proprietary blobs via extract-utils (strict 308)...")
    lock_path = repo_root / "integration-metadata/vendor-payload-lock.json"
    prov_path = repo_root / "vendor/xiaomi/rothko/PUBLIC_PROVENANCE.json"
    lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
    prov_data = json.loads(prov_path.read_text(encoding="utf-8"))
    expected_lock = lock_data["files"]
    pending_elfs = lock_data.get("pending_patchelf_308", {})
    expected_all = set(expected_lock) | set(pending_elfs)

    runtime_compat = json.loads((device / "stock-runtime-compat.json").read_text(encoding="utf-8"))
    tinyxml_targets = set(runtime_compat.get("symbol_namespace_isolation", {}).get("targets", []))

    with tempfile.TemporaryDirectory(prefix="rothko-vendor-stage-") as td:
        stage = Path(td) / "vendor"
        stage.mkdir(parents=True, exist_ok=False)

        sys.path.insert(0, str(extract_utils_dir))
        sys.path.insert(0, str(device))
        import extract_utils.tools as eu_tools
        from extract_utils.source import DiskSource

        eu_tools.android_root = str(source)
        spec = importlib.util.spec_from_file_location("rothko_extract_files", device / "extract-files.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        eu_mod = mod.module

        eu_mod.vendor_path = str(stage)
        eu_mod.device_path = str(device)
        eu_mod.parse(regenerate=False, section=None)

        pf_entries = (
            eu_mod.proprietary_files
            if isinstance(eu_mod.proprietary_files, list)
            else [eu_mod.proprietary_files]
        )
        selected = {f.dst for pf in pf_entries for f in pf.file_list.files}
        if selected != expected_all:
            missing = expected_all - selected
            extra = selected - expected_all
            raise ValueError(f"Vendor file list mismatch (missing={len(missing)}, extra={len(extra)})")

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

        if not eu_mod.process(
            GuardedDiskSource(str(stock_dump)),
            kang=False,
            no_cleanup=False,
            extract_factory=False,
            section=None,
            allow_prohibited_files=False,
        ):
            raise RuntimeError("extract-utils reported missing vendor payloads")

        eu_mod.write_makefiles(legacy=False, extract_factory=False)

        payload_modes = json.loads((vendor / "payload-modes.json").read_text(encoding="utf-8"))
        finalized_hashes: dict[str, tuple[str, int]] = {}
        for rel_dst in sorted(selected):
            staged_file = stage / "proprietary" / safe_rel(rel_dst)
            if not staged_file.is_file():
                raise RuntimeError(f"Expected extracted vendor file missing: {rel_dst}")
            digest = sha256_file(staged_file)
            if rel_dst in expected_lock:
                if digest != expected_lock[rel_dst]:
                    raise RuntimeError(f"Strict hash mismatch for vendor payload: {rel_dst}")
            else:
                _, needed, strtab = read_elf64_dynamic(staged_file)
                needed_set = set(needed)
                for old, new in expected_elf_rewrites(device, rel_dst).items():
                    if old in needed_set or new not in needed_set:
                        raise RuntimeError(f"Post-fixup DT_NEEDED check failed for {rel_dst}: {old} -> {new}")
                if rel_dst in tinyxml_targets:
                    if b"8tinyxml2" in strtab or b"8ryt1ioez" not in strtab:
                        raise RuntimeError(f"Post-fixup tinyxml2 isolation check failed for {rel_dst}")
                finalized_hashes[rel_dst] = (digest, staged_file.stat().st_size)

            mode_str = payload_modes.get("proprietary/" + rel_dst)
            mode = int(mode_str, 8) if mode_str else (staged_file.stat().st_mode & 0o777)
            copy_file_with_mode(staged_file, vendor / "proprietary" / safe_rel(rel_dst), mode)

        import difflib

        mismatched_mks: list[str] = []
        for mk_name in ("Android.bp", "Android.mk", "rothko-vendor.mk", "BoardConfigVendor.mk"):
            gen_path = stage / mk_name
            ref_path = vendor / mk_name
            if gen_path.is_file() and ref_path.is_file() and sha256_file(gen_path) != sha256_file(ref_path):
                mismatched_mks.append(mk_name)
                diff_lines = list(
                    difflib.unified_diff(
                        ref_path.read_text(encoding="utf-8", errors="replace").splitlines(),
                        gen_path.read_text(encoding="utf-8", errors="replace").splitlines(),
                        fromfile=f"repo/{mk_name}",
                        tofile=f"generated/{mk_name}",
                        lineterm="",
                    )
                )
                print(f"=== DIFF {mk_name} ({len(diff_lines)} lines, showing first 120) ===", file=sys.stderr)
                for dl in diff_lines[:120]:
                    print(dl, file=sys.stderr)
        if mismatched_mks:
            raise RuntimeError(f"Generated vendor metadata differs from repo reference: {', '.join(mismatched_mks)}")

        if finalize_patchelf_lock and finalized_hashes:
            for dst, (post_sha, post_bytes) in finalized_hashes.items():
                lock_data["files"][dst] = post_sha
                lock_data["pending_patchelf_308"].pop(dst, None)
            lock_data["files"] = dict(sorted(lock_data["files"].items()))
            if not lock_data["pending_patchelf_308"]:
                lock_data.pop("pending_patchelf_308", None)
            with lock_path.open("w", encoding="utf-8", newline="\n") as lf:
                lf.write(json.dumps(lock_data, indent=2) + "\n")

            for row in prov_data["files"]:
                if row["destination"] in finalized_hashes:
                    post_sha, post_bytes = finalized_hashes[row["destination"]]
                    row["extracted_sha256"] = post_sha
                    row["bytes"] = post_bytes
                    row.pop("patchelf_lock_pending", None)
                    row.pop("stock_bytes", None)
            prov_data["baseline_status"] = "fully-locked-308"
            with prov_path.open("w", encoding="utf-8", newline="\n") as pf:
                pf.write(json.dumps(prov_data, indent=2) + "\n")
            print(f"    Finalized {len(finalized_hashes)} post-patchelf locks in repo metadata.")

    print(f"    Populated {len(selected)} vendor/ODM payloads cleanly.")


def populate_kernel_artifacts(
    source: Path,
    stock_dump: Path,
    stock_artifacts: Path,
    stock_images: Path,
) -> None:
    kernel_dir = source / "device/xiaomi/rothko-kernel"
    recipe = json.loads((kernel_dir / "extraction-recipe.json").read_text(encoding="utf-8"))
    roots = {"dump": stock_dump, "artifacts": stock_artifacts, "images": stock_images}
    print(f"==> [3/4] Populating {len(recipe['files'])} strict kernel artifacts into {kernel_dir}...")
    for row in recipe["files"]:
        src = (roots[row["input"]] / safe_rel(row["source"])).resolve(strict=True)
        if sha256_file(src) != row["sha256"] or src.stat().st_size != row["bytes"]:
            raise ValueError(f"Strict kernel input mismatch: {row['path']}")
        copy_file_with_mode(src, kernel_dir / safe_rel(row["path"]), int(row["mode"], 8))
    print(f"    Verified and populated {len(recipe['files'])} kernel artifacts.")


def populate_lhdc_inputs(repo_root: Path, source: Path, stock_bt_lib64: Path) -> None:
    lhdc_meta = repo_root / "integration-metadata/lhdc"
    lhdc_dst = source / "external/liblhdc"
    print(f"==> [4/4] Staging strict LHDC Bluetooth APEX inputs -> {lhdc_dst}...")

    expected_sums: dict[str, str] = {}
    for line in (lhdc_meta / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            digest, rel = line.split(None, 1)
            expected_sums[rel] = digest

    if lhdc_dst.is_dir():
        if all((lhdc_dst / rel).is_file() and sha256_file(lhdc_dst / rel) == exp for rel, exp in expected_sums.items()):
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
            if not p.is_file() or sha256_file(p) != exp:
                raise ValueError(f"LHDC SHA256 mismatch for {rel}")

        shutil.move(str(staged), str(lhdc_dst))
    print("    Staged external/liblhdc successfully.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, help="PixelOS Android source root ($SOURCE); required unless --verify-only")
    parser.add_argument("--stock-root", type=Path, help="Unpacked stock root containing dump/, artifacts/, images/, bt-lib64/")
    parser.add_argument("--stock-dump", type=Path, help="Override STOCK_DUMP path")
    parser.add_argument("--stock-artifacts", type=Path, help="Override STOCK_ARTIFACTS path")
    parser.add_argument("--stock-images", type=Path, help="Override STOCK_IMAGES path")
    parser.add_argument("--stock-bt-lib64", type=Path, help="Override STOCK_BT_LIB64 path")
    parser.add_argument("--apex-input", type=Path, help="Explicit external com.android.vndk.v34 path if symlinked outside dump/")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--verify-only", action="store_true", help="Verify all 4,420 raw stock inputs and fixups without modifying $SOURCE")
    parser.add_argument("--finalize-patchelf-lock", action="store_true", help="Write post-patchelf hashes for pending 308 ELFs back to repo lockfiles")
    parser.add_argument("--json-out", type=Path, help="Write verification JSON report to this path")
    parser.add_argument("--markdown-out", type=Path, help="Write verification Markdown report to this path")
    args = parser.parse_args()

    if not args.verify_only and not args.source_root:
        parser.error("--source-root is required unless --verify-only is set")

    repo = args.repo_root.resolve(strict=True)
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
        root = args.stock_dump.resolve(strict=True).parent
        stock_dump = args.stock_dump.resolve(strict=True)
        stock_artifacts = args.stock_artifacts.resolve(strict=True)
        stock_images = args.stock_images.resolve(strict=True)
        stock_bt_lib64 = args.stock_bt_lib64.resolve(strict=True)

    summary = verify_stock_inputs(repo, root, stock_dump, stock_artifacts, stock_images, stock_bt_lib64)
    if args.verify_only:
        write_verify_reports(summary, args.json_out, args.markdown_out)
        return 0

    source = args.source_root.resolve(strict=True)
    populate_device_prebuilts(source, stock_dump)
    populate_vendor_blobs(repo, source, stock_dump, args.apex_input, args.finalize_patchelf_lock)
    populate_kernel_artifacts(source, stock_dump, stock_artifacts, stock_images)
    populate_lhdc_inputs(repo, source, stock_bt_lib64)

    print("\nAll OS3.0.308.0.WNNCNXM private inputs reconstructed cleanly. Do NOT commit extracted payloads.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
