# DLSS 5 / dlss5-anywhere 在 MIND≒0 工程上的可行性评估

评估日期：2026-11-08
评估对象：<https://github.com/Won-Cafe/dlss5-anywhere>（v0.0.7，最后测试 2026-09-24）
评估基线：本工程现有汉化补丁 + `tools/mzscale.py` 整数倍缩放器
参考源码：已归档到 `ref/dlss5-anywhere/README.md`、`ref/dlss5-anywhere/scripts/nr-config.ps1`

> 本次为**只读研究 + 文档归档**，未修改游戏文件、汉化补丁或 `mzscale.py` 运行逻辑。

---

## 0. 结论先行

**不建议应用，且无法"在此基础上"直接叠加。** 四个独立阻断点中任意一条都足以让原方案失效：

1. 该项目的神经渲染（NR）必须挂在 **Lossless Scaling 的 D3D Present** 上，而 `mzscale.py` 的输出是 **GDI DIBSection + StretchBlt**，没有 D3D/OpenGL/Vulkan swapchain，也就没有可挂钩的 Present。
2. 本机显卡为 **RTX 4060 Ti（RTX 40）**，NVIDIA 官方 DLSS 5 仅支持 **RTX 50 系列**；RTX 20–40 只能靠社区补丁版 `nvngx_dlssnr.dll`，项目明确警告"新驱动可能破坏它"。本机驱动 32.0.16.2101（约 621.01，2026-10-19）**新于**项目最后验证的 616.92，兼容性未知。
3. `MIND.exe` 经 PE 头核验为 **32 位 x86 + OpenGL**（导入 `opengl32.dll`，附带 `cg.dll`/`cgGL.dll`，无 d3d9/10/11、dxgi、nvngx），而 ReShade 的 NR add-on 是 **64 位、要求 D3D 10/11/12**，因此**不能注入游戏进程本身**，只能注入外部呈现进程。
4. 更根本的：**DLSS 5 NR 不是超分辨率**。项目的推荐配置是 `Scaling Type = Off`、`Frame Generation = Off`，LS 只负责捕获并用自己的 swapchain 呈现；NR 在**输出分辨率**上对这一帧做神经重绘。它不提供任何整数倍放大，作用在已经线性拉伸过的 1920×1080 糊图上，与本工程"像素完美 2×"的目标正交甚至相冲突。

即便投入改造，MIND≒0 是 2D 立绘 + 像素字形 + 大量 UI 文字的游戏，NR 的训练目标却是写实 3D 的光照/材质/皮肤，且项目自述"NR 处理整个画面，包括 HUD 与字幕"。对刚修好的中文对话框与名牌，**画质与可读性大概率是净负收益**。

---

## 1. 该项目实际做了什么

| 层 | 内容 |
|---|---|
| 仓库本体 | 只有 README 与一个 PowerShell 脚本 `nr-config.ps1`；**不包含任何 DLL、模型或推理代码**（MIT） |
| 脚本职责 | 找到 LS 目录、读写 `ReShade.ini` 的 `DirectNeuralRendering*` 键值、开关 add-on、设置 `HKCU\...\Avalon.Graphics\DisableHWAcceleration`、启动 LS |
| 真正干活的是 | Lossless Scaling（付费）+ RHI 安装的 ReShade、`renodx-dlss.addon64`、`nvngx_dlssnr.dll`（社区渠道分发） |
| 注入点 | `DirectNeuralRenderingHookStage=3`（在 **Present** 阶段执行），`ReuseDlssUpscalingResources=0`、`RequireDlss=0` —— 因为 LS 没有 DLSS 的运动矢量和深度，模型以 **dummy 输入**逐帧跑 |
| 数据链路 | 任意窗口 → LS 用 WGC 捕获 → LS 自己的 D3D swapchain → add-on 钩住 Present → NR 重绘 → 显示器 |

NVIDIA 官方侧（新闻稿与 616.64 WHQL 说明）：DLSS 5 是**按游戏集成**的可选最终渲染阶段，输入是 color + motion vectors，依赖引擎的几何/材质/光照/语义缓冲，通过 Streamline 或 UE5 插件接入，**没有面向任意应用的官方通用接口**。所谓 "anywhere" 完全是社区 add-on 强行在无 3D 信息的宿主上以假输入跑模型。

---

## 2. 本机与游戏实测事实

