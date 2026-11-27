#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Self-contained Android Dynamic Partitions (super.img) unpacker.

Implements the AOSP liblp metadata v10.x binary layout so HyperOS fastboot
super.img files can be unpacked in WSL2/Linux without requiring a prebuilt
AOSP host lpunpack binary or root loop-mounts.
"""

from __future__ import annotations

import argparse
import os
import struct
import sys
from pathlib import Path

LP_METADATA_GEOMETRY_MAGIC = 0x616C4467
LP_METADATA_GEOMETRY_SIZE = 4096
LP_PARTITION_RESERVED_BYTES = 4096
LP_METADATA_HEADER_MAGIC = 0x414C5030
LP_SECTOR_SIZE = 512
LP_TARGET_TYPE_LINEAR = 0
LP_TARGET_TYPE_ZERO = 1

CHUNK_SIZE = 4 * 1024 * 1024


def _read_cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")


def parse_geometry(f) -> dict:
    for offset in (LP_PARTITION_RESERVED_BYTES, LP_PARTITION_RESERVED_BYTES + LP_METADATA_GEOMETRY_SIZE):
        f.seek(offset)
        data = f.read(52)
        if len(data) < 52:
            continue
        magic, struct_size = struct.unpack_from("<II", data, 0)
        if magic == LP_METADATA_GEOMETRY_MAGIC:
            metadata_max_size, metadata_slot_count, logical_block_size = struct.unpack_from("<III", data, 40)
            return {
                "struct_size": struct_size,
                "metadata_max_size": metadata_max_size,
                "metadata_slot_count": metadata_slot_count,
                "logical_block_size": logical_block_size,
            }
    raise ValueError("Invalid super.img: LpMetadataGeometry magic not found (did you unsparse with simg2img first?)")


def parse_table_descriptor(data: bytes, offset: int) -> tuple[int, int, int]:
    return struct.unpack_from("<III", data, offset)


def parse_metadata(f, geom: dict, slot: int) -> tuple[list[dict], list[dict]]:
    primary_base = LP_PARTITION_RESERVED_BYTES + 2 * LP_METADATA_GEOMETRY_SIZE
    meta_offset = primary_base + slot * geom["metadata_max_size"]
    f.seek(meta_offset)
    hdr = f.read(256)
    magic, major, minor, header_size = struct.unpack_from("<IHHI", hdr, 0)
    if magic != LP_METADATA_HEADER_MAGIC:
        raise ValueError(f"Invalid LpMetadataHeader magic 0x{magic:08x} at offset {meta_offset} (slot {slot})")

    # Offset 44: tables_size (u32), tables_checksum (32s), then 4 table descriptors at offset 80:
    # partitions (80), extents (92), groups (104), block_devices (116)
    tables_size = struct.unpack_from("<I", hdr, 44)[0]
    part_off, part_num, part_ent = parse_table_descriptor(hdr, 80)
    ext_off, ext_num, ext_ent = parse_table_descriptor(hdr, 92)

    f.seek(meta_offset + header_size)
    tables = f.read(tables_size)
    if len(tables) < tables_size:
        raise ValueError("Truncated LP metadata tables")

    partitions = []
    for i in range(part_num):
        base = part_off + i * part_ent
        name = _read_cstr(tables[base : base + 36])
        attrs, first_ext, num_ext, group_idx = struct.unpack_from("<IIII", tables, base + 36)
        partitions.append({
            "name": name,
            "attributes": attrs,
            "first_extent_index": first_ext,
            "num_extents": num_ext,
            "group_index": group_idx,
        })

    extents = []
    for i in range(ext_num):
        base = ext_off + i * ext_ent
        num_sectors, target_type, target_data, target_source = struct.unpack_from("<QIQI", tables, base)
        extents.append({
            "num_sectors": num_sectors,
            "target_type": target_type,
            "target_data": target_data,
            "target_source": target_source,
        })

    return partitions, extents


def extract_partition(f, part: dict, extents: list[dict], out_path: Path) -> int:
    total_bytes = 0
    with out_path.open("wb") as out:
        for idx in range(part["first_extent_index"], part["first_extent_index"] + part["num_extents"]):
            ext = extents[idx]
            length = ext["num_sectors"] * LP_SECTOR_SIZE
            if ext["target_type"] == LP_TARGET_TYPE_LINEAR:
                f.seek(ext["target_data"] * LP_SECTOR_SIZE)
                remaining = length
                while remaining > 0:
                    buf = f.read(min(CHUNK_SIZE, remaining))
                    if not buf:
                        raise IOError(f"Unexpected EOF while extracting {part['name']}")
                    out.write(buf)
                    remaining -= len(buf)
            elif ext["target_type"] == LP_TARGET_TYPE_ZERO:
                out.seek(length, os.SEEK_CUR)
                out.truncate()
            else:
                raise ValueError(f"Unsupported extent target_type {ext['target_type']} in {part['name']}")
            total_bytes += length
    return total_bytes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("super_img", type=Path, help="Raw (unsparsed) super.img path")
    parser.add_argument(
        "output_dir",
        type=Path,
        nargs="?",
        help="Directory to write extracted partition images (required unless --list)",
    )
    parser.add_argument("--slot", type=int, default=0, help="Metadata slot index (default: 0)")
    parser.add_argument(
        "--partition",
        action="append",
        dest="partitions",
        help="Optional partition name(s) to extract (may be repeated; default extracts all non-empty)",
    )
    parser.add_argument("--list", action="store_true", help="List partitions without extracting")
    args = parser.parse_args()

    if not args.list and args.output_dir is None:
        parser.error("output_dir is required unless --list is specified")

    wanted = set(args.partitions) if args.partitions else None

    with args.super_img.open("rb") as f:
        geom = parse_geometry(f)
        partitions, extents = parse_metadata(f, geom, args.slot)

        if args.list:
            for p in partitions:
                sectors = sum(
                    extents[i]["num_sectors"]
                    for i in range(p["first_extent_index"], p["first_extent_index"] + p["num_extents"])
                )
                print(f"{p['name']}\t{sectors * LP_SECTOR_SIZE}")
            return 0

        args.output_dir.mkdir(parents=True, exist_ok=True)
        extracted = 0
        for p in partitions:
            if p["num_extents"] == 0:
                continue
            if wanted is not None and p["name"] not in wanted:
                continue
            out_file = args.output_dir / f"{p['name']}.img"
            size = extract_partition(f, p, extents, out_file)
            print(f"Extracted {p['name']} ({size / (1024 * 1024):.1f} MiB) -> {out_file}")
            extracted += 1

        if extracted == 0:
            print("WARNING: No matching non-empty partitions were extracted.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
