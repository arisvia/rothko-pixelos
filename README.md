# Redmi K70 Ultra (`rothko`, MT6989) — PixelOS `seventeen` (Android 17)

基于 [`Xiaomi-MT6989-OSS`](https://github.com/Xiaomi-MT6989-OSS) 的 `lineageos-24.0`（Android 17）移植到 **PixelOS `seventeen`（Android 17）** 的单仓构建工程，面向 **Windows 11 + WSL2（Ubuntu 24.04）+ GitHub Actions Self-hosted Runner**。

---

## 仓库结构

| 目录 / 文件 | 说明 |
| --- | --- |
| `device/xiaomi/rothko/` | 适配 PixelOS 的设备树（`custom_rothko.mk`、`AndroidProducts.mk`、已剥离国行 GMS 配置、按 `WITH_STOCK_METOKNLP=true` 门控 MetokNLP、修复 PixelOS Settings 刷新率/人脸 overlay） |
| `vendor/xiaomi/rothko/` | 已剥离国行 GMS（`GmsCore` / `GooglePlayServicesUpdater` / `GoogleServicesFramework` / `cn.google.services.xml`）的 vendor 元数据与构建声明（不含私有二进制） |
| `kernel-extraction/` | 预编译内核/DTB/DTBO/内核模块提取配方（同步到 `$SOURCE/device/xiaomi/rothko-kernel`） |
| `integration-metadata/` | 上游 `OS3.0.307.0.WNNCNXM` 基线锁定文件、LHDC `Android.bp` & `SHA256SUMS` 与移植元数据 |
| `local_manifests/rothko.xml` | 补充 PixelOS 缺失的 3 个固定 commit 依赖仓：`device/mediatek/sepolicy_vndr`、`hardware/mediatek`、`hardware/xiaomi` |
| `patches/` | 14 组已实测基于 `PixelOS-AOSP` `seventeen` 干净 `git am --3way` 合入的平台补丁（跳过 `lineage-sdk` / `LineageParts`；`packages/apps/Settings` 已剥离 `ColorMode*`） |
| `scripts/` | WSL2 环境初始化、免 root HyperOS 解包、`308 vs 307` 差异体检（含二进制 patch 干跑）、树同步、补丁合入与私有物料提取脚本 |
| `.github/workflows/build-pixelos.yml` | 手动触发（`workflow_dispatch`）的 WSL2 Self-hosted Runner 工作流，支持 `check-308` / `sync-and-patch` / `extract-only` / `build-only` / `full-build` |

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

## 快速上手（WSL2 + Self-hosted Runner）

### 1. 配置 Windows `.wslconfig`
在 Windows `C:\Users\<用户名>\.wslconfig` 写入后，在 PowerShell 执行 `wsl --shutdown` 重启 WSL2：

```ini
[wsl2]
memory=26GB
swap=32GB
processors=16
```

### 2. 初始化 WSL2 Ubuntu 24.04 环境
> 重要：源码目录（`~/pixelos`）与解包目录（`~/rothko-stock-308`）必须位于 WSL2 原生 ext4 文件系统下，**不要**放在 `/mnt/c` 或 `/mnt/d`。

```bash
git clone https://github.com/arisvia/rothko-pixelos.git ~/rothko-pixelos
cd ~/rothko-pixelos
bash scripts/wsl-setup.sh
```

### 3. 解包本地 `OS3.0.308.0.WNNCNXM` 线刷包（免 root / 免 loop mount）
```bash
# 假设线刷包在 Windows D 盘，例如 /mnt/d/rothko_images_OS3.0.308.0.WNNCNXM_...tgz（或已解压的 images 目录）
bash scripts/unpack-hyperos.sh \
  --input /mnt/d/你的308线刷包.tgz \
  --output ~/rothko-stock-308
```

### 4. 运行 `check-308` 差异体检
本地直接跑或通过 GitHub Actions 触发 `Build PixelOS seventeen (rothko)` -> `action: check-308`：

```bash
python3 scripts/check-308-diff.py \
  --stock-root ~/rothko-stock-308 \
  --json-out reports/check-308-report.json \
  --markdown-out reports/check-308-report.md \
  --fail-on-fixup-error
```

脚本会对比 `308` 与 `307` 哈希锁（忽略已剔除的 4 个 CN GMS 文件），并对发生变化的 `displayfeature`、`vibrator`、`nfc`、`allocator_v2`、`tinyxml2` 等关键魔改二进制**实际干跑一次 patcher**，确认无指令/符号偏移失效后再进入同步与编译阶段。