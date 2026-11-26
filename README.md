# Redmi K70 Ultra (`rothko`, MT6989) — PixelOS `seventeen` (Android 17)

基于 [`Xiaomi-MT6989-OSS`](https://github.com/Xiaomi-MT6989-OSS) 的 `lineageos-24.0`（Android 17）移植到 **PixelOS `seventeen`（Android 17）** 的单仓构建工程，固定以 **`OS3.0.308.0.WNNCNXM`** 为唯一严格基线，面向 **Linux / WSL2（Ubuntu 24.04）+ GitHub Actions Self-hosted Runner**。

---

## 仓库结构

| 目录 / 文件 | 说明 |
| --- | --- |
| `device/xiaomi/rothko/` | 适配 PixelOS 的设备树（`custom_rothko.mk`、`AndroidProducts.mk`、已剥离国行 GMS 配置、按 `WITH_STOCK_METOKNLP=true` 门控 MetokNLP、修复 PixelOS Settings 刷新率/人脸 overlay） |
| `vendor/xiaomi/rothko/` | 已剥离国行 GMS（`GmsCore` / `GooglePlayServicesUpdater` / `GoogleServicesFramework` / `cn.google.services.xml`）的 `OS3.0.308.0.WNNCNXM` vendor 元数据与构建声明（不含私有二进制） |
| `kernel-extraction/` | `OS3.0.308.0.WNNCNXM` 预编译内核/DTB/DTBO/内核模块提取配方（同步到 `$SOURCE/device/xiaomi/rothko-kernel`） |
| `integration-metadata/` | `OS3.0.308.0.WNNCNXM` 基线锁定文件、LHDC `Android.bp` & `SHA256SUMS` 与移植元数据 |
| `local_manifests/rothko.xml` | 补充 PixelOS 缺失的 3 个固定 commit 依赖仓：`device/mediatek/sepolicy_vndr`、`hardware/mediatek`、`hardware/xiaomi` |
| `patches/` | 14 组基于 `PixelOS-AOSP` `seventeen` 干净 `git am --3way` 合入的平台补丁（跳过 `lineage-sdk` / `LineageParts`；`packages/apps/Settings` 已剥离 `ColorMode*`） |
| `scripts/` | Ubuntu 24.04 环境初始化、免 root HyperOS 解包、树同步、补丁合入与 `OS3.0.308.0.WNNCNXM` 严格校验/物料提取脚本 |
| `.github/workflows/build-pixelos.yml` | 手动触发（`workflow_dispatch`）的 Self-hosted Runner 工作流，支持 `check-env` / `verify-stock` / `sync-and-patch` / `extract-only` / `build-only` / `full-build` |
| `ROADMAP.md` | 首版纯净起机验收与后续零 APK 增强、极简 Pixel 风格设置插件的分阶段规划 |

---

## 移植关键适配说明

1. **PixelOS 产品入口与变量求值顺序（`device/xiaomi/rothko/custom_rothko.mk`）**
   - 在 `inherit-product vendor/custom/config/common_full_phone.mk` **之前**设置：
     - `TARGET_SCREEN_WIDTH := 1440`（`bootanimation_pixelos` 仅支持 `720`/`1080`/`1440`，1.5K 1220p 屏幕选用 1440p 动画）
     - `TARGET_PROVIDES_FACE_UNLOCK_HAL := true`（使用原厂便捷人脸 HAL，阻止 PixelOS 引入 `ParanoidSense` 及其冲突的 `android.hardware.biometrics.face.xml`）
   - 编译命令：`source build/envsetup.sh && breakfast rothko userdebug && m pixelos`
2. **GMS 与网络定位去重**
   - 移除 `device.mk`、`proprietary-files.txt`、`vendor/xiaomi/rothko/{Android.bp,rothko-vendor.mk}` 中的国行 GMS 配置与 3 个预装 APK，完全使用 PixelOS 内置 `vendor/pixel/gms`。
   - 将 `network-location.mk` 与 `overlay-metoknlp/.../network_location.xml` 门控在 `WITH_STOCK_METOKNLP=true` 下（默认关闭，使用 Pixel GMS 定位）。
3. **PixelOS Settings Overlay 修复**
   - 替换 LineageOS 专属且 PixelOS 不存在的 `config_show_min_refresh_rate_switch` / `config_show_peak_refresh_rate_switch`，改为 PixelOS 原生 `config_show_advanced_refresh_rate=true`、`config_face_attention_supported=false` 以及 `config_face_enroll_hal_owns_camera=true`（`480x640` 预览）。
4. **平台补丁（14 组有效，2 组跳过）**
   - 跳过：`lineage-sdk.mbox`、`packages__apps__LineageParts.mbox`
   - 裁剪：`packages__apps__Settings.mbox` 剥离 `ColorMode*` 5 个文件，保留 LHDC 蓝牙菜单、`FaceFeatureProviderImpl` 缓存回退和 `DarkModeSchedule` 修复
   - 其余 13 组补丁原样通过 `git am --3way` 合入。

---

## 快速上手（Linux / Cloud Runner 或 WSL2）

### 1. 初始化 Ubuntu 24.04 / 26.04 编译环境
> 若使用 WSL2，源码目录（`~/pixelos`）与解包目录（`~/rothko-stock-308`）必须位于 WSL2 原生 ext4 文件系统下，**不要**放在 `/mnt/c` 或 `/mnt/d`；32 GB 宿主机建议 `.wslconfig` 的 `[wsl2]` 段设为 `memory=24GB`、`swap=32GB`、`processors=16`，`[experimental]` 段设为 `sparseVhd=true`。

```bash
git clone https://github.com/arisvia/rothko-pixelos.git ~/rothko-pixelos
cd ~/rothko-pixelos
bash scripts/wsl-setup.sh
```

### 2. 解包 `OS3.0.308.0.WNNCNXM` 线刷包（免 root / 免 loop mount）
```bash
bash scripts/unpack-hyperos.sh \
  --input /path/to/rothko_images_OS3.0.308.0.WNNCNXM_*.tgz \
  --output ~/rothko-stock-308
```

### 3. 严格校验解包物料与全部二进制/正则 fixup
```bash
python3 scripts/prepare-local-inputs.py \
  --verify-only \
  --stock-root ~/rothko-stock-308 \
  --json-out reports/verify-stock-308.json \
  --markdown-out reports/verify-stock-308.md
```

### 4. 同步 PixelOS `seventeen`、合入补丁并提取私有物料
```bash
mkdir -p ~/pixelos/.repo/local_manifests
cd ~/pixelos
repo init -u https://github.com/PixelOS-AOSP/android_manifest.git -b seventeen --git-lfs --depth=1
cp -f ~/rothko-pixelos/local_manifests/rothko.xml .repo/local_manifests/rothko.xml
repo sync -c --no-clone-bundle --no-tags --force-sync --optimized-fetch --prune -j4

cd ~/rothko-pixelos
python3 scripts/stage-rothko-trees.py --source-root ~/pixelos
python3 scripts/apply-pixelos-patches.py --source-root ~/pixelos
python3 scripts/prepare-local-inputs.py \
  --source-root ~/pixelos \
  --stock-root ~/rothko-stock-308 \
  --finalize-patchelf-lock
```
