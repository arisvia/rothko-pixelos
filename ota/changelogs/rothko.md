# PixelOS seventeen — Redmi K70 Ultra (`rothko`)

- Baseline: `OS3.0.308.0.WNNCNXM` (Android 17 / `seventeen`, Kernel `6.1.138`)
- Safe A/B OTA: only updates the 15 system/vendor/boot partitions (`LK`/`preloader`/low-level firmware untouched).
- Fixes & enhancements:
  - Fixed `framework-res` private resource ID alignment (`zzzz_rothko_*`) for prebuilt Pixel Launcher navigation bar & gesture pill.
  - Pruned legacy AOSP APKs (`BasicDreams`, `PhotoTable`, `BookmarkProvider`, `Stk`) and redundant `Aperture` camera.
  - Enabled short-focus UDFPS side skip layout (`config_useLegacyUdfpsUi`).
  - Added Xiaomi HyperCharge (`power_max`/`apdo_max`) wattage reporting in `RothkoHealth`.
  - Integrated PixelOS `Updater` with self-hosted GitHub OTA & local update import.
