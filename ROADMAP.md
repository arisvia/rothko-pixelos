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

### Milestone 3 — 音频、游戏、旁路充电与主力日用稳定性收口 ✅
- **蓝牙 LE Audio / LC3 端到端修复**：修复 MT6639 单向 MEDIA 流 HCI `0x11`、主机 SW LC3 采样率同步、VBC 空元数据锁死，以及 `establish_cis` 竞态闪退（`CisCreate()` 状态守卫与 `btm_iso_impl.h` 防重入）。
- **游戏底层与触控联动**：`powerhint.json` 新增 `GAME` / `GAME_LOADING`，`Mode::GAME` 联动小米 `ITouchFeature mode=0` 触控游戏模式，原生融入系统游戏信息中心。
- **硬件旁路充电（`RothkoCharging`）**：基于硬件节点 `battery/night_charging`（实测 0 mA），开机自动复位，提供快捷设置瓷贴与「设置 → 电池」入口，`Health.cpp` 旁路时上报 `NOT_CHARGING`。
- **自动亮度与日用日志清零**：优化 `RothkoBrightnessPolicy` 看门狗阈值与 `config_autoBrightnessAdjustmentMaxGamma`（180%）；清零 `Gralloc5Mapper`（`SMPTE2094_50`）、`clientRGBNotifier` 轮询与 `vtservice_aidl` 三大刷屏风暴；补齐 12GB LMKD 参数与 `mi_thermald` SELinux 权限。

---

## 后续规划（Milestone 4 — Phase 1 + Phase 2 已编验并实机验收通过）

1. **灵动岛（Dynamic Island）与液态玻璃（Liquid Glass）交互升级（Phase 1 + Phase 2 已实机验收 ✅）**
   - 已落地并完成实机验收：`rothkoglass` AGSL 液态玻璃引擎（`remember(style)` 持久缓存避免 120Hz 重复编译）、`rothkoisland` 灵动岛（媒体 / 120W 与旁路充电 / 蓝牙 LE Audio / 原生持续活动芯片收编 / 通知预览 + 零 `relayoutWindow` 模糊背景与目标触摸区）、系统级音量/QS/亮度条/媒体/通知卡片液态玻璃扩展、`KawaseBlurDualFilterV2` TBDR 模糊优化及 `RothkoVisuals` 设置注入模块；详见 [docs/DYNAMIC_ISLAND_LIQUID_GLASS_PLAN.md](docs/DYNAMIC_ISLAND_LIQUID_GLASS_PLAN.md)。
   - 后续按需推进 Phase 3（锁屏 NowBar、应用通知白名单/屏蔽管理、RenderEngine 跨窗口折射评估）。
2. **常规收口与在线 OTA 闭环**
   - ✅ 已完成 `hal_batteryantiaging_default.te` 权限清理（`sysfs_power_supply` 扩为 `r_dir_file`）。
   - 待稳定版构建完成后上传至 Cloudflare R2，运行 `scripts/generate-ota-json.py` 发布 `ota/rothko.json` 与 `ota/changelogs/rothko.md`。
3. **月度基线维护**
   - 按月同步 `PixelOS-AOSP/seventeen` 安全补丁并评估未来 HyperOS 底层更新。
4. **远期实验项（暂不排期）**
   - Novatek D1 独显芯片（`visdisplaysrv`）插帧/超分探索。
