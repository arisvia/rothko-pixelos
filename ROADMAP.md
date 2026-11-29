# Redmi K70 Ultra (`rothko`) PixelOS `seventeen` 演进路线

本文档记录 `rothko`（MT6989）基于 **`OS3.0.308.0.WNNCNXM`** 严格基线的阶段性成果与后续优化规划。

## 核心原则

1. **纯源码零闭源入仓**：所有私有 blob 与官方固件仅在本地/Runner 构建期解包提取并校验 SHA-256。
2. **零额外 APK 优先**：优先通过原生 HAL、Overlay、sysfs 与 PixelOS 原生设置解决需求。
3. **底层安全零触碰**：OTA 与刷机包永不包含 `lk`、`preloader` 及低层安全固件。

---

## 已完成阶段

### Milestone 0 — `OS3.0.308.0.WNNCNXM` 严格基线锁定 ✅
- 全量 4,420 项原始物料与 fixup 校验通过（778 设备预编译、3,057 vendor/ODM blob、581 内核物料、4 LHDC 编码器）。
- 清理 `307` 历史对比文件与国行 GMS 配置，优化单遍 `pigz` 解包与 Self-hosted Runner CI 工作流。

### Milestone 1 — 首版纯净编译与真机验收 ✅
- 完成 PixelOS `seventeen`（1,235 仓）同步、14 组平台补丁合入与完整构建（`check-vintf-all` / `sepolicy_test` 零错误，动态分区 `4.35 GiB < 8.99 GiB` 预算）。
- 锁定全部 3,057 项 vendor post-fixup 哈希（`baseline_status: fully-locked-308`，`0` pending）。
- 修复 `core/res` 私有资源命名（`zzzz_rothko_*`），消除 `framework-res.apk` `+2`/`+3` ID 偏移，恢复预编译 Pixel Launcher 正常导航栏与手势条。
- 真机验收通过（SELinux `Enforcing`）：5G / VoLTE / VoNR、Wi-Fi / 热点、蓝牙、原厂小米相机、Dolby Atmos、UDFPS 屏下指纹、原厂人脸解锁、原生 `LiveDisplay` 色彩配置文件。

### Milestone 2 — 零 APK 精简与原生体验收口 ✅
- **系统精简与相机去重**：移除 `BasicDreams`、`PhotoTable`、`BookmarkProvider`、`Stk` 及冗余 AOSP `Aperture` / `Camera2` / `ApertureLensLauncher`，保留原厂小米相机（GCam 由用户态自由安装）。
- **快充与生物识别细节**：`Health.cpp` 补齐 `/sys/class/power_supply/usb/{power_max,apdo_max,quick_charge_type}` 小米私有快充（最高 120W）功率上报；`Settings` 启用 `config_useLegacyUdfpsUi` 优化短焦指纹录入页布局。
- **原生 OTA 升级链路**：集成 PixelOS `Updater`（`net.pixelos.ota`）与 `scripts/generate-ota-json.py`，支持 GitHub Release 在线 OTA 与本地包无缝 A/B 升级。

---

## 后续规划（Milestone 3）

1. **高级触控与旁路供电（按需）**
   - 基于 `device/xiaomi/rothko/power/power-mode.cpp` 扩展 Xiaomi `TouchFeature`（高触控采样率 / 湿手模式 / 边缘防误触），以及基于 `/sys/class/power_supply/battery/input_suspend` 的旁路供电开关（沿用 `device/xiaomi/rothko/dolby` 极简无桌面图标 Settings 注入风格）。
2. **LE Audio / LC3 多设备流切换**
   - 结合支持 LC3 的蓝牙耳机（如水月雨 `MD-TWS-040`）实测并跟进上游 `packages/modules/Bluetooth` 修复。
3. **月度基线维护**
   - 按月同步 `PixelOS-AOSP/seventeen` 安全补丁并评估未来 HyperOS 底层更新。
4. **远期实验项（暂不排期）**
   - Novatek D1 独显芯片（`visdisplaysrv`）插帧/超分探索。