| 项目 | 实测值 | 影响 |
|---|---|---|
| GPU | NVIDIA GeForce RTX 4060 Ti | 非 RTX 50 → 官方不支持 NR，只能社区补丁运行时 |
| 驱动 | WDDM `32.0.16.2101`，日期 2026-10-19（约对应 GeForce 621.01） | 高于最低要求 616.64，也高于项目验证的 616.92；补丁 DLL 是否仍可用未知 |
| Lossless Scaling | 未安装（多个 Steam 库目录均无） | 原流程的宿主不存在 |
| ReShade / RHI / `*.addon64` / `nvngx_dlssnr.dll` | 均未发现 | 需额外安装且来自 Discord 等社区渠道 |
| `MIND.exe` | PE machine `0x14c` = **x86 32 位**；导入 `opengl32.dll` + cgGL；无 D3D/DXGI | 不能作为 64 位 ReShade add-on 的宿主 |
| 游戏渲染 | 内部固定 960×544 backbuffer，OpenGL 线性拉伸到窗口 | 源素材本身已是低分辨率 2D |
| `mzscale.py` 呈现 | `CreateDIBSection` + `CreateCompatibleDC` + `StretchBlt(COLORONCOLOR)`，Win32 消息泵 | 纯 GDI，无 swapchain、无 Present |
| 汉化字形 | 4bpp 字库图集 + CP932 编码 / 字形替代，笔画细 | 对任何全画面重绘都很敏感 |

---

## 3. 阻断分析

**A. 宿主不匹配（架构级）**
ReShade / add-on 靠 `dxgi.dll` 等代理 DLL 跟随进程的 D3D Present 工作。`mzscale.py` 的 `OutputWindow.blit()` 直接 `GetDC` + `StretchBlt` 到窗口 DC，整条链路没有 D3D 设备。把 `nr-config.ps1` 的参数照抄过来，写出的 `ReShade.ini` 没有任何进程会读。

**B. 硬件与驱动（生态级）**
项目说明：RTX 50 为 NVIDIA 原生支持；RTX 20–40 用社区补丁运行时，"a new driver can break"。本项目还要求特定 DLL 版本组合（LS 3.2.2 / RHI 2.7.5 / ReShade 6.8.0 / add-on v0.2026.922.310 / NR DLL 310.8.2），任一更新都会改键名（v0.0.7 就是为了修 add-on 改键导致 NR 不启动）。这是持续维护负担，不是一次性配置。

**C. 呈现端互斥（运行级）**
`mzscale.py` 的输出窗口是 `WS_EX_TOPMOST | WS_EX_NOACTIVATE` 的全屏窗口；LS 也有自己的全屏呈现窗口。两者不能同时占屏。若让 LS 去捕获 `mzscale` 的输出窗口：一是需要非官方的 LosslessProxy + LSP-Windowed（项目注明可能违反 LS 服务条款），二是链路变成 WGC→GDI→WGC→D3D→NR 的双重捕获与多次拷贝，延迟叠加。

**D. 失焦行为冲突（稳定性级）**
项目已知问题：LS 在游戏失焦时会停止缩放并销毁 swapchain，而 add-on 仍在使用它，**可能冻结整屏甚至需要硬重启**；规避方式是"一次会话只 scale 一次、保持游戏在前台、先退游戏再关 LS"。`mzscale.py` 的 `hide_when_unfocused=true` 恰恰以失焦为触发条件，两者叠加会频繁踩这个 bug。

---

## 4. 三条落地路径评级

| 路径 | 做法 | 改动量 | 依赖 | 画质收益 | 结论 |
|---|---|---|---|---|---|
| **A 照搬原流程** | 购买并安装 LS + RHI + 全套社区 DLL；停用 `mzscale` 的呈现端，让 LS 捕获游戏（或经代理捕获输出窗口） | 低（配置） | 付费软件 + 4 个社区组件 | NR 作用在已线性拉伸的糊图上；且失去像素完美 2× | ❌ 不推荐，目标倒退 |
| **B 改造 mzscale 宿主** | 把 `OutputWindow` 重写为 D3D11 交换链：WGC 帧上传纹理 → 全屏 quad → `Present`；再把 ReShade + add-on + NR DLL 注入 Python 进程 | 高（重写呈现层 + 帧上传、同步、注入与生命周期管理） | 同样 4 个社区组件 | 理论可跑通，但仍受 B/C/D 三项风险约束 | ⚠️ 技术上勉强可行，性价比极低 |
| **C 借鉴思路、不采用 NR** | 保留最近邻 2×，把其"外部呈现端做后处理"的架构用于更适合 2D 的轻量增强（如可选的 xBR / Anime4K 类处理，且对文字区域加遮罩），或直接攻内部 render target | 中/可选 | 无外部依赖 | 对 2D 立绘与细笔画更可控 | ✅ 推荐方向 |

