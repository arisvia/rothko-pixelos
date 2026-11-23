# Redmi K70 Ultra (`rothko`) PixelOS `seventeen` 后续规划

本文档记录 `rothko`（MT6989）完成 **`OS3.0.308.0.WNNCNXM`** 基线锁定之后，从首版纯净起机验收、零 APK 原生能力增强到极简 Pixel 风格设置插件的分阶段规划。

---

## 核心原则

1. **零私有二进制入仓**：保持纯源码仓（source-only）；官方线刷包与私有 blob 仅在构建时解包提取，是否将 `firmware` / 卡刷底包一同打包属于后续产物打包策略，与源码仓分离。
2. **先出纯净首版，再做删减增强**：优先确保 PixelOS `seventeen` 干净编通并通过真机基础起机验收，建立可回退基线后，再逐步推进精简与增强。
3. **无额外 APK 优先**：凡能通过原生 HAL、Overlay、sysfs、系统属性或 `PRODUCT_PACKAGES` 过滤解决的能力，一律不新增 APK。
4. **按需极简 Pixel Expressive 插件**：仅针对硬件底层已有支持但 PixelOS 原生 `Settings` 缺失入口的特性，仿照 [`device/xiaomi/rothko/dolby`](device/xiaomi/rothko/dolby/) 模式构建无桌面图标的 Settings 注入插件（`Theme.SubSettingsBase.Expressive` + `SettingsLibDefaults` + `com.android.settings.action.IA_SETTINGS`）。

---

## Milestone 0 — `OS3.0.308.0.WNNCNXM` 严格基线收口（已完成）

- **全量物料核对**：4,420 项 `OS3.0.308.0.WNNCNXM` 原始物料校验通过（0 缺失）：
  - `device-prebuilts`（778/778）与 LHDC 编码器（4/4）与 307 一致；
  - 内核侧仅 `dtbo.img` 与 5 个 `vendor_dlkm/*.ko` 更新，`Image.lz4` / `rothko.dtb` / `kernel.config` / `vendor_ramdisk` / `system_dlkm` 全部未变；
  - vendor 侧仅 26 个普通文件与 8 个需经 `patchelf-0_18` 隔离/重写 `DT_NEEDED` 的 ELF 变更，其余 3,023 个文件未变；全部二进制 patcher、`.rc`/VINTF 正则 fixup 及 `tinyxml2` 隔离试运行通过。
- **307 历史与冗余配置清理**：移除 `OS3.0.307` 历史回放/对比文件与未使用的国行 GMS 权限/sysconfig XML，移除 `--hash-mode relaxed`，固定单一严格 `OS3.0.308.0.WNNCNXM` 模式。
- **工具与 CI 优化**：修复 `scripts/tools/extract_ikconfig.py` LZ4 头检测逻辑并提供纯 Python LZ4 回退；优化 `.github/workflows/build-pixelos.yml`（默认 `shallow_sync: true`、`use_ccache: false`、`SOONG_GOMEMLIMIT=16GiB`、`NINJA_HIGHMEM_NUM_JOBS=2`）。

---

## Milestone 1 — 云端首版纯净构建与真机验收（下一步）

### 1.1 云端 `sync-and-patch` 上游兼容检查点

首次同步 `PixelOS-AOSP/seventeen` 并运行 `apply-pixelos-patches.py` 时，重点核对：

1. **`R.bool.config_screen_off_udfps_default_on`**：确认 `patches/frameworks__base.mbox` 与 `device/xiaomi/rothko/overlay/frameworks/base/core/res/res/values/config.xml` 在当前 `seventeen` 上游可干净编过且无资源符号冲突。
2. **Lineage 接口与兼容库**：确认 `hardware/lineage/interfaces`（`livedisplay`、`light-service.lineage`、`power-libperfmgr`）与 `hardware/lineage/compat` 是否包含在 PixelOS `seventeen` 默认 manifest 中，若缺失需及时补充到 `local_manifests/rothko.xml`。
3. **`vendor/apn` 路径与补丁**：确认 `vendor/apn` 仓库路径及 `patches/vendor__apn.mbox` 合入无冲突。
4. **固定可编通清单快照**：首个干净编译通过的源码树导出 `repo manifest -r` 快照存档，确保后续改动可复现。

### 1.2 Linux 首次锁定剩余 8 个 `patchelf-0_18` ELF 哈希

在 Linux 构建宿主机第一次解包并提取 308 私有物料时运行：

```bash
python3 scripts/prepare-local-inputs.py \
  --source-root <src> \
  --stock-root <stock> \
  --finalize-patchelf-lock
```

校验 `DT_NEEDED` 与 `tinyxml2` 隔离不变量后，将 8 个 ELF 经 `patchelf-0_18` 处理后的最终 SHA256 回写并提交到 [`integration-metadata/vendor-payload-lock.json`](integration-metadata/vendor-payload-lock.json)（清空 `pending_patchelf_308`）与 [`vendor/xiaomi/rothko/PUBLIC_PROVENANCE.json`](vendor/xiaomi/rothko/PUBLIC_PROVENANCE.json)。

### 1.3 构建检查与产物清单导出

