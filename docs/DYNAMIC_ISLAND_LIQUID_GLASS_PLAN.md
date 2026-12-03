# 灵动岛（Dynamic Island）与液态玻璃（Liquid Glass）演进规划

本文档记录基于 `rothko`（MT6989 / Immortalis-G720 MC12）与 **PixelOS `seventeen`（Android 17 `cp2a`）** 底座，在参考 **AxionOS（AxionAOSP `lineage-23.2`）** 优秀架构设计的前提下，推进「灵动岛」与「液态玻璃」两项交互特性的技术选型、架构约束与分阶段迭代方案。

---

## 1. 底座现状与 AxionOS 调研结论

### 1.1 当前 PixelOS 17 底座优势
- **图形与模糊管线**：设备端已启用 `ro.surface_flinger.supports_background_blur=1`，Android 17 `frameworks/native/libs/renderengine/skia/filters/` 原生提供 `KawaseBlurDualFilterV2` 及预分配缓冲标志（`window_blur_kawase2_preallocate_buffers`）；SystemUI 内置 `Flags.notificationShadeBlur()`、完整 Jetpack Compose 编译链与 AGSL `RuntimeShader` 支持。
- **实时活动事件源**：SystemUI 原生已具备 `statusbar/chips/`（通话、录屏、投屏）与 `statusbar/notification/promoted/`（Android 16/17 Promoted Notifications / Live Updates 实时活动提取器）。
- **硬件联动基础**：已落地的 `RothkoCharging`（120W 快充功率与 `night_charging` 硬件旁路充电）、`Mode::GAME` 触控联动以及稳定的 LE Audio / LC3 蓝牙栈，均可直接作为灵动岛的原生状态事件源。

### 1.2 AxionOS 调研结论：取其精华、避其重耦

| 模块 / 来源 | 核心思路 | 借鉴结论 |
|---|---|---|
| **RenderEngine `GlassBlurFilter`** (`Axion_research_docs/blur_optimization_research.md`) | 面向 TBDR 移动 GPU：3 帧 VSync 表面池（`kPoolCapacity = 3` + 尺寸变更回收）、中间层强制 `kOpaque_SkAlphaType` + `kRGBA_8888_SkColorType`、`canvas->discard()` 规避 GMEM Unresolve、单 Shader 管线减少 `VkPipeline` 切换 | **高价值借鉴**：Immortalis-G720 同属 TBDR 架构，可在开启大半径玻璃模糊时对照吸收，稳住 120Hz 帧率与低功耗 |
| **`axdynamicbar`** (`packages/SystemUI/.../axdynamicbar/`) | 45 个 Kotlin/Compose 文件，清晰 `data`（多事件源）→ `domain`（聚合裁剪）→ `ui/compose`（折叠胶囊 / 锁屏 NowBar / 展开面板）分层；通过 `AospChipIslandManager` 收编原生状态栏芯片避免冲突 | **借鉴分层与芯片收编思路，轻量自研**：不整包照搬（规避 `android_axion_sdk` 依赖与 Android 16 → 17 Flexiglass/SceneContainer API 漂移） |
| **AGSL 3D 折射 Shader** (`SystemUI` UDFPS 折射动效) | 纯 AGSL `RuntimeShader` 片段着色器实现光学折射高光，无外部依赖 | **直接复用思路**：用于液态玻璃卡片边缘菲涅尔折射、微色散高光与胶囊形变质感 |
| **独立特权 App 化** (`GameSpace` / `AxDiagnostics`) | 非核心系统 UI 能力以独立包形式提供，降低 `frameworks/base` 侵入 | **沿用**：后续配套设置与诊断/游戏扩展保持独立，最小化 `.mbox` 补丁体积 |
| **`AxDragonite` / `android_axion_sdk` / `AxAnimationEngine`** | 深度侵入 `AMS`、`Process`、`SurfaceFlinger` 亲和性与自建 cgroup，耦合度高 | **不搬运**：避免与 MT6989 原厂 `powerhint.json` / MediaTek GED 调度冲突，并防止 PixelOS 上游月更补丁爆炸 |

---

## 2. 架构约束与硬红线

