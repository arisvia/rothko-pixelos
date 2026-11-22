#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Self-contained Android boot.img and vendor_boot.img (v3/v4) unpacker.

Extracts boot/kernel, vendor_boot/dtb (with DT table wrapper intact), and
vendor_boot v4 ramdisk fragments along with a ramdisk-table.json manifest
identifying PLATFORM vs RECOVERY vs DLKM fragments.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

BOOT_MAGIC = b"ANDROID!"
VENDOR_BOOT_MAGIC = b"VNDRBOOT"
BOOT_V3_PAGE_SIZE = 4096

RAMDISK_TYPE_NAMES = {
    0: "NONE",
    1: "PLATFORM",
    2: "RECOVERY",
    3: "DLKM",
}


def align(value: int, page_size: int) -> int:
    return ((value + page_size - 1) // page_size) * page_size


def unpack_boot(data: bytes, out_dir: Path) -> dict:
    _, kernel_size, ramdisk_size, os_version, header_size = struct.unpack_from("<8sIIII", data, 0)
    header_version = struct.unpack_from("<I", data, 40)[0]
    if header_version not in (3, 4):
        raise ValueError(f"Unsupported boot.img header_version={header_version} (expected 3 or 4)")

    page_size = BOOT_V3_PAGE_SIZE
    offset = page_size
    out_dir.mkdir(parents=True, exist_ok=True)

    info = {
        "image_type": "boot",
        "header_version": header_version,
        "header_size": header_size,
        "os_version": os_version,
        "kernel_size": kernel_size,
        "ramdisk_size": ramdisk_size,
    }

    if kernel_size > 0:
        (out_dir / "kernel").write_bytes(data[offset : offset + kernel_size])
    offset += align(kernel_size, page_size)

    if ramdisk_size > 0:
        (out_dir / "ramdisk").write_bytes(data[offset : offset + ramdisk_size])

    return info


def unpack_vendor_boot(data: bytes, out_dir: Path) -> dict:
    _, header_version, page_size, kernel_addr, ramdisk_addr, vendor_ramdisk_size = struct.unpack_from("<8sIIIII", data, 0)
    if header_version not in (3, 4):
        raise ValueError(f"Unsupported vendor_boot.img header_version={header_version} (expected 3 or 4)")

    # Layout:
    # 0..8: magic, 8..28: 5*u32, 28..2076: cmdline(2048), 2076..2080: tags_addr(u32),
    # 2080..2096: name(16), 2096..2100: header_size(u32), 2100..2104: dtb_size(u32), 2104..2112: dtb_addr(u64)
    header_size, dtb_size, dtb_addr = struct.unpack_from("<IIQ", data, 2096)

    out_dir.mkdir(parents=True, exist_ok=True)

    header_pages = align(header_size, page_size)
    ramdisk_start = header_pages
    ramdisk_blob = data[ramdisk_start : ramdisk_start + vendor_ramdisk_size]

    dtb_start = ramdisk_start + align(vendor_ramdisk_size, page_size)
    if dtb_size > 0:
        (out_dir / "dtb").write_bytes(data[dtb_start : dtb_start + dtb_size])

    fragments = []
    if header_version == 4:
        table_size, entry_num, entry_size, bootconfig_size = struct.unpack_from("<IIII", data, 2112)
        table_start = dtb_start + align(dtb_size, page_size)
        for i in range(entry_num):
            ent_off = table_start + i * entry_size
            r_size, r_offset, r_type = struct.unpack_from("<III", data, ent_off)
            r_name = data[ent_off + 12 : ent_off + 44].split(b"\x00", 1)[0].decode("utf-8", errors="replace")
            fname = f"vendor_ramdisk{i:02d}"
            (out_dir / fname).write_bytes(ramdisk_blob[r_offset : r_offset + r_size])
            fragments.append({
                "file": fname,
                "index": i,
                "size": r_size,
                "offset": r_offset,
                "type_id": r_type,
                "type": RAMDISK_TYPE_NAMES.get(r_type, f"UNKNOWN_{r_type}"),
                "name": r_name,
            })
        bootconfig_start = table_start + align(table_size, page_size)
        if bootconfig_size > 0:
            (out_dir / "bootconfig").write_bytes(data[bootconfig_start : bootconfig_start + bootconfig_size])
    else:
        (out_dir / "vendor_ramdisk00").write_bytes(ramdisk_blob)
        fragments.append({
            "file": "vendor_ramdisk00",
            "index": 0,
            "size": vendor_ramdisk_size,
            "offset": 0,
            "type_id": 1,
            "type": "PLATFORM",
            "name": "",
        })

    info = {
        "image_type": "vendor_boot",
        "header_version": header_version,
        "page_size": page_size,
        "header_size": header_size,
        "dtb_size": dtb_size,
        "vendor_ramdisk_size": vendor_ramdisk_size,
        "fragments": fragments,
    }
    (out_dir / "ramdisk-table.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boot_img", type=Path, required=True, help="Path to boot.img or vendor_boot.img")
    parser.add_argument("--out", type=Path, required=True, help="Output directory")
    args = parser.parse_args()

    data = args.boot_img.read_bytes()
    magic = data[:8]
    if magic == BOOT_MAGIC:
        info = unpack_boot(data, args.out)
    elif magic == VENDOR_BOOT_MAGIC:
        info = unpack_vendor_boot(data, args.out)
    else:
        raise ValueError(f"Unrecognized boot image magic {magic!r} in {args.boot_img}")

    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
