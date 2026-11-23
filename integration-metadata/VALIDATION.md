# PixelOS seventeen (`rothko`) Validation Status

## Pinned Stock Firmware Baseline: `OS3.0.308.0.WNNCNXM`

- **Vendor / ODM incremental**: `OS3.0.308.0.WNNCNXM` (`ro.vendor.build.security_patch=2026-02-01`, matching `BoardConfig.mk`)
- **System / Product base**: `BP2A.250605.031.A3` (`ro.build.version.security_patch=2026-08-01`)
- **Kernel**: `Linux/arm64 6.1.138` (`Image.lz4`, `rothko.dtb`, `kernel.config`, `vendor_ramdisk`, and `system_dlkm` match the pinned baseline; `dtbo.img` and 5 `vendor_dlkm/*.ko` modules are locked to `308` with 0 missing `modules.load*` entries)

## Stock Input & Fixup Audit (`4,420 / 4,420` raw inputs verified, `0` missing)

- **Device prebuilts (`device/xiaomi/rothko/device-prebuilts.json`)**: `778 / 778` inputs pinned and verified (`0` changed vs upstream base; all 3 `patchelf` targets unchanged).
- **Vendor / ODM blobs (`vendor/xiaomi/rothko/PUBLIC_PROVENANCE.json` & `integration-metadata/vendor-payload-lock.json`)**: `3,057 / 3,057` stock SHA-256 inputs pinned and verified (CN GMS excluded).
  - `3,049` payloads carry finalized post-fixup SHA-256 locks (`3,023` unchanged + `26` ordinary unmodified blobs updated to `308`).
  - `8` changed critical `patchelf`-mutated ELFs (`audio.primary.mediatek.so`, `vendor.mediatek.hardware.pq_aidl-impl.so`, `libmialgoengine.so`, `libmtk-ril.so`, `libmtkmipc-ril.so`, `libaalservice.so`, `libmmlpqImpl.so`, `libpqconfig.so`) have raw `308` `stock_sha256` pinned under `pending_patchelf_308`; all 14 truly changed `.so` libraries match `vendor/xiaomi/rothko/Android.bp` `shared_libs` and `stock-runtime-compat.json` `DT_NEEDED` requirements (`100%`).
- **Kernel materials (`kernel-extraction/extraction-recipe.json`)**: `581 / 581` artifacts pinned and verified (`dtbo.img` + 5 `vendor_dlkm` `.ko` modules updated to `308`).
- **LHDC BT APEX encoders (`integration-metadata/lhdc/SHA256SUMS`)**: `4 / 4` encoders pinned and verified.
- **Fixup & patcher dry-run**: All binary patchers (`displayfeature`, `vibrator`, `nfc`, `audio_param`, `allocator_v2`, `tinyxml2_isolation`), all 5 `.rc`/VINTF regex fixups, and `beauty_region_fixup` passed validation against the unpacked `OS3.0.308.0.WNNCNXM` dump.

## Pending Validation

- Finalizing the 8 `pending_patchelf_308` post-`patchelf-0_18` output SHA-256 locks on a Linux build host (`python3 scripts/prepare-local-inputs.py --source-root ... --stock-root ... --finalize-patchelf-lock`).
- Full clean PixelOS `seventeen` source sync (`repo sync`), full `m images` / `m pixelos` build, and on-device runtime acceptance (see [KNOWN_ISSUES.md](KNOWN_ISSUES.md) for inherited scenario-level test items).
