# Mind Zero（MIND≒0）中文汉化补丁

针对 Steam 版《MIND≒0》（AppID 322630，PC 移植自 PSV）制作的中文汉化工程。
本机工作副本当前已安装进游戏目录，可用一条命令还原为日文原版。

> **从 GitHub 克隆本仓库开始**
> 本仓库只含工具、译文与文档，**不含游戏原始文件、已构建的补丁二进制、原版备份或字库调试图**
> （见 `.gitignore`）。要生成可用补丁：
> 1. 把仓库放到游戏根目录下，目录名必须是 `MindZero_CN`
>    （`tools/mz.py` 按自身位置的上两级定位游戏目录）；
> 2. Steam → 游戏属性 → 语言设为 **`日本語`**，并确认游戏文件是**未汉化的原版**；
> 3. `python MindZero_CN/tools/mz.py build` 生成 `patch/`（`backup/` 缺失时直接以游戏目录原版字节为基底）；
> 4. `python MindZero_CN/tools/mz.py install` 安装，会自动把原版备份到 `backup/`。
>
> `text/extracted.json` 已随仓库提供，**无需重跑 `extract`**；只有游戏文件版本与本项目不同时，
> 才需要 `restore` → `extract` → `build` → `install` 重新提取。
> 依赖：Python 3.10+ 与 Pillow；缩放器另需 `windows-capture`、`numpy`、`psutil`。