1. 先执行 `m images` 检查 VINTF manifest 兼容性、SEPolicy 策略以及 `super` 动态分区总占用（**必须低于 8.99 GiB**，覆盖 Pixel GMS 与 `MiuiCameraRothko`）。
2. 执行 `m pixelos` 生成首版纯净刷机包，并导出 `$OUT/installed-files*.txt` 作为 Milestone 2 精简对账基准。

### 1.4 真机验收清单

- **基础与通信**：首次开机进桌面、5G / VoLTE / VoNR / IMS 通话与短信、Wi-Fi 7 (SAE)、蓝牙 / LHDC / LE Audio (LC3)、NFC / eSE。
- **生物识别与显示音频**：亮屏/息屏 UDFPS 指纹、原厂便捷人脸解锁（480x640 HAL 预览）、AOD 与 HBM 自动亮度策略、Dolby Atmos 音效。
- **相机、支付与生态**：
  - `MiuiCameraRothko` 满分辨率拍照、多摄切换与录像稳定性，以及与默认相机共存表现；
  - 微信 / 支付宝 Soter & IFAA 生物支付链路；
  - Play Integrity、Google Play 商店对消息/电话等核心 Google 系统应用的正常更新，以及 Google `PackageInstaller` 行为。

---

## Milestone 2 — 零 APK 系统精简与原生 HAL/配置增强

### 2.1 仅剔除远古过时 AOSP APK（保留现代系统应用）

严格基于 Milestone 1 导出的 `installed-files*.txt`，在 `device/xiaomi/rothko/custom_rothko.mk` 中使用 `PRODUCT_PACKAGES := $(filter-out ...)` 精准剔除确认存在且无用处的远古 AOSP 应用：

- **远古屏保**：`BasicDreams`、`PhotoTable`
- **远古浏览器书签同步**：`BookmarkProvider`、`PartnerBookmarksProvider`
- **远古动态壁纸包**：仅剔除老旧静态/过时动态壁纸示例包（**保留 `LiveWallpapersPicker`** 以保障 Pixel 动态壁纸正常选用）
- **可选按需评估**：`Stk`（SIM 卡应用）、`EasterEgg`、`BuiltInPrintService`
- **保留策略**：全部现代 Google / Pixel 系统应用（信息、电话、Gboard、Google `PackageInstaller` 等）完整保留，交由 Google Play 商店持续更新。

### 2.2 原生 HAL 与系统配置增强（零额外 APK）

1. **120W 快充精准状态上报**：扩展 `device/xiaomi/rothko/health/Health.cpp`，在现有 `USB_PD` PDO 解析之外补齐小米私有 120W 快充 sysfs 功率/档位上报。
2. **80% 充电上限**：优先复用 Android / PixelOS 原生电池保护或 Charging Control HAL，不单独引入第三方电池管控 APK。
3. **相机收口与 GCam 兼容**：待 Milestone 1 实测确认 `MiuiCameraRothko` 满像素拍照与多摄录像稳定后，在 `device/xiaomi/rothko/camera/Android.bp` 启用 `overrides` 覆盖冗余默认相机，并确保不与第三方 GCam 包名冲突；若仍存在传感器/模式缺陷则保持共存并继续修复。
4. **Pixel 特性与日常体验核对**：按需完善 Pixel feature XML（兼顾 Play Integrity）、国内可用 Captive Portal 配置、Google 电话通话录音支持等。
5. **工程卫生与解包提速**：
   - 去重 `device/xiaomi/rothko/vendor.prop` 中从上游继承的 4 组重复属性（`bluetooth.profile.vcp.controller.enabled`、`media.c2.dmabuf.padding`、`ro.vendor.mtk_c2k_support`、`persist.vendor.mtk_sim_switch_policy`）；
   - 优化 `scripts/unpack-hyperos.sh`：改用 `pigz` 单遍解压替代 `tar -tf` + `tar -xf` 双遍解压，并在 `simg2img` 转换完成后立即删除临时稀疏 `super.img`，节省约 10 GB 临时空间。

---

## Milestone 3 — 极简 Pixel Expressive 设置插件（仅限原生 Settings 无入口特性）

所有插件均遵循 `device/xiaomi/rothko/dolby` 统一工程规范：**无桌面启动器图标**、不侵入 framework 源码，仅通过 `com.android.settings.action.IA_SETTINGS` 注入系统设置对应分区，采用 `Theme.SubSettingsBase.Expressive` 与 `SettingsLibDefaults` 样式：

1. **显示色彩风格入口（优先）**
   - 在「设置 -> 显示」中暴露底层已就绪的 `vendor.lineage.livedisplay-service.rothko`（`IDisplayModes` AIDL -> Xiaomi `DisplayFeature` + MTK PQ），补回 PixelOS 剥离 `LineageParts` 后缺失的色彩预设切换能力。
2. **高级触控与游戏旁路供电（按需）**
   - 基于 `device/xiaomi/rothko/power/power-mode.cpp` 扩展 Xiaomi `TouchFeature`（高触控采样率 / 游戏触控响应 / 湿手模式 / 边缘防误触），以及仅在原生设置确实缺失入口时提供 `input_suspend` 旁路供电开关。
3. **分应用刷新率（60 / 90 / 120 / 144 Hz，条件性）**
   - 仅当真机核实 PixelOS `seventeen` 原生设置缺乏分应用刷新率控制时引入。
4. **远期实验项（暂不排期）**
   - Novatek D1 独显芯片（`visdisplaysrv`）插帧与画质增强能力探索。
