# rothko stock kernel extraction recipe

This source-only repository contains a 581-file hash-pinned extraction recipe for
`OS3.0.308.0.WNNCNXM`, not kernel/module binaries and not corresponding kernel source.
Use `scripts/unpack-hyperos.sh` and `scripts/prepare-local-inputs.py` with your own
matching `OS3.0.308.0.WNNCNXM` artifacts. Locally reconstructed `Image.lz4`,
DTB/DTBO, kernel config, modules, and module lists are Git-ignored.
No LK/preloader is selected. Source-built kernel/module work remains out of scope.
