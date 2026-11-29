# PixelOS seventeen (`rothko`) Validation Status

## Pinned Stock Firmware Baseline: `OS3.0.308.0.WNNCNXM`

- **Vendor / ODM incremental**: `OS3.0.308.0.WNNCNXM` (`ro.vendor.build.security_patch=2026-02-01`, matching `BoardConfig.mk`)
- **System / Product base**: `BP2A.250605.031.A3` (`ro.build.version.security_patch=2026-08-01`)
- **Kernel**: `Linux/arm64 6.1.138` (`Image.lz4`, `rothko.dtb`, `kernel.config`, `vendor_ramdisk`, and `system_dlkm` match the pinned baseline; `dtbo.img` and 5 `vendor_dlkm/*.ko` modules are locked to `308` with 0 missing `modules.load*` entries)

## Stock Input & Fixup Audit (`4,420 / 4,420` raw inputs verified, `0` missing)

- **Device prebuilts (`device/xiaomi/rothko/device-prebuilts.json`)**: `778 / 778` inputs pinned and verified (`0` changed vs upstream base; all 3 `patchelf` targets unchanged).
- **Vendor / ODM blobs (`vendor/xiaomi/rothko/PUBLIC_PROVENANCE.json` & `integration-metadata/vendor-payload-lock.json`)**: `3,057 / 3,057` stock & post-fixup SHA-256 locks finalized (`baseline_status: fully-locked-308`, CN GMS excluded, `0` pending).
  - All `8` `patchelf-0_18`-mutated ELFs (`audio.primary.mediatek.so`, `vendor.mediatek.hardware.pq_aidl-impl.so`, `libmialgoengine.so`, `libmtk-ril.so`, `libmtkmipc-ril.so`, `libaalservice.so`, `libmmlpqImpl.so`, `libpqconfig.so`) have finalized post-fixup SHA-256 locks verified against `DT_NEEDED` and `tinyxml2` isolation invariants.
- **Kernel materials (`kernel-extraction/extraction-recipe.json`)**: `581 / 581` artifacts pinned and verified (`dtbo.img` + 5 `vendor_dlkm` `.ko` modules updated to `308`).
- **LHDC BT APEX encoders (`integration-metadata/lhdc/SHA256SUMS`)**: `4 / 4` encoders pinned and verified.
- **Fixup & patcher dry-run**: All binary patchers (`displayfeature`, `vibrator`, `nfc`, `audio_param`, `allocator_v2`, `tinyxml2_isolation`), all 5 `.rc`/VINTF regex fixups, and `beauty_region_fixup` passed validation against the unpacked `OS3.0.308.0.WNNCNXM` dump.

## Build & On-Device Runtime Acceptance (Milestone 1 Passed — 2026-11-29)

- **Clean full ROM build (`m pixelos` & `m images`, `userdebug`)**: Passed (`check-vintf-all`, `sepolicy_test`, compressed EROFS dynamic partitions `4.35 GiB < 8.99 GiB` budget, `0` device-tree Kotlin/CI warnings).
- **Framework resource ID alignment**: Verified `0x0105027b = dimen/navigation_bar_frame_height` and `0x01050378 = dimen/taskbar_stashed_size` (0 offset) after suffixing the 5 private `core/res` symbols with `zzzz_rothko_*`.
- **On-device runtime bringup (`rothko`, SELinux `Enforcing`)**: Verified first boot, 5G / voice / IMS, Wi-Fi & hotspot, Bluetooth, `MiuiCameraRothko`, Dolby Atmos, optical UDFPS & Face Unlock, `LiveDisplay` (`vendor.lineage.livedisplay-service.rothko`), gesture & 3-button navigation. See [KNOWN_ISSUES.md](KNOWN_ISSUES.md) for remaining edge-case test items.
