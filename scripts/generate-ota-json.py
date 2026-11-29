#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate PixelOS seventeen Updater JSON (ota/rothko.json) from a built OTA zip."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import zipfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_zip_metadata(zip_path: Path) -> tuple[dict[str, str], str]:
    """Read META-INF/com/android/metadata and compute exact zip entry offsets for streaming A/B OTA."""
    meta: dict[str, str] = {}
    property_entries: list[str] = []
    tracked = {
        "payload_metadata.bin",
        "payload.bin",
        "payload_properties.txt",
        "care_map.pb",
        "compatibility.zip",
        "META-INF/com/android/metadata",
        "META-INF/com/android/metadata.pb",
    }

    with zipfile.ZipFile(zip_path, "r") as zf:
        if "META-INF/com/android/metadata" in zf.namelist():
            for line in zf.read("META-INF/com/android/metadata").decode("utf-8", errors="replace").splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    meta[k.strip()] = v.strip()

        with zip_path.open("rb") as raw:
            for info in zf.infolist():
                if info.filename not in tracked:
                    continue
                # Compute exact data offset from local file header (30 + fname_len + extra_len)
                raw.seek(info.header_offset)
                lh = raw.read(30)
                if len(lh) != 30 or lh[:4] != b"PK\x03\x04":
                    continue
                fname_len, extra_len = struct.unpack("<HH", lh[26:30])
                data_offset = info.header_offset + 30 + fname_len + extra_len
                if info.compress_type == zipfile.ZIP_STORED:
                    property_entries.append(f"{info.filename}:{data_offset}:{info.file_size}")

    # Prefer ota-property-files from metadata if already populated by ota_from_target_files
    ota_props = meta.get("ota-property-files", "").strip()
    if not ota_props and property_entries:
        ota_props = ",".join(property_entries)
    return meta, ota_props


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", dest="zip_path", type=Path, required=True, help="Path to built PixelOS_rothko-*.zip")
    parser.add_argument("--url", required=True, help="Direct HTTPS download URL (e.g. GitHub Release asset URL)")
    parser.add_argument("--version", default="17.0", help="PixelOS version string (default: 17.0)")
    parser.add_argument("--os-patch-level", default="2026-11-01", help="Security patch level YYYY-MM-DD")
    parser.add_argument("--os-sdk-level", type=int, default=37, help="Android SDK level (default: 37)")
    parser.add_argument("--out", type=Path, default=Path("ota/rothko.json"), help="Output JSON path")
    args = parser.parse_args()

    zip_path = args.zip_path.resolve(strict=True)
    if not args.url.startswith("https://"):
        raise SystemExit("ERROR: --url must use https://")

    meta, ota_props = parse_zip_metadata(zip_path)
    timestamp = int(meta.get("post-timestamp", "0"))
    if timestamp <= 0:
        raise SystemExit("ERROR: could not read post-timestamp from META-INF/com/android/metadata")

    sdk_level = int(meta.get("post-sdk-level", str(args.os_sdk_level)))
    patch_level = meta.get("post-security-patch-level", args.os_patch_level)

    file_entry: dict[str, object] = {
        "filename": zip_path.name,
        "os_patch_level": patch_level,
        "os_sdk_level": sdk_level,
        "sha256": sha256_file(zip_path),
        "size": zip_path.stat().st_size,
        "url": args.url,
    }
    if ota_props:
        file_entry["ota_property_files"] = ota_props

    payload = [
        {
            "datetime": timestamp,
            "version": args.version,
            "files": [file_entry],
        }
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out} for {zip_path.name} (datetime={timestamp}, size={file_entry['size']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
