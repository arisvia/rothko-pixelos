# Redmi K70 Ultra (`rothko`, MT6989) — PixelOS `seventeen` (Android 17)

基于 [`Xiaomi-MT6989-OSS`](https://github.com/Xiaomi-MT6989-OSS) `lineageos-24.0`（Android 17）移植到 **PixelOS `seventeen`（Android 17）** 的纯源码（source-only）单仓构建工程，严格锁定原厂 **`OS3.0.308.0.WNNCNXM`** 基线，已通过完整编译与真机起机验收（SELinux `Enforcing`）。

> **安全声明**：本仓库不包含任何私有二进制、`lk.img`、`preloader` 或底包固件；编译产物仅更新 15 个系统/内核/动态分区，**绝不触碰 `lk`、`preloader` 及低层安全固件**。

---

## 仓库结构

| 目录 / 文件 | 说明 |
| --- | --- |
| `device/xiaomi/rothko/` | PixelOS 设备树（`custom_rothko.mk`、120W 快充 `Health.cpp`、短焦 UDFPS 侧边跳过、Dolby Atmos、小米原厂相机、PixelOS `Updater` OTA 覆盖、国内 Captive Portal / NTP） |
| `vendor/xiaomi/rothko/` | 已剥离国行 GMS 的 `OS3.0.308.0.WNNCNXM` vendor 元数据与全量锁定（3,057 / 3,057 `fully-locked-308`，无私有二进制） |
| `kernel-extraction/` | `OS3.0.308.0.WNNCNXM` 内核/DTB/DTBO/内核模块提取配方（581 项） |
| `integration-metadata/` | 基线锁定文件（`baseline.json`、`vendor-payload-lock.json`）、LHDC 校验与验收记录（`VALIDATION.md`、`KNOWN_ISSUES.md`） |
| `local_manifests/rothko.xml` | 补充 PixelOS 缺失的 3 个固定依赖仓：`device/mediatek/sepolicy_vndr`、`hardware/mediatek`、`hardware/xiaomi` |
| `patches/` | 14 组平台补丁（含 `frameworks/base` `zzzz_rothko_*` 私有资源后缀修复，确保 `framework-res.apk` ID 零偏移兼容预编译 Pixel 应用） |
| `ota/` | PixelOS `Updater` 自托管 OTA 配置（`ota/rothko.json` 与 `ota/changelogs/rothko.md`） |
| `scripts/` | 环境初始化、免 root HyperOS 解包、源码同步/补丁合入、物料校验提取与 OTA JSON 生成脚本 |
| `.github/workflows/build-pixelos.yml` | 手动触发（`workflow_dispatch`）的 Self-hosted Runner 构建工作流 |

---

## 关键适配要点

- **PixelOS 入口与生态**：[`device/xiaomi/rothko/custom_rothko.mk`](device/xiaomi/rothko/custom_rothko.mk) 配置 1440p 开机动画、原厂便捷人脸 HAL（屏蔽 `ParanoidSense`）、Pixel GMS（剥离国行 GMS）、`LiveDisplay` 色彩预设，并精简 `BasicDreams`/`PhotoTable`/`BookmarkProvider`/`Stk` 及冗余 AOSP `Aperture` 相机（保留原厂小米相机，GCam 建议用户态自行安装）。
- **`framework-res` ID 零偏移**：`patches/frameworks__base.mbox` 将 5 个私有 `core/res` 符号命名为 `zzzz_rothko_*`（排在 `zen_mode_*` 之后），确保预编译 `NexusLauncherRelease.apk` 等 Pixel 应用引用的 `@*android:dimen/*`（如 `navigation_bar_frame_height`、`taskbar_stashed_size`）保持零偏移。
- **快充与生物识别**：[`Health.cpp`](device/xiaomi/rothko/health/Health.cpp) 结合标准 USB PD PDO 与 `/sys/class/power_supply/usb/{power_max,apdo_max,quick_charge_type}` 上报小米私有快充功率；`config_useLegacyUdfpsUi` 启用短焦指纹录入页侧边跳过按钮。

---

## 快速构建（Ubuntu 24.04 / 26.04 或 WSL2）

> 若使用 WSL2，源码目录（`~/pixelos`）与解包目录（`~/rothko-stock-308`）必须位于 WSL2 原生 ext4 文件系统，不要放在 `/mnt/c` 或 `/mnt/d`；32 GB 内存宿主机建议 `.wslconfig` 配置 `[wsl2]` `memory=24GB`、`swap=32GB`、`processors=16` 与 `[experimental]` `sparseVhd=true`。

```bash
# 1. 初始化编译环境
git clone https://github.com/arisvia/rothko-pixelos.git ~/rothko-pixelos
cd ~/rothko-pixelos
bash scripts/wsl-setup.sh

# 2. 免 root 解包 OS3.0.308.0.WNNCNXM 线刷包并严格校验
bash scripts/unpack-hyperos.sh \
  --input /path/to/rothko_images_OS3.0.308.0.WNNCNXM_*.tgz \
  --output ~/rothko-stock-308
python3 scripts/prepare-local-inputs.py --verify-only --stock-root ~/rothko-stock-308

# 3. 同步 PixelOS seventeen、合入补丁并提取物料
mkdir -p ~/pixelos/.repo/local_manifests
cd ~/pixelos
repo init -u https://github.com/PixelOS-AOSP/android_manifest.git -b seventeen --git-lfs --depth=1
cp -f ~/rothko-pixelos/local_manifests/rothko.xml .repo/local_manifests/rothko.xml
repo sync -c --no-clone-bundle --no-tags --force-sync --optimized-fetch --prune -j4

cd ~/rothko-pixelos
python3 scripts/stage-rothko-trees.py --source-root ~/pixelos
python3 scripts/apply-pixelos-patches.py --source-root ~/pixelos
python3 scripts/prepare-local-inputs.py --source-root ~/pixelos --stock-root ~/rothko-stock-308

# 4. 编译完整刷机包
cd ~/pixelos
source build/envsetup.sh
breakfast rothko userdebug
m pixelos
```

---

## 首次刷入与后续 OTA 更新

### 首次从 HyperOS（`OS3.0.307.0` / `OS3.0.308.0`）切换
> **重要**：刷机前请先备份 `lk_a/b`、`preloader_raw_a/b`、`nvram`、`nvdata`、`nvcfg`、`protect1/2`、`persist`、`seccfg`；若设备处于 `OS3.0.307.0` 或 `OS3.0.308.0`，**无需刷入任何官方底包 `.img`**。

```bash
# 1. Bootloader Fastboot 刷入 PixelOS 引导镜像与内嵌 Recovery 的 vendor_boot
fastboot flash --disable-verity --disable-verification vbmeta vbmeta.img
fastboot flash --disable-verity --disable-verification vbmeta_system vbmeta_system.img
fastboot flash --disable-verity --disable-verification vbmeta_vendor vbmeta_vendor.img
fastboot flash dtbo dtbo.img
fastboot flash boot boot.img
fastboot flash init_boot init_boot.img
fastboot flash vendor_boot vendor_boot.img
fastboot reboot recovery

# 2. 从 HyperOS 首次迁移需重置 super 元数据（将旧 qti_dynamic_partitions 切换为 9 GiB mediatek_dynamic_partitions）
# 在 PixelOS Recovery 选 Advanced -> Enter fastboot（或 adb reboot fastboot），确认 is-userspace: yes
fastboot wipe-super super_empty.img
fastboot reboot recovery

# 3. Recovery 中先 Factory reset -> Format data/factory reset，再 Apply update -> Apply from ADB
adb sideload PixelOS_rothko-17.0-*.zip
```

### 后续升级（保留数据）
- **在线 OTA / 本地更新**：打开「设置 → 系统 → 系统更新」，可直连 [`ota/rothko.json`](ota/rothko.json) 在线更新，或从右上角选择「本地更新」后台无缝 A/B 升级。
- **发布新 OTA 版本**：将 `PixelOS_rothko-*.zip` 上传到 GitHub Release 后，运行：
  ```bash
  python3 scripts/generate-ota-json.py \
    --zip /path/to/PixelOS_rothko-17.0-*.zip \
    --url https://github.com/arisvia/rothko-pixelos/releases/download/<tag>/<filename>.zip
  ```
  提交更新后的 `ota/rothko.json` 与 `ota/changelogs/rothko.md` 即可。

---

## 规划与验收

- 验收与基线状态：[`integration-metadata/VALIDATION.md`](integration-metadata/VALIDATION.md)
- 已知待测项：[`integration-metadata/KNOWN_ISSUES.md`](integration-metadata/KNOWN_ISSUES.md)
- 后续演进路线：[`ROADMAP.md`](ROADMAP.md)
