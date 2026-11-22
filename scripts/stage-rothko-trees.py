#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Sync device/vendor/kernel-extraction trees and local_manifests from this
monorepo into an Android/PixelOS $SOURCE tree using rsync, while preserving
locally extracted prebuilts/, proprietary/, and kernel binaries.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run_rsync(src: Path, dst: Path, excludes: list[str], dry_run: bool = False) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".rsync-exclude") as tf:
        for pat in excludes:
            tf.write(pat + "\n")
        exclude_file = Path(tf.name)
    try:
        cmd = [
            "rsync",
            "-a",
            "--delete",
            f"--exclude-from={exclude_file}",
        ]
        if dry_run:
            cmd.append("--dry-run")
            cmd.append("-v")
        cmd.extend([str(src) + "/", str(dst) + "/"])
        print("Running:", " ".join(cmd))
        subprocess.run(cmd, check=True)
    finally:
        exclude_file.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True, help="PixelOS Android source root ($SOURCE)")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--skip-manifest", action="store_true", help="Do not copy local_manifests/rothko.xml into .repo/local_manifests/")
    parser.add_argument("--dry-run", action="store_true", help="Preview rsync actions without modifying files")
    args = parser.parse_args()

    if not shutil.which("rsync"):
        print("ERROR: rsync is required. Run scripts/wsl-setup.sh first.", file=sys.stderr)
        return 1

    repo = args.repo_root.resolve(strict=True)
    source = args.source_root.resolve(strict=True)

    # 1. Stage local_manifests/rothko.xml if .repo exists
    manifest_src = repo / "local_manifests/rothko.xml"
    if not args.skip_manifest and (source / ".repo").is_dir():
        lm_dir = source / ".repo/local_manifests"
        lm_dst = lm_dir / "rothko.xml"
        if args.dry_run:
            print(f"[dry-run] Would copy {manifest_src} -> {lm_dst}")
        else:
            lm_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(manifest_src, lm_dst)
            print(f"Installed local manifest -> {lm_dst}")

    # 2. Stage device/xiaomi/rothko (protect all extracted paths listed in device-prebuilts.json)
    dev_src = repo / "device/xiaomi/rothko"
    dev_prebuilts = json.loads((dev_src / "device-prebuilts.json").read_text())
    dev_excludes = [".git/", "__pycache__/", "*.pyc"]
    # Protect every extracted prebuilt file and its containing generated dirs
    protected_dirs = set()
    for row in dev_prebuilts["files"]:
        rel = row["destination"].lstrip("/")
        dev_excludes.append("/" + rel)
        parts = Path(rel).parts
        # Protect generated subdirectories under prebuilts/ (e.g. prebuilts/modem/md, prebuilts/ims/bin, etc.)
        if len(parts) >= 3 and parts[0] == "prebuilts":
            protected_dirs.add(f"/{parts[0]}/{parts[1]}/{parts[2]}/")
    dev_excludes.extend(sorted(protected_dirs))
    run_rsync(dev_src, source / "device/xiaomi/rothko", dev_excludes, dry_run=args.dry_run)

    # 3. Stage vendor/xiaomi/rothko (protect proprietary/ extracted blobs)
    ven_src = repo / "vendor/xiaomi/rothko"
    ven_excludes = [
        ".git/",
        "/proprietary/",
        "/reproduction-report.json",
    ]
    run_rsync(ven_src, source / "vendor/xiaomi/rothko", ven_excludes, dry_run=args.dry_run)

    # 4. Stage kernel-extraction -> device/xiaomi/rothko-kernel (protect extracted kernel/dtb/dtbo/modules)
    kern_src = repo / "kernel-extraction"
    kern_excludes = [
        ".git/",
        "/Image.lz4",
        "/dtbo.img",
        "/kernel.config",
        "/dtb/",
        "/vendor_ramdisk/",
        "/vendor_dlkm/",
        "/system_dlkm/",
        "/extraction-report.json",
    ]
    run_rsync(kern_src, source / "device/xiaomi/rothko-kernel", kern_excludes, dry_run=args.dry_run)

    print("Staged device/xiaomi/rothko, vendor/xiaomi/rothko, and device/xiaomi/rothko-kernel cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