**不想自行构建？** 直接下载
[Release v1.0.0](https://github.com/wknet1988/Mind-Zero-CHT-lang-pack/releases/tag/v1.0.0)：
`MindZero_CHT_full_v1.0.0.7z` 是「汉化补丁 + 2x 整数倍全屏缩放器 + 启动脚本」的覆盖即用完整包，
`MindZero_CHT_patch_v1.0.0.7z` 是纯汉化补丁。解压覆盖到 `MIND.exe` 所在目录即可，完整包里的
`MindZero_CN/` 需保留在游戏根目录下一级，详见第八节与包内 `README_INSTALL.txt`。

---

## 一、当前状态

| 项目 | 数值 |
|---|---|
| 提取文本条目 | 14,541 条（含 37 条说话者名牌） |
| 已翻译并写入 | **10,593 条** |
| 剧情台词 | 5,654 / 6,051 —— 剩余均为内部资源名，**玩家可见日文 0 条** |
| UI 文本 | 2,117 / 4,605 —— 剩余 44 条为 `パッシブ：…スキルName` 等占位键 |
| 系统消息 | 1,865 / 2,631 —— 剩余 17 条为单假名 / 动画名 |
| 委托 / 教程 / 术语 | 925 / 1,217 —— 剩余为 `flag.dat` 内部事件标志名 |
| 说话者名牌 | 32 / 37 —— 另 5 条（猫、店主等）本就同形，无需改动 |
| 覆盖文件 | **385 个**（368 个 `.zsb` + 11 个 `.l` + 4 个 `.dat` + 2 个 `.bin`） |
| 原版备份 | 385 个 |
| 构建告警 | **0 条**（无缺字、无超长、无编码失败、无控制码不一致） |
| 文件大小校验 | 385 / 385 与原文件完全一致 |

未翻译的条目全部是**不会显示给玩家的内部资源名**（`Human Name046`、`サブタイトル１７`、
`ヘルプテキスト３９`、`ドラゴンatc2`、`イベント戦闘フラグ`）以及字节序错位的
`畴潴楲污た㄰`（实为 `tutorial_0102` 一类资源标签），已逐条核对。

---

## 二、使用方式

```bash
# 进入工程目录
cd "H:/SteamLibrary/steamapps/common/Mind Zero"

# 还原为日文原版
<python> MindZero_CN/tools/mz.py restore

# 重新安装中文补丁
<python> MindZero_CN/tools/mz.py install

# 查看当前进度与字库状态
<python> MindZero_CN/tools/mz.py status
```

`<python>` 建议使用带 Pillow 的解释器：`C:/Users/wknet/.workbuddy/binaries/python/envs/default/Scripts/python.exe`

> **语言前提（重要）**：本补丁改的是**日文语言包**。游戏必须以「日本語」运行才会读到这些文件。
> Steam → 游戏右键 → 属性 → 语言 → `日本語`。
> 当前 `steamapps/appmanifest_322630.acf` 已是 `"language" "japanese"`，无需改动。
> 若切到 English，游戏会改读 `CDImage/data/*.dat`（英文）与 `jp/` 之外的资源，补丁不生效。

**备份位置**：`MindZero_CN/backup/`（385 个原始文件，路径与游戏内一致）。
`restore` 会把备份逐个拷回，等价于卸载补丁。

日文/英文两套资源是并列的：`CDImage/data/jp/board.dat`（日，已汉化）与
`CDImage/data/board.dat`（英，未改）内容结构一致；`CDImage/text/TextDataJP.bin` 同理。

---

## 三、技术要点（逆向结果）

1. **剧情脚本 `.zsb`**
   `ZSB\0` 头 + u32 文本段长度，文本段为 UTF-16 码位**按位取反**（`0xCF77 ^ 0xFFFF = U+3088`「よ」）。
   每条台词以 `0xFFFF` 分隔，补丁按字节原位等长替换，文件大小不变。
   提取时**只写日文脚本槽位**：英文与日文 `.zsb` 共用同一 ID，若同时写入会因两侧槽位
   长度不同取小值而误截断。

2. **UI 文本 `jp/gametext/GameText*.l`**
   `u16 条目数 + u32 数据基址 + u32 偏移表`，字符串为 UTF-16LE，按槽位长度补空格。

3. **系统消息 `CDImage/text/TextDataJP.bin`**
   定长记录表（16 字节/条：偏移 + 长度 + 元数据），字符串为 **CP932**，
   `cap` 以**字节**计（全角字 2 字节）。

4. **剧本 / 委托数据**
   `CDImage/data/jp/*.dat`、`event/flag.dat`、`tutorial.dat`、`termItem.dat` 均为 CP932 明文表。

5. **说话者名牌 `CDImage/data/event/zero_script/char_def.dat`**
   8 字节头（u32 记录数 37 + u32 版本 1）+ 37 条 **64 字节定长记录**，
   字段为 CP932、null 结尾、零填充。这是对话框名牌的显示源；脚本 `.zsb` 只按索引
   引用角色（脚本内没有任何 CP932 角色名字符串），所以替换名字不会破坏引用。
   写入必须用 `cp932z`（null 结尾 + 零填充），若沿用普通 `cp932` 的空格填充，
   名牌后面会拖一串空格。

   > `event/jp/zero_script.enc` 内另有一份角色名，但那是**差分压缩流**
   > （名字被截断成 `ｼ園寺 燈月T` 形式），不能做文本替换。游戏剧情读取的是独立的
   > `scenario/jp/*.zsb`，因此运行时同样读独立的 `char_def.dat`，`.enc` 为冗余打包副本。
   > `texture/UI/jp/*_name_pack.enc` 是压缩贴图包，无可读文本，未做图片内文字汉化。

6. **字库 `jp/font/jp/FontData.l` + `FontTexture.l`**
   `FontData.l` = 8 字节头（u16 记录数 6,974）+ 每条 8 字节 `(码位, x, y, w)`，
   **记录按码位升序排列**（游戏按码位做二分/索引查找）。
   第 4 个 u16 实为 `w = (页号 << 8) | 字宽`，并非单纯字宽。
   `FontTexture.l` = 80 字节全局头（首 u32 为页数 7）+ 7 × (32 字节页头 + 524,288 字节
   4bpp 图集，1024×1024)，调色板为 16 级灰度。
   该图集的像素寻址方式与 PSV 移植版相关，按坐标裁出的字形与纹理内容不对应
   （已排除线性、8×8 / 16×8 块重排、转置、高低 nibble 互换等假设），
   **因此本补丁不修改字库**。

---

## 四、字形策略（为什么是繁体字形）

日文字库只有 6,974 个字形，译文用字中**约 792 字不在字库内**（`这` `说` `时` `们` `你` `吗` `啊` …）。
由于不改字库，构建时会逐字替换，共发生 **34,984 处**替代：

1. 字库里有 → 原样保留；
2. 没有，但有对应繁体/日本新字体 → 优先转繁体，统一字形风格
   （`说 → 説`、`这 → 這`、`时 → 時`、`黑 → 黒`）；
3. 繁体也没有 → 用语义相近的可用字，并做了**等长替换**以免超出 cap
   （`啊 → 呀`、`嗯 → 唔`、`呢 → 呀`、`啦 → 了`、`哼 → 唔`、`咦 → 欸`、`玫 → 美`、`她 → 伊`）；
4. 词组级近义替换（同样等长）：`厉害 → 高明`、`咖啡 → 珈琲`、`帮人 → 衆人`、
   `哪儿/哪里 → 何處`、`家伙 → 小子`、`犰狳 → 鎧獣`；
5. 少数语气词受字库限制只能用文言写法（`你 → 汝`、`吧 → 罷`、`吗 → 麼`）。
6. `斗` / `里` 在繁体中同形，映射表将其保留，避免把人名「九條雪斗」误作「九條雪鬥」、
   地名「日暮里」误作「日暮裏」；常用词另用词组兜底保证正字
   （`战斗 → 戰鬥`、`这里 → 這裡`、`那里 → 那裡`）。

结果：**全文统一为繁体/日本新字体，0 缺字，绝不会出现方块或空白**。
替换表保存在 `zh/font_fallback.json`（字库用）与 `zh/cp932_fallback.json`（CP932 编码通道用）。

> 若后续确认字库图集的真实寻址方式，`tools/mz.py` 的 `build_font()` 已实现
> 「新增字形页 + 追加记录」，但启用前必须修正两点：
> ① 新记录要**按码位插入到有序位置**，不能追加到末尾；
> ② 写入 `w` 时必须打包 `(页号 << 8) | 字宽`。
> 这两点正是早期注入试验出现「字形全部错乱」的主要原因。

---

## 五、工程结构

```
MindZero_CN/
├── tools/mz.py            提取 / 构建 / 校验 / 安装 / 还原（单文件工具）
├── tools/mzscale.py       自动整数倍缩放器（见第八节）
├── tools/mzscale.json     缩放配置
├── run_scale.bat          双击运行：监听游戏并自动缩放
├── launch_and_scale.bat   双击运行：先启动游戏再缩放
├── run_scale_hidden.vbs   无控制台后台常驻
├── stop_scale.bat         停止后台缩放器
├── text/
│   ├── extracted.json     全量文本 + 双语对照 + 槽位信息
│   └── check.json         覆盖率、缺字、超长报告
├── zh/
│   ├── dictionary.json    术语词典（精确匹配，自动复用）
│   ├── overrides.json     逐条人工译文（优先级最高，253 条）
│   ├── out/*.json         分批翻译产物（按条目 ID，含 3 批剧情补译 + 4 批收尾补译 + namedef.json）
│   ├── batches/rem/       未译批次源文件
│   ├── s2t.json           简→繁映射（仅含 CP932/字库可用的目标字）
│   ├── font_fallback.json 字库缺字替换表（156 项）
│   ├── cp932_fallback.json CP932 编码兜底表（73 项）
│   └── style.txt          翻译规范与术语表
├── patch/manifest.json    补丁清单（385 个补丁二进制不入库，本地 build 生成）
├── backup/                原版备份（install 时自动生成，不入库）
├── ref/README.md          参考项目来源说明（第三方源码不随仓库分发）
└── mzscale.log            缩放器运行日志（不入库）
```

## 六、修改译文后如何生效

```bash
python MindZero_CN/tools/mz.py build      # 生成 patch/
python MindZero_CN/tools/mz.py install    # 覆盖到游戏目录
```

`build` 一律以 `backup/` 中的**原版字节**为基底（缺失时回退到游戏目录），因此反复
build / install 不会在已汉化的字节上二次替换。

> **不要直接重跑 `extract`**：当前游戏目录已装好中文补丁，重跑会把中文当成日文原文
> （`char_def.dat` 例外，它会从备份读取）。如确需重新提取，先执行 `restore` 还原原版，
> 再 `extract`，最后 `build` + `install`。

译文优先级：`overrides.json`（按条目 ID） > `zh/out/*.json`（按条目 ID） >
`dictionary.json`（按原文精确匹配） > 记忆复用。

## 七、已知限制

- 字形为繁体/日本新字体，非简体（原因见第四节）。
- 少量语气词为文言写法（`汝` `罷` `麼`），对话略显古雅。
- 角色名 `メイ` 因字库缺 `玫`，显示为 `美`。
- 说话者名牌已从 `char_def.dat` 汉化（`アンダーテイカー → 送葬者`、`リィナ → 莉娜` 等）；
  但 `texture/UI/jp/{normal,small,large}_name_pack.enc` 是压缩贴图包，若某处名牌是
  **图片**而非文本渲染，则仍为日文原图，需要单独解包重绘。
- 未做其它图片内文字（UI 贴图）汉化。
- 语音仍为日文原音。

---

## 八、整数倍分辨率与全屏显示

### 问题

游戏内部渲染**固定为 PSV 的 960×544**，没有任何分辨率选项。启动时创建一个
`__CWindow__` / `MIND0` 无边框窗口，尺寸直接等于屏幕（本机 1920×1080），
由 OpenGL 把 960×544 的画面**线性拉伸**进去 —— 水平 2.000×、垂直 1.985×，
既不是整数倍又带插值，所以全屏时模糊、边缘发虚。

### 参考项目与本机差异

参考的是 [Wurielle/auto-lossless-scaling](https://github.com/Wurielle/auto-lossless-scaling)
（`dev` 分支，TypeScript / Electron）。它的技术要点是：

| auto-lossless-scaling | 本工程 `mzscale.py` |
|---|---|
| WQL 进程监控（`process-watcher`） | `psutil` 轮询 `MIND.exe` 创建/退出 |
| `waitForProcessWindowCreation` 等窗口 | 按 PID + 窗口类 `__CWindow__` 找 `MIND0` |
| `store.ts` 按进程存 profile、延迟触发 | `mzscale.json` 配置 + `scale_delay_ms` |
| 改写 Lossless Scaling 的 `Settings.xml`、重启 LS | 不需要外部软件 |
| 模拟 `Ctrl+Alt+S` 触发缩放 | 直接建立本地缩放管线 |
| 退出时移除 profile、重启 LS | 退出时销毁输出窗口、还原游戏窗口 |

**本机未安装 Lossless Scaling**（Steam 付费软件），因此没有直接复刻"改配置 +
发快捷键"这一步，而是把它依赖的缩放能力在本地实现了，其余自动化骨架保持一致。

### 实测结论

1. `SetWindowPos` 可以把游戏窗口稳定改成 **960×544 且不会被游戏改回**
   （连续观察 6 秒、以及改成 1280×720 均成立）。此时游戏以原生 1:1 渲染，最清晰。
2. Windows Graphics Capture 按 HWND 能抓到这个 **OpenGL 窗口**，输出
   `960×544 BGRA`，即使它被全屏输出窗口完全遮挡也持续有帧（9 秒 262 帧）。
3. 把窗口拉到 1920×1088 时，画面锐度 **0.242**，反而低于对 960×544 做最近邻
   2× 的 **0.291** —— 证实游戏确实是「固定 960×544 + 线性放大」，
   靠放大窗口无法得到清晰画面，必须外部做最近邻缩放。

### 方案

```
MIND.exe 窗口锁定 960×544（原生渲染，1:1 无拉伸）
   ↓ Windows Graphics Capture（按 HWND，不受遮挡影响）
960×544 BGRA 帧
   ↓ 裁掉源画面上下各 2 行 → 960×540
   ↓ GDI StretchBlt + COLORONCOLOR（最近邻，严格 2×2 像素复制）
1920×1080 全屏无边框输出窗口（topmost / noactivate）
```

完整放大是 `960×544 × 2 = 1920×1088`，比 1080p 高 8 px；
换算到源画面只需裁掉 4 行（上下各 2），就能**恰好铺满 1920×1080**，
无黑边、无变形、无插值。整数倍由屏幕尺寸自动推导，换显示器会重新计算。

### 其它分辨率（2K / 4K / 带鱼屏）

有效 16:9 画面是 `960×540`。只有屏幕恰好是它的整数倍时才能既铺满、又不丢画面：
**1080p = 2×、4K = 4×、8K = 8×** —— 这三种与 1080p 一样只裁上下各 2 行，
无需任何改动。4K 每帧要绘制 3840×2160（约 1080p 的 4 倍像素量），若掉帧可把
`minimum_update_interval_ms` 调到 25~33。

**2560×1440（2K）没有整数倍解**（1440p 是 1080p 的 4/3 倍），只能二选一，
由 `fit_mode` 决定：

| 屏幕 | `fit`（默认，保画面） | `fill`（铺满优先） |
|---|---|---|
| 1920×1080 | 2× → 1920×1080，裁 4 行 | 同左 |
| **3840×2160** | **4× → 3840×2160，裁 4 行** | 同左 |
| 2560×1440 | 2× → 1920×1088 居中，左右各 320 px / 上下各 176 px 黑边，**零裁切** | 3× → 2559×1440 铺满，但裁掉约 11.8% 源画面 |
| 1280×720 | 1× → 960×544 居中，四周黑边 | 2× → 铺满但裁掉 33.8% |
| 3440×1440 | 2× → 1920×1088 居中，左右各 760 px 黑边 | 4× → 铺满但裁掉 33.8% |
| 7680×4320 | 8× → 7680×4320，裁 4 行 | 同左 |

`fit` 的做法：先取能覆盖屏幕的最小整数倍，若该倍率需裁掉的源像素超过
`max_crop_ratio`（默认 2%；1080p/4K 的 4 行约 0.74%，在范围内）就逐级降倍率，
直到不裁或裁得足够少，再把完整画面居中、四周填黑。这样 2K 上不会切掉 HUD 与
字幕边缘。想强制铺满就设 `"fit_mode": "fill"`；想锁定倍率就设 `scale`
（例如 2K 上 `"scale": 2`），此时 `fit_mode` 不生效。

> 非整数倍（2K 的 2.667×）会破坏像素网格、重新引入插值模糊，与本项目目标冲突，
> 因此不提供。`mode: "window2x"` 仍由游戏自身线性放大，不受 `fit_mode` 影响。

### 使用

```bash
# 方式一：双击 MindZero_CN/launch_and_scale.bat（启动游戏 + 自动缩放）
# 方式二：双击 MindZero_CN/run_scale.bat（工具常驻，之后照常用 Steam 启动游戏）
# 方式三：无控制台后台运行
wscript MindZero_CN/run_scale_hidden.vbs
# 停止后台实例：MindZero_CN/stop_scale.bat

# 查看当前缩放方案
python MindZero_CN/tools/mzscale.py config
# 自检：启动游戏 → 缩放 → 15 秒后自动退出
python MindZero_CN/tools/mzscale.py test
```

工具会常驻并监听，游戏每次启动/退出都会自动应用与卸载，日志在
`MindZero_CN/mzscale.log`。**游戏失焦约 1 秒后输出窗口自动隐藏**，
Alt+Tab 切出去不会挡住桌面；重新聚焦自动恢复。

### 配置项 `tools/mzscale.json`

| 键 | 默认 | 说明 |
|---|---|---|
| `source_width/height` | 960 / 544 | 游戏原生渲染尺寸 |
| `scale` | `0`（自动） | 自动推导整数倍；手工填数字则锁定该倍率，`fit_mode` 不再生效 |
| `fit_mode` | `fit` | `fit` = 保画面优先（宁可留黑边）；`fill` = 铺满优先（允许裁切源画面） |
| `max_crop_ratio` | `0.02` | `fit` 允许的源画面裁切比例上限；1080p/4K 的 4 行约 0.74% |
| `monitor` | `0` | 输出显示器索引 |
| `mode` | `integer` | `integer` = 最近邻管线；`window2x` = 只把游戏窗口设成 1920×1088（轻量但会糊） |
| `scale_delay_ms` | 1800 | 检测到窗口后等待渲染稳定再开始 |
| `minimum_update_interval_ms` | 16 | 捕获帧间隔下限 |
| `forward_mouse` | true | 把输出窗口的鼠标坐标 ÷2 转发给游戏窗口 |
| `mouse_forward_mode` | `postmessage` | 改为 `sendinput` 可兼容用 RawInput / DirectInput 读鼠标的情况 |
| `hide_when_unfocused` | true | 失焦自动隐藏输出窗口 |
| `auto_launch` | false | `run` 模式是否自动启动 `MIND.exe` |

键盘不需要转发：`WS_EX_NOACTIVATE` 让输出窗口永不抢焦点，键盘始终直达游戏。

### 依赖

`windows-capture`、`psutil`、`pywin32`、`numpy`（已装进
`C:/Users/wknet/.workbuddy/binaries/python/envs/default`）；`mzscale.py` 本身只用
标准库 + ctypes 调用 Win32/GDI。`window2x` 模式零额外依赖。

### 限制

- 整数倍缩放是**像素完美但保留锯齿**，不会凭空增加细节；要真正提高 3D 渲染分辨率
  需要改游戏内部的 render target（目前确认它是硬编码 960×544）。
- 2K / 720p / 带鱼屏不是 1080p 的整数倍，**无法既铺满又零裁切**；默认 `fit` 留黑边，
  `fill` 会裁掉部分画面（见上表）。屏幕小于 960×544 时 1× 也无法避免裁切。
- `integer` 模式下鼠标靠消息转发，绝大多数 Win32 游戏可用；若个别界面点击位置
  不准，把 `mouse_forward_mode` 改成 `sendinput`，或改用 `window2x` 模式。
- 输出窗口为 topmost，会盖住部分叠加层（Steam / NVIDIA Overlay）；
  失焦时自动隐藏可缓解。
- 多显示器：`monitor` 非 0 时目前用虚拟桌面偏移估算位置，若要精确定位可在
  `display_size()` 中改用 `EnumDisplayMonitors`。

