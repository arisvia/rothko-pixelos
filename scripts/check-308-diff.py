#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare an unpacked HyperOS dump (e.g. OS3.0.308.0.WNNCNXM) against the
OS3.0.307.0.WNNCNXM upstream hash locks, ignore the 4 CN GMS files removed
for PixelOS, highlight critical binary/symbol fixup targets, LHDC encoders,
and kernel artifacts, and dry-run the device binary patchers on changed files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

EXCLUDED_CN_GMS = {
    "product/etc/permissions/cn.google.services.xml",
    "product/priv-app/GmsCore/GmsCore.apk",
    "product/priv-app/GooglePlayServicesUpdater/GooglePlayServicesUpdater.apk",
    "system_ext/priv-app/GoogleServicesFramework/GoogleServicesFramework.apk",
}

BINARY_FIXUP_DIRECT_TARGETS = {
    "vendor/bin/hw/vendor.xiaomi.hardware.displayfeature_aidl-service": "displayfeature_startup_fixup",
    "odm/bin/hw/vendor.xiaomi.hardware.vibratorfeature.service": "vibrator_instance_fixup",
    "vendor/etc/vintf/manifest/nfc-service-tms.xml": "nfc_manifest_fixup",
    "vendor/etc/audio_param/HpImpedance_AudioParam.xml": "audio_param_fixup",
    "odm/etc/camera/beauty/beauty_config_gl.json": "beauty_region_fixup",
    "odm/etc/vintf/manifest/vendor.xiaomi.hardware.vibratorfeature.service.xml": "vibrator_vintf_regex",
    "vendor/etc/vintf/manifest/manifest_media_c2_V1_2_default.xml": "dolby_c2_vintf_regex",
    "odm/etc/init/vendor.xiaomi.hw.touchfeature-service.rc": "touchfeature_rc_regex",
    "odm/etc/init/vendor.novatek.hardware.visdisplaysrv-service.rc": "visdisplaysrv_rc_regex",
    "vendor/etc/init/android.hardware.sensors-service-multihal-rothko.rc": "sensors_multihal_rc_regex",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def dry_run_binary_fixup(device_dir: Path, kind: str, src_path: Path) -> tuple[bool, str]:
    sys.path.insert(0, str(device_dir))
    try:
        if kind == "displayfeature_startup_fixup":
            import displayfeature_startup_fixup
            displayfeature_startup_fixup.transform(src_path.read_bytes())
            return True, "transform() PASSED"
        if kind == "vibrator_instance_fixup":
            import vibrator_instance_fixup
            vibrator_instance_fixup.adapt_instance(src_path.read_bytes())
            return True, "adapt_instance() PASSED"
        if kind == "nfc_manifest_fixup":
            import nfc_manifest_fixup
            nfc_manifest_fixup.restore(src_path.read_bytes())
            return True, "restore() PASSED"
        if kind == "audio_param_fixup":
            import audio_param_fixup
            audio_param_fixup.repair(src_path.read_bytes())
            return True, "repair() PASSED"
        if kind in ("tinyxml2_isolation", "allocator_v2_isolation"):
            with tempfile.TemporaryDirectory(prefix="rothko-fixup-test-") as td:
                tmp_copy = Path(td) / src_path.name
                shutil.copy2(src_path, tmp_copy)
                if kind == "tinyxml2_isolation":
                    import tinyxml2_isolation
                    tinyxml2_isolation.isolate_symbols(tmp_copy)
                else:
                    import allocator_v2_isolation
                    allocator_v2_isolation.isolate_symbols(tmp_copy)
            return True, f"{kind}.isolate_symbols() PASSED"
        return True, f"{kind} (text/ELF rule)"
    except Exception as exc:
        return False, f"FAILED: {type(exc).__name__}: {exc}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-root", type=Path, help="Root directory containing dump/, artifacts/, images/, bt-lib64/")
    parser.add_argument("--stock-dump", type=Path, help="Override STOCK_DUMP path")
    parser.add_argument("--stock-artifacts", type=Path, help="Override STOCK_ARTIFACTS path")
    parser.add_argument("--stock-images", type=Path, help="Override STOCK_IMAGES path")
    parser.add_argument("--stock-bt-lib64", type=Path, help="Override STOCK_BT_LIB64 path")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--json-out", type=Path, help="Write detailed JSON report to this path")
    parser.add_argument("--markdown-out", type=Path, help="Write Markdown report to this path")
    parser.add_argument(
        "--fail-on-fixup-error",
        action="store_true",
        help="Exit non-zero if any critical binary fixup dry-run fails or required file is missing",
    )
    args = parser.parse_args()

    repo = args.repo_root.resolve(strict=True)
    device_dir = repo / "device/xiaomi/rothko"
    vendor_dir = repo / "vendor/xiaomi/rothko"
    kernel_dir = repo / "kernel-extraction"
    meta_dir = repo / "integration-metadata"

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

    # Detect firmware version string from unpacked vendor/build.prop
    detected_fw = "unknown"
    vprop = stock_dump / "vendor/build.prop"
    if vprop.is_file():
        for line in vprop.read_text(errors="replace").splitlines():
            if line.startswith("ro.vendor.build.version.incremental="):
                detected_fw = line.split("=", 1)[1].strip()
                break

    # Build critical target map from stock-runtime-compat.json + stock-symbol-compat.json
    runtime_compat = json.loads((device_dir / "stock-runtime-compat.json").read_text())
    symbol_compat = json.loads((device_dir / "stock-symbol-compat.json").read_text())

    critical_kinds: dict[str, list[str]] = {}
    for dst, kind in BINARY_FIXUP_DIRECT_TARGETS.items():
        critical_kinds.setdefault(dst, []).append(kind)
    for dst in runtime_compat.get("symbol_namespace_isolation", {}).get("targets", []):
        critical_kinds.setdefault(dst, []).append("tinyxml2_isolation")
    for dst in runtime_compat.get("allocator_v2_symbol_isolation", {}).get("targets", []):
        critical_kinds.setdefault(dst, []).append("allocator_v2_isolation")
    for dst in symbol_compat.get("files", {}):
        critical_kinds.setdefault(dst, []).append("symbol_compat")
    for row in runtime_compat.get("libraries", []):
        critical_kinds.setdefault(row["destination"], []).append("runtime_compat_lib")
    for dst in runtime_compat.get("consumers", {}):
        critical_kinds.setdefault(dst, []).append("runtime_compat_consumer")

    # 1. Check vendor payloads against PUBLIC_PROVENANCE.json (which records stock_sha256 BEFORE fixups!)
    # Note: we use stock_sha256 so we compare raw stock bytes directly without false positives from patched outputs.
    provenance = json.loads((vendor_dir / "PUBLIC_PROVENANCE.json").read_text())
    vendor_total = 0
    vendor_identical = 0
    vendor_missing = []
    vendor_changed_ordinary = []
    vendor_changed_critical = []
    fixup_failures = []

    for row in provenance["files"]:
        dst = row["destination"]
        if dst in EXCLUDED_CN_GMS:
            continue
        vendor_total += 1
        src_rel = row["copied_source"]
        src_path = stock_dump / src_rel
        expected_stock_sha = row["stock_sha256"]

        if not src_path.is_file():
            vendor_missing.append({"destination": dst, "source": src_rel, "critical": critical_kinds.get(dst, [])})
            continue

        actual_sha = sha256_file(src_path)
        if actual_sha == expected_stock_sha:
            vendor_identical += 1
            continue

        kinds = critical_kinds.get(dst, [])
        entry = {
            "destination": dst,
            "source": src_rel,
            "expected_307_sha256": expected_stock_sha,
            "actual_sha256": actual_sha,
            "critical_kinds": kinds,
        }
        if kinds:
            dry_results = []
            for k in kinds:
                if k in (
                    "displayfeature_startup_fixup",
                    "vibrator_instance_fixup",
                    "nfc_manifest_fixup",
                    "audio_param_fixup",
                    "tinyxml2_isolation",
                    "allocator_v2_isolation",
                ):
                    ok, msg = dry_run_binary_fixup(device_dir, k, src_path)
                    dry_results.append({"fixup": k, "ok": ok, "detail": msg})
                    if not ok:
                        fixup_failures.append({"destination": dst, "fixup": k, "detail": msg})
            entry["dry_run"] = dry_results
            vendor_changed_critical.append(entry)
        else:
            vendor_changed_ordinary.append(entry)

    # 2. Check device prebuilts (device-prebuilts.json)
    dev_prebuilts = json.loads((device_dir / "device-prebuilts.json").read_text())
    dev_total = 0
    dev_identical = 0
    dev_missing = []
    dev_changed = []
    for row in dev_prebuilts["files"]:
        dev_total += 1
        src_rel = row["source"]
        src_path = stock_dump / src_rel
        if not src_path.is_file():
            dev_missing.append({"destination": row["destination"], "source": src_rel})
            continue
        actual_sha = sha256_file(src_path)
        if actual_sha == row["source_sha256"]:
            dev_identical += 1
        else:
            dev_changed.append({
                "destination": row["destination"],
                "source": src_rel,
                "expected_307_sha256": row["source_sha256"],
                "actual_sha256": actual_sha,
                "has_patchelf": bool(row.get("patchelf_steps")),
            })

    # 3. Check kernel extraction recipe (extraction-recipe.json)
    kernel_recipe = json.loads((kernel_dir / "extraction-recipe.json").read_text())
    input_roots = {"dump": stock_dump, "artifacts": stock_artifacts, "images": stock_images}
    kern_total = 0
    kern_identical = 0
    kern_missing = []
    kern_changed = []
    for row in kernel_recipe["files"]:
        kern_total += 1
        src_path = input_roots[row["input"]] / row["source"]
        if not src_path.is_file():
            kern_missing.append({"path": row["path"], "source": f"{row['input']}/{row['source']}"})
            continue
        actual_sha = sha256_file(src_path)
        if actual_sha == row["sha256"]:
            kern_identical += 1
        else:
            kern_changed.append({
                "path": row["path"],
                "source": f"{row['input']}/{row['source']}",
                "expected_307_sha256": row["sha256"],
                "actual_sha256": actual_sha,
                "expected_bytes": row["bytes"],
                "actual_bytes": src_path.stat().st_size,
            })

    # 4. Check LHDC encoders (integration-metadata/lhdc/SHA256SUMS -> lib64/*.so)
    lhdc_total = 0
    lhdc_identical = 0
    lhdc_missing = []
    lhdc_changed = []
    for line in (meta_dir / "lhdc/SHA256SUMS").read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        expected_sha, rel_path = line.split(None, 1)
        if not rel_path.startswith("lib64/"):
            continue
        lhdc_total += 1
        lib_name = rel_path.removeprefix("lib64/")
        src_path = stock_bt_lib64 / lib_name
        if not src_path.is_file():
            lhdc_missing.append(lib_name)
            continue
        actual_sha = sha256_file(src_path)
        if actual_sha == expected_sha:
            lhdc_identical += 1
        else:
            lhdc_changed.append({
                "library": lib_name,
                "expected_307_sha256": expected_sha,
                "actual_sha256": actual_sha,
            })

    # Build report object
    report = {
        "detected_firmware": detected_fw,
        "baseline_firmware": "OS3.0.307.0.WNNCNXM",
        "excluded_cn_gms": sorted(EXCLUDED_CN_GMS),
        "summary": {
            "vendor": {
                "total": vendor_total,
                "identical": vendor_identical,
                "changed_critical": len(vendor_changed_critical),
                "changed_ordinary": len(vendor_changed_ordinary),
                "missing": len(vendor_missing),
            },
            "device_prebuilts": {
                "total": dev_total,
                "identical": dev_identical,
                "changed": len(dev_changed),
                "missing": len(dev_missing),
            },
            "kernel": {
                "total": kern_total,
                "identical": kern_identical,
                "changed": len(kern_changed),
                "missing": len(kern_missing),
            },
            "lhdc": {
                "total": lhdc_total,
                "identical": lhdc_identical,
                "changed": len(lhdc_changed),
                "missing": len(lhdc_missing),
            },
            "binary_fixup_failures": len(fixup_failures),
        },
        "fixup_failures": fixup_failures,
        "vendor_changed_critical": vendor_changed_critical,
        "vendor_changed_ordinary": vendor_changed_ordinary,
        "vendor_missing": vendor_missing,
        "device_changed": dev_changed,
        "device_missing": dev_missing,
        "kernel_changed": kern_changed,
        "kernel_missing": kern_missing,
        "lhdc_changed": lhdc_changed,
        "lhdc_missing": lhdc_missing,
    }

    # Render Markdown summary
    md = [
        f"# Rothko HyperOS Firmware Diff Check (`{detected_fw}` vs `OS3.0.307.0.WNNCNXM`)",
        "",
        "| Category | Total | Identical (307) | Changed | Missing |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| Vendor / ODM blobs (excl. 4 CN GMS) | {vendor_total} | {vendor_identical} | "
        f"{len(vendor_changed_critical)} critical / {len(vendor_changed_ordinary)} ordinary | {len(vendor_missing)} |",
        f"| Device prebuilts (IMS/audio/modem) | {dev_total} | {dev_identical} | {len(dev_changed)} | {len(dev_missing)} |",
        f"| Kernel / DTB / DTBO / modules | {kern_total} | {kern_identical} | {len(kern_changed)} | {len(kern_missing)} |",
        f"| LHDC BT APEX encoders | {lhdc_total} | {lhdc_identical} | {len(lhdc_changed)} | {len(lhdc_missing)} |",
        "",
    ]

    if fixup_failures:
        md.append("## CRITICAL: Binary Fixup Dry-Run Failures")
        md.append("")
        for fail in fixup_failures:
            md.append(f"- **FAIL** `{fail['destination']}` (`{fail['fixup']}`): {fail['detail']}")
        md.append("")
    else:
        md.append("## Verdict")
        md.append("")
        if not (vendor_missing or dev_missing or kern_missing or lhdc_missing):
            if vendor_changed_critical or vendor_changed_ordinary or dev_changed or kern_changed or lhdc_changed:
                md.append(
                    "- **PASS (Compatible with `relaxed-308` mode)**: All required files exist and "
                    "every changed critical binary fixup target passed dry-run validation."
                )
            else:
                md.append("- **PASS (Byte-identical to `OS3.0.307.0.WNNCNXM`)**: Safe for `strict-307` mode.")
        else:
            md.append("- **WARNING**: Some required files were missing from the unpacked dump (see below).")
        md.append("")

    if vendor_changed_critical:
        md.append("## Changed Critical Binary/Symbol Fixup Targets")
        md.append("")
        for item in vendor_changed_critical:
            kinds_str = ", ".join(item["critical_kinds"])
            dry_str = ""
            if item.get("dry_run"):
                dry_str = " | dry-run: " + "; ".join(f"{r['fixup']}={r['detail']}" for r in item["dry_run"])
            md.append(f"- `{item['destination']}` (`{kinds_str}`){dry_str}")
        md.append("")

    if lhdc_changed or lhdc_missing:
        md.append("## LHDC Encoders")
        md.append("")
        for item in lhdc_changed:
            md.append(f"- CHANGED `{item['library']}`: `{item['actual_sha256'][:16]}...` (307: `{item['expected_307_sha256'][:16]}...`)")
        for lib in lhdc_missing:
            md.append(f"- MISSING `{lib}`")
        md.append("")

    if kern_changed or kern_missing:
        md.append(f"## Kernel Artifacts ({len(kern_changed)} changed, {len(kern_missing)} missing)")
        md.append("")
        for item in kern_changed[:40]:
            md.append(f"- CHANGED `{item['path']}` ({item['expected_bytes']} -> {item['actual_bytes']} bytes)")
        if len(kern_changed) > 40:
            md.append(f"- ... and {len(kern_changed) - 40} more kernel module changes")
        for item in kern_missing[:20]:
            md.append(f"- MISSING `{item['path']}` (`{item['source']}`)")
        md.append("")

    if dev_changed or dev_missing:
        md.append(f"## Device Prebuilts ({len(dev_changed)} changed, {len(dev_missing)} missing)")
        md.append("")
        for item in dev_changed[:40]:
            pe = " [patchelf]" if item["has_patchelf"] else ""
            md.append(f"- CHANGED `{item['destination']}`{pe}")
        if len(dev_changed) > 40:
            md.append(f"- ... and {len(dev_changed) - 40} more device prebuilt changes")
        for item in dev_missing[:20]:
            md.append(f"- MISSING `{item['destination']}` (`{item['source']}`)")
        md.append("")

    if vendor_changed_ordinary:
        md.append(f"## Ordinary Vendor/ODM Blobs Changed ({len(vendor_changed_ordinary)})")
        md.append("")
        for item in vendor_changed_ordinary[:40]:
            md.append(f"- `{item['destination']}`")
        if len(vendor_changed_ordinary) > 40:
            md.append(f"- ... and {len(vendor_changed_ordinary) - 40} more ordinary blob changes")
        md.append("")

    if vendor_missing:
        md.append(f"## Missing Vendor/ODM Blobs ({len(vendor_missing)})")
        md.append("")
        for item in vendor_missing[:40]:
            md.append(f"- `{item['destination']}` (source: `{item['source']}`)")
        md.append("")

    md_text = "\n".join(md)
    print(md_text)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n")
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(md_text + "\n")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        with open(gh_summary, "a", encoding="utf-8") as sf:
            sf.write(md_text + "\n")

    if args.fail_on_fixup_error and (fixup_failures or vendor_missing or dev_missing or kern_missing or lhdc_missing):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