1. **零 `framework-res` ID 偏移**：所有新增字符串、尺寸、样式、开关资源均置于 `SystemUI/res`（或独立设置包/Overlay），**绝不**向 `frameworks/base/core/res` 追加未按 `zzzz_rothko_` 隔离的私有符号。
2. **最小侵入 `.mbox` 补丁策略**：
   - 新增模块放在独立包名目录（如 `packages/SystemUI/src/com/android/systemui/rothkoisland/` 与 `.../rothkoglass/`），对 PixelOS 上游现有文件仅保留极少量挂载点（目标 ≤ 6 个 hook 文件）。
   - 保持独立 commit 拆解，方便按月同步 `PixelOS-AOSP/seventeen` 时无痛 `git am --3way`。
3. **可完整开关回退**：灵动岛与液态玻璃均提供独立系统设置开关（默认可控，支持一键回退至纯净 PixelOS 原生观感与默认功耗路径）。
4. **120Hz 流畅度与显示安全**：严禁在主线程做逐帧截屏拷屏；横屏全屏游戏/视频场景自动退让隐藏；锁屏与 AOD 严格遵循现有低功耗与防烧屏策略。

---

## 3. 技术方案设计

### 3.1 灵动岛（Dynamic Island）
采用 **SystemUI 原生 Jetpack Compose 轻量独立模块**（参考 `axdynamicbar` 的 `data / domain / ui` 三层架构）：

- **事件聚合层（`data` + `domain`）**：
  - 统一事件模型 `IslandEvent`（优先级队列、合并/防抖、自动收起计时器）。
  - **Phase 1 核心事件源**：
    1. **媒体播放**：封面缩略图、动态音频波形、展开切歌/进度拖拽/音频输出切换；
    2. **充电与旁路状态**：联动 `RothkoCharging`，区分普通充电 / 120W 快充功率提示 / 硬件旁路充电（0 mA 绿盾/图标）；
    3. **蓝牙与音频设备**：耳机连接弹窗、LE Audio / 电量提示；
    4. **原生持续活动收编**：接管/兼容通话、录屏、投屏、计时器及 Android 17 `PromotedNotification` 胶囊，避免与左上角原生芯片重复显示；
    5. **轻量通知预览**：关键消息短时弹出胶囊，支持展开快捷查看。
- **UI 渲染层（`ui/compose`）**：
  - 精准适配 `rothko` 居中挖孔坐标（基于 `DisplayCutout` 动态读取，不写死像素）；
  - 折叠态（黑底/暗玻璃融孔胶囊）↔ 展开态（液态玻璃大卡片）使用 Compose `SpringSpec` 物理阻尼形变；
  - 触摸区域精确裁剪，非交互区零事件拦截；横屏/全屏沉浸自动隐藏。

### 3.2 液态玻璃（Liquid Glass）
采用 **SurfaceFlinger 跨窗口模糊 + AGSL 光学折射高光** 的混合渲染管线，兼顾真实质感与 120Hz 性能：

1. **Layer 1 — 跨窗口背景模糊（SurfaceFlinger）**：
   - 复用 `SurfaceControl.setBackgroundBlurRadius` 与 `KawaseBlurDualFilterV2`，实现零拷屏、支持背后动态视频/滚动内容的实时背景模糊。
   - 在 Phase 2 中对照 Axion `GlassBlurFilter` 优化 `frameworks/native/libs/renderengine/skia/filters/`：核验 3 帧表面池、Opaque 32-bit 中间格式与 `canvas->discard()`，压低大半径模糊下的 GPU 带宽占用。
2. **Layer 2 — 液态光学边缘与折射（AGSL `RuntimeShader`）**：
   - 基于圆角矩形/胶囊 SDF（有向距离场）计算边缘法线，实现：
     - **菲涅尔边缘高光与微弱 RGB 色散描边**（随滑动/展开进度或触控点动态流动）；
     - **卡片内部元素的光学透镜边缘扭曲**（`RenderEffect.createRuntimeShaderEffect`）；
     - **自适应明暗对比度保护**（结合壁纸/背景亮度动态调整玻璃 tint 与文字前景色，防止亮色背景下看不清）。
