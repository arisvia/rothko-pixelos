#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Extract IKCONFIG (kernel-config.txt) from a compressed or raw Linux kernel image."""

from __future__ import annotations

import argparse
import gzip
import shutil
import struct
import subprocess
import sys
from pathlib import Path

IKCFG_START = b"IKCFG_ST"
IKCFG_END = b"IKCFG_ED"
LZ4_LEGACY_MAGIC = 0x184C2102
LZ4_FRAME_MAGIC = 0x184D2204


def _decompress_lz4_block(src: bytes, out: bytearray) -> None:
    pos = 0
    n = len(src)
    while pos < n:
        token = src[pos]
        pos += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                b = src[pos]
                pos += 1
                lit_len += b
                if b != 255:
                    break
        if lit_len:
            out.extend(src[pos : pos + lit_len])
            pos += lit_len
        if pos >= n:
            break
        offset = src[pos] | (src[pos + 1] << 8)
        pos += 2
        if offset == 0 or offset > len(out):
            raise ValueError(f"Invalid LZ4 match offset {offset} at output len {len(out)}")
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                b = src[pos]
                pos += 1
                match_len += b
                if b != 255:
                    break
        start = len(out) - offset
        rem = match_len
        while rem > 0:
            avail = len(out) - start
            take = avail if avail < rem else rem
            out.extend(out[start : start + take])
            rem -= take


def _decompress_lz4(data: bytes) -> bytes:
    out = bytearray()
    pos = 0
    n = len(data)
    while pos + 4 <= n:
        magic = struct.unpack_from("<I", data, pos)[0]
        if magic == LZ4_LEGACY_MAGIC:
            pos += 4
            while pos + 4 <= n:
                blk_sz = struct.unpack_from("<I", data, pos)[0]
                if blk_sz in (LZ4_LEGACY_MAGIC, LZ4_FRAME_MAGIC):
                    break
                pos += 4
                if blk_sz == 0:
                    continue
                if pos + blk_sz > n:
                    if all(b == 0 for b in data[pos - 4 :]):
                        pos = n
                        break
                    raise ValueError(f"Truncated LZ4 legacy block: need {blk_sz}, have {n - pos}")
                _decompress_lz4_block(data[pos : pos + blk_sz], out)
                pos += blk_sz
        elif magic == LZ4_FRAME_MAGIC:
            pos += 4
            flg = data[pos]
            pos += 2  # FLG + BD
            if ((flg >> 6) & 3) != 1:
                raise ValueError("Unsupported LZ4 frame version")
            block_checksum = bool((flg >> 4) & 1)
            has_content_size = bool((flg >> 3) & 1)
            has_content_checksum = bool((flg >> 2) & 1)
            has_dict_id = bool(flg & 1)
            if has_content_size:
                pos += 8
            if has_dict_id:
                pos += 4
            pos += 1  # HC
            while pos + 4 <= n:
                raw_sz = struct.unpack_from("<I", data, pos)[0]
                pos += 4
                if raw_sz == 0:
                    if has_content_checksum:
                        pos += 4
                    break
                is_uncompressed = bool(raw_sz & 0x80000000)
                blk_sz = raw_sz & 0x7FFFFFFF
                blk = data[pos : pos + blk_sz]
                pos += blk_sz
                if block_checksum:
                    pos += 4
                if is_uncompressed:
                    out.extend(blk)
                else:
                    _decompress_lz4_block(blk, out)
        elif 0x184D2A50 <= magic <= 0x184D2A5F:
            pos += 4
            skip_sz = struct.unpack_from("<I", data, pos)[0]
            pos += 4 + skip_sz
        elif magic == 0 and all(b == 0 for b in data[pos:]):
            break
        else:
            raise ValueError(f"Unsupported LZ4 stream magic 0x{magic:08x} at offset {pos}")
    return bytes(out)


def decompress_kernel(kernel_path: Path) -> bytes:
    raw = kernel_path.read_bytes()

    # Always check compression headers first: compressed LZ4/gzip streams can
    # contain literal "IKCFG_ST" bytes while the payload/end marker is compressed.
    if raw[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(raw)
        except OSError:
            pass

    if raw[:4] in (b"\x02\x21\x4c\x18", b"\x04\x22\x4d\x18"):
        lz4_bin = shutil.which("lz4")
        if lz4_bin:
            res = subprocess.run([lz4_bin, "-d", "-c", str(kernel_path)], capture_output=True)
            if res.returncode == 0 and res.stdout:
                return res.stdout
        return _decompress_lz4(raw)

    if IKCFG_START in raw and IKCFG_END in raw:
        return raw

    return raw


def extract_ikconfig(blob: bytes) -> bytes:
    start = blob.find(IKCFG_START)
    if start == -1:
        raise ValueError("IKCFG_ST marker not found in kernel image")
    payload_start = start + len(IKCFG_START)
    end = blob.find(IKCFG_END, payload_start)
    if end == -1:
        raise ValueError("IKCFG_ED marker not found after IKCFG_ST")
    return gzip.decompress(blob[payload_start:end])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path, help="Path to boot/kernel (Image or Image.lz4)")
    parser.add_argument("output", type=Path, help="Output path for kernel-config.txt")
    args = parser.parse_args()

    blob = decompress_kernel(args.kernel)
    cfg = extract_ikconfig(blob)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(cfg)
    print(f"Extracted IKCONFIG ({len(cfg)} bytes) -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