`mzscale.py` 已有 `before_scale / on_scale / after_scale` 钩子链，路径 C 若要做实验，可在 `on_scale` 之后插入一个可选后处理层，不必碰游戏文件，也不影响现有汉化补丁。

---

## 5. 画质与汉化风险

- **无运动矢量 / 深度**：项目自述"fast motion flickers and shimmers"。本作对话框文字淡入、立绘切换、菜单滑动都属于这类高频变化画面。
- **NR 处理 HUD 与字幕**（项目 Limitations 原文）：中文字形来自 4bpp 字库贴图、笔画细，神经重绘容易造成笔画粘连、边缘抖动或"塑料感"；名牌贴图 `*_name_pack.enc` 尚未重绘，NR 会让排查更困难。
- **训练域不匹配**：DLSS 5 为写实 3D 的次表面散射、毛发光照、接触阴影设计，对平涂赛璐璐立绘与位图字体无相应语义可增强。项目也坦承"对已经锐利的画面改善较小"。
- **性能与延迟**：官方原生集成即报 50–60% FPS 代价；LS 路径在 RTX 5070 Ti 上 4K 每 pass 约 20 ms，1080p 约 5 ms/pass，本机 4060 Ti + 社区运行时更慢。叠加 WGC 捕获 + GDI 放大已有的一帧延迟，输入手感会明显变差。
- **系统副作用**：首次 Scale 需联网向 NVIDIA 拉模型（可 `-Ota off`）；启动 LS 时会全局改写 `DisableHWAcceleration` 注册表项；极端情况需要硬重启恢复 GPU。

---

## 6. 若仍要试验：最小验证清单

以下均为可回退步骤，**不会改动游戏文件或汉化补丁**：

1. 先确认社区 NR DLL 对驱动 621.01 + RTX 4060 Ti 是否仍有可用构建；若无，直接停在此步（或准备可回退的驱动降级到 616.92 附近）。
2. 安装 Lossless Scaling，用 RHI 装 ReShade（API 选 D3D 10/11/12）与 `DLSS Tool (ShortFuse)`，按 README 关掉 *Auto-configure ReShade for FrameGen* 与 *NR Cost Scaler*。
3. 以 `-Show` 检查配置，再用 `-Off -Launch` 与 `-On -Launch` 做 A/B；参数从 `-Model Cinematic -PassCount 1 -Scale 50 -Intensity 0.3` 起步，把开销压到最低。
4. **停用 `mzscale` 的呈现端**（或新增一个只捕获不呈现的 headless 开关），避免两个全屏窗口与失焦逻辑互相触发；实验中不要用 `hide_when_unfocused`。
5. 重点检查：对话框中文、名牌（"送葬者"）、菜单细字在静止与切换瞬间是否出现笔画抖动或糊化。
6. 按项目说明的退出顺序操作：先退游戏，再停 LS；出现冻结按已知问题处理。
7. 全程保留 `patch/` 与 `backup/`，随时可用 `mz.py restore` 回到已验证状态。

---

## 7. 建议

维持现有方案：**960×544 原生窗口 → WGC → 裁 4 行 → 最近邻 2× → 1920×1080**，这是当前对汉化文本最安全、延迟最低、锐度最高（实测 0.291 > 线性拉伸 0.242）的组合。若后续想进一步提升观感，优先级应是：

1. 修对话框名牌贴图 `data/texture/UI/jp/*_name_pack.enc`（自定义压缩包，尚未重绘）；
2. 探索游戏内部 render target 硬编码 960×544 的可改性（README 第八节已列为限制）；
3. 可选的 2D 专用轻量后处理（路径 C），且必须对文字区域做遮罩；
4. DLSS 5 NR 排最后，仅在换用 RTX 50 且社区运行时稳定后重新评估。

---

## 附：资料来源

- 项目 README 与脚本：`ref/dlss5-anywhere/`（main 分支，v0.0.7）
- NVIDIA 官方新闻稿 *DLSS 5 Debuts In NBA 2K27*（616.64 WHQL、RTX 50、Streamline/UE5 集成、color + motion vectors 输入）
- 本机只读检测：Win32_VideoController、PE 头与导入表、Steam 库目录、`mzscale.py` 呈现路径