3. **Layer 3 — 进阶真跨窗口边缘折射（Phase 3 可选实验）**：
   - 评估在 `frameworks/native` RenderEngine 的 `BlurRegion` 合成阶段追加轻量级圆角边缘折射 Pass，使系统合成器直接对背后真实 App 画面产生边缘透镜弯曲效果，并对比功耗与帧时间后再决定是否默认开启。

---

## 4. 分阶段迭代计划

### Phase 1 — MVP 闭环：灵动岛核心 + 液态玻璃胶囊（首发迭代）
- [x] 建立 `SystemUI` 独立模块骨架（`rothkoisland` + `rothkoglass` 公共 AGSL Shader 工具）及最小挂载点（仅 `ReferenceSystemUIModule.java` 单行模块引入 + `OngoingActivityChipsRefiner` 多重绑定）。
- [x] 完成 `DisplayCutout` 居中挖孔对齐、手势防误触（`TOUCHABLE_INSETS_REGION` 精确裁剪 + 外部点击自动收起）、横屏/全屏/AOD/下拉遮罩自动隐藏。
- [x] 接入首批 5 类事件源：**媒体播放**、**120W/旁路充电联动**、**蓝牙/LE Audio 连接**、**通话/录屏/投屏/计时器与 Promoted Live Updates 原生芯片收编**，以及**轻量通知预览**。
- [x] 为灵动岛折叠/展开态套用第一版 **Liquid Glass AGSL 材质**（`SpringSpec` 弹性形变 + SDF 菲涅尔色散高光边框 + 边缘透镜折射 `RenderEffect` + SurfaceFlinger `BackgroundBlurDrawable` 实时背景模糊）。
- [x] 提供无桌面图标的设置注入模块 `RothkoVisuals`（「设置 → 显示 → 外观」总开关、分事件源开关与三级液态玻璃风格，支持即时无缝回退原生）。
- [x] **编译与真机验收**：已完成 `m -j8 pixelos` 全量编验（`PixelOS_rothko-17.0-20261203-1150.zip`，零 `framework-res` ID 偏移、`git am --3way` 14/14 零冲突）并上机验证：SELinux `Enforcing` 零新增 denial（`RothkoVisuals` / `platform_app` / `hal_batteryantiaging_default` 均无 AVC）、居中挖孔精准对齐（`1220px` 屏 `centerX=610`）、静止态零后台空转（3s 仅 1 帧）、GPU P50=5ms/P90=11ms、零崩溃。

### Phase 2 — 系统级液态玻璃扩展 + RenderEngine 模糊优化
- [x] 将液态玻璃材质扩展至 **音量面板（`VolumeDialogRingerViewBinder` / `VolumeDialogSlidersViewBinder`）**、**下拉快捷设置（`Tile.kt` / `BrightnessSlider.kt` / `MediaViewHolder.kt`）** 与 **通知卡片（`NotificationBackgroundView.java`）**（通过 `RothkoVisuals` 支持关闭 / 轻量磨砂 / 液态玻璃三级实时调节）。
- [x] 优化 PixelOS 17 `frameworks/native/libs/renderengine/skia/filters/KawaseBlurDualFilterV2`（Opaque RGBA_8888 中间格式 + 全覆写 Pass 前 `canvas->discard()` 消除 TBDR GMEM Unresolve + Ganesh 3 帧 VSync 表面池 `kPoolCapacity = 3` 与 `unique()` 淘汰守卫）；已完成编验与上机运行验证（零 RenderEngine/Blur 报错）。
- [x] 顺手带入 `hal_batteryantiaging_default.te` 权限清理（`r_dir_file(hal_batteryantiaging_default, sysfs_power_supply)`）。

### Phase 3 — 细节打磨与高阶探索
- [ ] 锁屏底部 NowBar 与 AOD 协同展示（低频刷新防烧屏）。
- [ ] 灵动岛应用通知白名单/屏蔽管理、交互触觉反馈（Haptics）与弹簧参数精调。
- [ ] 实验评估 RenderEngine 合成器层**真跨窗口边缘折射 Pass** 的视觉收益与 GPU 负载。
