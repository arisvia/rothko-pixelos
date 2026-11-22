#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Extract IKCONFIG (kernel-config.txt) from a compressed or raw Linux kernel image."""

from __future__ import annotations

import argparse
import gzip
import shutil
import subprocess
import sys
from pathlib import Path

IKCFG_START = b"IKCFG_ST"
IKCFG_END = b"IKCFG_ED"


def decompress_kernel(kernel_path: Path) -> bytes:
    raw = kernel_path.read_bytes()
    if IKCFG_START in raw:
        return raw

    # Try gzip first if magic matches
    if raw[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(raw)
        except OSError:
            pass

    # Try lz4 CLI (handles both LZ4 legacy 0x184c2102 and LZ4 frame 0x184d2204)
    lz4_bin = shutil.which("lz4")
    if lz4_bin:
        res = subprocess.run([lz4_bin, "-d", "-c", str(kernel_path)], capture_output=True)
        if res.returncode == 0 and res.stdout:
            return res.stdout

    return raw


def extract_ikconfig(blob: bytes) -> bytes:
    start = blob.find(IKCFG_START)
    if start == -1:
        raise ValueError("IKCFG_ST marker not found in kernel image (ensure lz4 is installed for Image.lz4)")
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
