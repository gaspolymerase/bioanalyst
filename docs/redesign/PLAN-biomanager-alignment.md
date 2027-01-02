# BioAnalyst 优化计划：对齐 BioManager 的结构与界面，AI 悬浮窗，拖放、NAS、计算服务器与文件整理（2026-12-31）

依据：
- BioManager `98da2aa`（3.7.0：Mac 式设置、用撤销代替确认、能记住过往实验的 AI）。
- BioAnalyst `e966ece`（0.2.2）。
- 在本机用 `desktop/dev/demo_server.py` 跑起 BioAnalyst，逐页截图看过：运行页、新建分析、项目、实验室聊天、BioManager、设置。

本文件是计划，不改代码。每一项都写了"改哪里"和"做到什么算完成"。

---

## 进度（2027-01-01，分支 `claude/busy-feynman-t3pwd6`）

| 项 | 状态 | 提交 |
|---|---|---|
| P0 清理（死代码、`lib/dom.js`、#/new 直接打开 start sheet） | 完成 | `ce6abe5` |
| P2.1 主页、P2.2 侧栏分组、P3.3 `lib/dialog.js`、toast | 完成 | `ce6abe5` |
| 0 / 4.3 悬浮窗：拖动、改大小、吸附、专注模式、不遮内容、⌘J | 完成 | `ce6abe5` |
| F1 拖放（Tauri 原生拖放，真实路径）+ F4 整理（复制并校验哈希，可撤销） | 完成 | `90f9d83` |
| F2 NAS 挂载与重新挂载；F3a 模型服务器隧道；Rust 文件工具 `ba-native` | 完成 | `bea59e2`、`ce484b7` |
| F3b 远程后端：分析在实验室服务器上跑（SSH、Unix socket、路径对应、上传） | 完成 | `e64bba3` |
| F3c Slurm：重步骤作为集群作业（scRNA 处理、Cellpose、StarDist） | 完成；默认关闭，关闭时数值不变 | `6f85642` |
| P2.4 ⌘K 搜索（项目、分析、实验、样本、说明里的词） | 完成 | `da55fbf` |
| P3.4 撤销：删侧栏文件夹、移除资料库文件夹 | 完成（BioAnalyst 本来不删分析和版本） | `da55fbf` |
| P3.5 设置自动保存 | 完成（端点改了就存并检查；引擎路径改了就存，重启生效） | `da55fbf` |
| F2 云盘"仅在线"文件：分析前指出，不让它中途卡住 | 完成 | `da55fbf` |
| P4.5 用 OAuth 连接 BioManager（保留贴 token） | 完成 | `21f23d8` |
| P1 设计变量、合并样式表（34 个变 12 个）、`tests/test_design.py` | 完成 | `f82a8c9` |
| P2.6 拆分 `app.js`：2743 行拆成外壳 `app.js`（769 行）加 9 个模块（`runpage`、`runstages`、`runcomposer`、`runhistory`、`checkpoints`、`gates`、`inspector`、`projectpages`、`backend`），每个都在 400 行以下；行为不变（页面监听器按原来的顺序装上；37 个页面截图 34 个逐像素相同，其余 3 个只差电影缩略图的帧） | 完成 | `0ffb852` |
| P2.5 统一页面工具栏：`lib/toolbar.js` 的 `pageHead()`（标题 · 副标题 · 次要操作 · 最多一个主按钮），14 个列表和工具页都用它；运行页、实验页、工作流编辑器保留自己的工作区标题（里面没有主按钮）。`tests/test_design.py` 检查没有页面再自己写 `<h1>` 标题 | 完成 | `e2d0a13` |
| P3.2 调整统一进 bench：所有完成的分析进 bench，cluster board 是 bench 的第二视图（`/analysis/clusters`），删除 `showGateEditor`、`showAdjust`、独立 flow board 与 localStorage 开关 | 完成 | `1d61acf` |
| P1.4 `#/design`、P2.3 运行收进实验页 | 未做 | |
| P4.1 `biofamily-ai` 共用包：放在 BioManager 的 `packages/biofamily-ai/`，BioAnalyst 用 git submodule（`vendor/biomanager`）引用，不复制 | 完成 | BioManager `b084156`；这里 `c39f4c1` |
| P4.2 Claude Code / Codex 改走 MCP（BioAnalyst 起本地 MCP 服务，工具原生调用，不再用 JSON 信封） | 完成；真 `claude` CLI 冒烟测试通过；完整评测要在你的机器上重跑（`PROTOCOL.md` 已加修订说明） | `c39f4c1` |
| P4.4 悬浮窗装共用 ui 模块：复核节点是提案卡片（`ai-proposal.js`），agent 的回复按段落、列表、表格画（`ai-text.js`）；Lab chat 页并进首页的悬浮窗；设置页只设默认模型 | 完成 | BioManager `0d87e28`；这里 `53aae6a` |
| P4.6 agent 通过 BioManager 的 MCP 读记录 | 未做（可选） | |

---

## 0. AI 窗口：保留悬浮窗，把 BioManager 面板里好的部分搬进来

**已定（2026-12-31）：** BioAnalyst 保留**悬浮窗**，不改成 BioManager 那种右侧窄面板。原因是侧栏太窄，放分析内容不够。

BioManager 的面板不能原样拿来用，但它的内部可以复用，装进 BioAnalyst 的悬浮窗里：

| 层 | BioManager 里的文件 | 怎么用 |
|---|---|---|
| 消息内容 | `ai-blocks.js` 419 行：表格、记录、统计、清单、柱状图、板图、时间线 | **搬过来**，在悬浮窗里显示结果表、统计、板图 |
| 提案卡片 | `ai-panel.js` 里的 `proposalCard()`：批准 / 要求修改 / 丢弃 | **搬过来**，BioAnalyst 的复核节点（`/review`、`/revise`、`/answer`）用同一种卡片 |
| 附件 | 同一文件：`+` 按钮、拖到面板上、粘贴；照片先转成 JPEG，长边不超过 2000 px（这样 iPhone 的 HEIC 也能读）；单个文件 20 MB、最多 10 个；发送前在输入框里先预览 | **搬过来**，见第 5 节 F1 |
| 历史 | 过往对话列表：重新打开、保留、删除；不保留的 90 天后删除 | **搬过来**，代替现在的 History 按钮 |
| 页面描边 | `data-ref` 描边：`ai-reading` 表示 AI 正在读，`ai-will-change` 表示提案要改的地方 | **搬过来**，标出 agent 正在处理的步骤、样本或孔 |
| 记忆 | ADR 0016：只记住人确认过的内容 | BioAnalyst 已有 `keep.py`，规则相同，只需统一界面 |
| 模型提供方 | `ai_providers.py` 407 行、`ai_cli.py` 584 行（都只用标准库） | **共用**：CLI 通过 MCP 拿工具，比 BioAnalyst 现在的 JSON 信封好；还支持 Ollama、LM Studio、vLLM、SGLang |
| 外框 | 右侧推开页面的窄面板 | **不用**，保留悬浮窗 |
| Agent 与工具 | `ai_agent.py`、`assistant_tools.py`（管的是动物和记录） | **不用**，BioAnalyst 有自己的分析 agent 和引用检查 |
| 推送 | 每 400 ms 轮询一次 | **不用**，BioAnalyst 的 SSE 更好 |

### 悬浮窗要改的地方

截图里浮层盖住了门控表，这是现在最大的问题。要改的是浮层的行为，不是去掉浮层：

1. **能拖动、能改大小**，记住每个页面的位置和大小（存 localStorage）。窗口能吸附到四角，也能放大成接近全屏的"专注模式"，适合看长报告和大表。
2. **不遮内容**：
   - 窗口展开时，内容区下方自动留出同样高度的空白，滚到底也看得到最后一行；
   - 用户在内容区操作（拖门控线、改表格）时，窗口自动缩成一条胶囊，只显示状态和输入框，松手后再展开。
3. **同一条信息只说一次**："等你复核门控"只在中栏显示为卡片。悬浮窗里只放一行带链接的提示，不再重复整张卡片。
4. **一个 AI 窗口，没有第二个**：Lab chat 页并入悬浮窗，在实验室范围的页面上打开就是"问所有实验"；模型选择器也只留窗口里一个，设置页只放默认值。
5. 快捷键 ⌘J 打开或收起窗口，和 BioManager 一致。

### 代码怎么共享

- 不要复制粘贴。先和 BioManager 一起抽出一个共用包，暂名 `biofamily-ai`，内容：
  - `providers/`：`ai_providers.py` 和 `ai_cli.py`；
  - `ui/`：`ai-blocks.js`、提案卡片、附件选择器、历史列表、`ai-cell.js`，做成不依赖框架的模块，不含外框。
- 共用包不管外框：BioManager 把这些模块装进侧栏，BioAnalyst 装进悬浮窗。
- 需要注入的东西：`escape`、`t()`、`dialog`、图标路径、接口地址。
- BioAnalyst 的隐私规则通过钩子注入：本地模型模式下拒绝公网端点，不存 API key。
- 工作量粗估：抽包约 1 周，BioAnalyst 接入约 1–1.5 周。

## 1. 两边结构对照

| 方面 | BioManager 3.7.0 | BioAnalyst 0.2.2 | 差距 |
|---|---|---|---|
| 技术栈 | Flask + Jinja，各页面用 IIFE 脚本；Tailwind 由 Vite 编译 | FastAPI + 无构建的 ES modules；Tauri 外壳 | 栈不同，所以共享代码只能做成框架无关的模块 |
| 外壳 | 玻璃侧栏，分组为"工作区 / 数据库"，底部是设置和帮助。顶部一行：标签页、⌘K 万能搜索、通知、账户。下面是页面工具栏（标题加操作）。 | 侧栏：新建分析、搜索、项目树（平铺所有分析）。底部 6 个入口混在一起：BioManager、Workflows、Public data、Lab chat、Conflicts、Settings。 | 没有主页，没有 ⌘K，没有统一的页面工具栏，底部入口没有分组 |
| 首页 | Home：今日简报、"需要看一眼"、为你、数据库卡片 | 没有首页，直接打开最新一次运行 | 9 个分析在等人回答，却没有一个地方集中显示 |
| 路由 | 服务端路由，`tests/url_map.txt` 冻结了所有路径 | hash 路由，`app.js:132-181`，约 15 种视图 | 可以接受，但 `app.js` 承载太多 |
| 代码组织 | 每个区域一个 routes 模块，`docs/DEVELOPMENT.md` 有表列出哪个文件管哪页 | `app.js` 2825 行，同时装着资料库、项目、聊天、冲突、历史、旧设置、旧结果、门控编辑器、composer、模型菜单 | 需要拆分 |
| 组件 | `data-table`、`sheet-views`（检查器）、`selection-bar`、`record-dialog`、`BioDialog`、`controls`、`toast` 带撤销、统一空状态 | 弹层至少 5 种做法：原生 `<dialog>` 10 处、手写遮罩、`#adj-sheet`、把 `#run-review` 当编辑器用、popover。37 个文件各自定义 `esc`。 | 缺一套共享组件 |
| 设计变量 | Tailwind `@theme`。字号阶梯 10/11/12/13/15/17/22/28，由 `tests/test_design.py` 检查。7 个动效时长。对比度 4.5:1 有测试。 | `app.css` 抄了变量，`family.css` 最后加载去覆盖形状。CSS 有 15 种字号写死（12px 302 次、13px 232 次、12.5px 30 次…）、10 种圆角写死，`app.css` 里写死的 hex 颜色 103 个。 | 变量只是"贴皮"，没有真正生效 |
| 设计文档 | `docs/DEVELOPMENT.md` 的界面章节，是唯一的规则 | `REDESIGN.md`（说外框是单色）、`DESIGN-SYSTEM-2.md`（说海军蓝变量）、`app.css`（实际用 BioManager 的值）三者互相矛盾 | 需要只留一份规则 |
| 设置 | Mac 系统设置式：分组 You / Lab，自动保存 | 也是 Mac 式，9 个类别，但"模型"页要按"保存"，新建分析页上又有一份端点设置 | 已经接近；去掉重复、改成自动保存 |
| 撤销 | `offerUndo()`、`removeLater()`，用撤销代替确认 | 没有 `confirm()`（好）；但删除、重跑没有撤销 | 补上撤销 |
| AI | 一个右侧面板（⌘J）。提案卡片。页面上的 `data-ref` 描边。只记住人确认过的内容（ADR 0016）。 | composer 加浮层线程（`ask.js`），另有"实验室聊天"页（`/api/chat`），模型选择器有 2 个（加上死代码是 3 个） | 见第 0 节 |
| 和对方的连接 | `bioanalyst://experiment/<id>?server=` 链接；接收 BioAnalyst 的报告作为提案 | 手贴 `bmt_` token；REST `/api/v1`；以提案方式回传 | 可以改用 OAuth 和 MCP |

---

## 2. 实际看到的问题（按影响大小排序）

1. **运行页三栏互相挤（截图：默认页）。**
   - 中栏是门控复核，右栏"Figure"在分析完成前是空的，却一直占着约 1/4 宽度。
   - 浮在下方的对话线程（"Waiting for you: the gate review"）**盖住了门控表格**。
   - 同一条"等你复核门控"的信息出现了三次：顶部状态、中栏卡片、线程卡片。
2. **入口重复。**
   - 新建分析有三条路：`renderNew`、start sheet、实验页上的 Auto / With the AI / By hand。
   - `#/new` 页面上还有"Model endpoint"和"Check"按钮，和设置页重复，而且用的是浏览器原生文件选择框。
   - 调整一个分析有五条路：bench、flowboard 加 adjust sheet、旧的门控编辑器、旧的"Adjust…"、用文字"Revise…"。
3. **没有"今天要做什么"的首页。**
   - 侧栏 Inbox 里平铺了 26 个分析，标题被截断。其中 9 个在等人。
   - BioManager 用 Home 页的"需要看一眼"和"今日简报"解决这个问题，BioAnalyst 没有对应的地方。
4. **侧栏的信息结构不清。**
   - 项目页上叫"Lab share"，侧栏树里只看到"Inbox"。
   - 底部把"去哪里"（BioManager、Public data、Workflows）和"工具"（Lab chat、Conflicts）混在一起。
   - Conflicts 是一个只有数字的入口，适合放进首页的"需要处理"。
5. **两套聊天、两到三个模型选择器。**
   - Lab chat 页和运行页的 composer 线程是两套东西。
   - `DESIGN-SYSTEM-2.md` 说 composer 是"唯一的聊天入口"，实际上并不是。
6. **死代码和旧的回退路径。**
   - `app.js:1746-1808` 的旧设置页永远执行不到。
   - `app.js:834-873` 的旧结果页也是。
   - `web.py:2592-2676` 在 `/` 下还留着内嵌 HTML 页面。
7. **样式不统一。** 32 个 CSS 文件，加上 `family.css` 最后覆盖；写死的字号、圆角、颜色绕开了变量；`index.html` 手动加载 30 个样式表。
8. **BioManager 页面要求手贴 token。** BioManager 已经有 OAuth（`app/oauth.py`），能"点一下、在 BioManager 里同意"就连上。

---

## 3. 目标结构（照 BioManager 的样子）

### 3.1 外壳

```
┌ 侧栏（玻璃，可折叠）──┐┌ 顶部一行：⌘K 搜索 · 运行中/等待 指示 · 存储/计算 状态 · 账户 ─┐
│ ＋ 新建分析            ││ 页面工具栏：标题 · 副标题 · 主要操作（只放一个主按钮）          │
│ 工作区                 │├──────────────────────────────────────────────────────────┤
│   主页 (Needs you 9)   ││ 内容（不透明，整页宽）                                       │
│   项目                 ││                                                            │
│   资料库               ││                                                            │
│ 来源                   ││                          ┌ AI 悬浮窗（可拖动、改大小、吸附）┐ │
│   BioManager           ││                          │ 历史 · 上下文 · 模型             │ │
│   公共数据 / 复现      ││                          │ 内容块 · 提案卡片 · 步骤         │ │
│ 工具                   ││                          │ [附件] 输入框            ⌘J     │ │
│   流程模板 (Workflows) ││                          └──────────────────────────────────┘ │
│ ─────                  ││       （操作内容时，悬浮窗缩成一条胶囊）                        │
│ 设置 · 帮助            ││  拖文件到窗口任意位置 → 出现放置层（见第 5 节 F1）                 │
└────────────────────────┘└──────────────────────────────────────────────────────────┘
```

- **主页**（新增），对应 BioManager 的 Home：
  - 等你的（复核、问题、Labeling 检查点，按等待时间排序）；
  - 运行中；
  - 最近完成；
  - 来自 BioManager、待分析的实验；
  - 已回传、待 BioManager 批准的报告；
  - 冲突。

  启动时打开主页，不再打开"最新一次运行"。
- **项目树**只放项目和实验。单次运行收进实验页的 runs 标签，侧栏不再平铺 26 条。
- **Lab chat、Conflicts 从侧栏移除。** 聊天并入 AI 悬浮窗，冲突并入主页。
- **AI 悬浮窗**：保留悬浮，⌘J 打开或收起，行为改进见第 0 节。上下文条（"On: Analysis"）保留在输入框上方。
- **内容占满整页宽**：
  - 运行页常驻的 Figure 右栏去掉，预览移到 Results 和 Figures 阶段里显示；
  - 检查器（运行详情、历史）需要时才从右侧滑出，不常驻。

### 3.2 一个分析的流程（不变，但每步只有一条路）

```
新建分析 = 一个 start sheet（文件/文件夹 · 标题 · 实验说明 · 谁来决定）
   ↓
Raw → Labels → Analysis → Results → Figures   （阶段条不变）
                  │
                  └ 调整：只留 "工作台"（bench：步骤 | 结果 | 调整）
                     flow 用 flowboard 作为 bench 的一个视图；scRNA 用 scrnaboard
                     旧门控编辑器、旧 Adjust、review_cards 的重复渲染 → 删除或并入
   ↓
Results 上：发送到 BioManager（提案） · 导出 · reproduce.py
```

---

## 4. 分阶段计划

每个阶段都单独发版。每个阶段结束时，都要跑 `pytest -q` 和对应的 `desktop/dev/*_walkthrough.py`，并重拍截图。

### P0：清理，不改外观（约 3 天）

| # | 做什么 | 改哪里 | 完成标准 |
|---|---|---|---|
| 0.1 | 删掉执行不到的旧设置页、旧结果页、`/` 下的旧 HTML | `app.js:1746-1808`、`834-873`；`web.py:2592-2676` | 测试通过；`/` 跳转到 `/app/` |
| 0.2 | 新建 `desktop/ui/lib/dom.js`，导出 `esc`、`api`、`icon`；37 份 `esc` 和直接写的 `fetch(` 改成用它 | 所有 `desktop/ui/*.js` | `grep "const esc ="` 只剩 1 处 |
| 0.3 | `#/new` 去掉模型端点字段，直接打开 start sheet | `app.js:1684-1726`、`start.js` | 新建分析只有一个界面；端点只在设置里改 |
| 0.4 | 设计文档只留一份：`DESIGN-SYSTEM-2.md` 和 `REDESIGN.md` 里与现状矛盾的段落标成"已被取代"，新规则指向 BioManager 的 `docs/DEVELOPMENT.md` 界面章节，另记 BioAnalyst 自己的差异（蓝色品牌色、Okabe-Ito 数据色） | `docs/redesign/` | 只有一份规则文档 |

### P1：设计变量真正生效（约 1 周）

| # | 做什么 | 完成标准 |
|---|---|---|
| 1.1 | 字号收敛到 BioManager 的阶梯（10/11/12/13/15/17/22/28）。12.5px、13.5px、11.5px、14px 等全部换成变量。照 BioManager 加一个 `tests/test_design.py`，检查 CSS 里不出现写死的 px 字号和圆角。 | 测试通过 |
| 1.2 | hex 颜色换成变量（`app.css` 103 个、`figures.css` 63 个…）。数据色除外。 | 暗色模式下没有漏色 |
| 1.3 | 把 `family.css` 的形状合进各组件，不再"最后覆盖"。CSS 合并为 `tokens.css`、`shell.css`、`components.css` 和各屏幕的文件，由 `index.html` 按顺序加载。`treefolders.js`、`status.js` 里动态注入的 CSS 也移进来。 | 样式表从 32 个降到约 12 个 |
| 1.4 | 照 BioManager 的 `/design` 加一页 `#/design` 组件展示（只在开发模式下出现），方便对照 | — |

### P2：外壳与信息结构（约 1.5 周）

| # | 做什么 | 改哪里 | 完成标准 |
|---|---|---|---|
| 2.1 | 新增**主页** `#/home`，数据来自现有的 `/api/tree`（已经有 `status`、`needs`、`open_findings`）。启动默认打开它。 | 新文件 `home.js`；`app.js` 的路由 | 9 个等待的分析在一屏内看完，点一下直达对应复核 |
| 2.2 | 侧栏分组（工作区 / 来源 / 工具），底部只放设置和帮助；移除 Lab chat 和 Conflicts | `index.html:73-88`、`app.js` 的 `markNav` | 和 BioManager 的侧栏结构一致 |
| 2.3 | 项目树只显示项目、文件夹、实验，运行收进实验页 | `treefolders.js`、`renderTree` | 侧栏不再平铺几十条运行 |
| 2.4 | 顶部一行：⌘K 搜索（项目、实验、运行、样本），以及"运行中 / 等你"指示 | 新文件 `omnibox.js`，参考 BioManager 的 `global-search.js` | ⌘K 能跳到任意实验或运行 |
| 2.5 | 统一页面工具栏：标题、副标题、操作 | 各 `render*` | 每页只有一个主按钮 |
| 2.6 | 把 `app.js` 拆开：`library.js`、`projects.js`、`conflicts.js`、`history.js`、`run.js`（运行页外框）；门控编辑器的多边形计算并入 `gatedraw.js` | `app.js` 2825 行 | `app.js` 只剩路由、状态和外壳，少于 800 行 |

### P3：分析流程只留一条路（约 1.5 周）

| # | 做什么 | 完成标准 |
|---|---|---|
| 3.1 | 运行页布局：去掉常驻的 Figure 右栏；复核卡片只在中栏出现一次；状态只在页头显示 | 截图中门控表不再被遮住 |
| 3.2 | 调整：所有检测类型都进 bench（步骤 / 结果 / 调整）。flowboard 和 scrnaboard 作为 bench 的视图。删除 `showGateEditor`、`showAdjust`，以及 localStorage 的"board 或 steps"开关。 | `app.js:630-662` 的分支只剩一个 |
| 3.3 | 弹层统一成两种：`Sheet`（大的，从右侧推开）和 `Dialog`（小的，有头、体、尾，一个主按钮，删除按钮单独放左边）。建一个 `lib/dialog.js`，学 BioManager 的 `dialogs.js`。 | 原来至少 5 种弹层，现在 2 种 |
| 3.4 | 撤销：删除分析、删除项目、丢弃版本，都改成 `removeLater`，即先在 toast 里给出"撤销"，toast 消失后才真正执行（学 BioManager 的 `shell.js`）。 | 不可逆操作都能撤销，或有明确提示 |
| 3.5 | 设置：所有字段自动保存（去掉 Save 按钮），分组改为 "你 / 实验室"，模型页的排版和 BioManager 的 AI 设置页一致 | — |

### P4：AI 悬浮窗与 BioManager 连接（约 2–2.5 周，可以和 P3 并行）

| # | 做什么 | 完成标准 |
|---|---|---|
| 4.1 | 和 BioManager 一起抽出 `biofamily-ai` 共用包，含 providers、cli 和 ui 模块（见第 0 节） | BioManager 的测试在新包上全部通过 |
| 4.2 | BioAnalyst 的 `providers.py` 换成共用包。CLI 改为通过 MCP 拿到工具：BioAnalyst 起一个本地 MCP，暴露分析工具，取代 JSON 信封。 | `test_providers_claude.py`、`test_agent.py` 通过；本地模型模式下仍然拒绝公网端点 |
| 4.3 | 悬浮窗改进：能拖动、改大小、吸附、专注模式；操作内容时缩成胶囊；内容区自动留出空白（见第 0 节） | 截图里任何表格都不再被遮住；位置在重启后保持 |
| 4.4 | 悬浮窗里装上共用的 ui 模块：内容块、提案卡片、附件、历史。删除 Lab chat 页（`renderChat`、`/api/chat` 改由窗口调用）和第二个模型选择器。 | 只有一个 AI 窗口；复核节点显示为提案卡片 |
| 4.5 | 用 OAuth 连接 BioManager：设置 › BioManager 改成"连接"按钮，在 BioManager 里同意即可，不再贴 token（保留贴 token 作为后备） | 连接一步完成；token 仍然只本机可读 |
| 4.6 | 可选：BioAnalyst 的 agent 通过 BioManager 的 `/api/v1/mcp` 读动物、分组记录，不再自己写 REST 调用 | — |

---

## 5. 新功能

### 现在已经有的基础

- **网络盘和云同步盘可以当项目根目录。** `benchanalyst/library.py`：
  - 识别 SMB、NFS、AFP、WebDAV、sshfs 挂载（`mounts()`、`root_kind()`），以及 Dropbox、OneDrive、Google Drive、Box 的同步文件夹；
  - 新用户没有项目时，会建议已挂载的盘（`suggestions()`）；
  - 共享盘只读时，结果写到 `~/.bioanalyst/experiments/<id>/`。
- **按文件内容识别检测类型。** `benchanalyst/detect.py` 的 `sniff()` 和 `detect_folder()` 能认出 FCS、h5ad/10x、qPCR 导出、板图、凝胶和印迹扫描、显微图像等，并能生成实验说明草稿（`draft_sheet()`）。
- **模型服务器可以放在实验室的机器上。** `deploy/`：在 Slurm 节点上跑 vLLM，有 `tunnel.sh`；设置里也能填局域网端点。
- **BioManager 知道数据在哪。** 每个项目文件夹有"Data folder"字段（`storage_path`，见 BioManager `project_folder.html:250`），可以写网络盘路径。
- **缺什么：**
  - 拖放只有两种：在侧栏里拖动分析，和把附件拖到输入框（`composer.js:116`）。从 Finder 拖进来的数据文件，没有地方接；
  - 挂载网络盘要在 Finder 里自己做；
  - 分析只能在本机跑；
  - 数据文件从不移动或整理，`library.py` 写明 "Nothing is copied or moved"。

### F1. 拖放：照 BioManager 的做法，铺满整个窗口（约 1 周）

| 拖到哪里 | 结果 |
|---|---|
| 主页或任意空白处 | 用这些文件新建分析：打开 start sheet，文件已填好，检测类型已识别 |
| 侧栏里的项目或文件夹 | 把数据加到这个项目；需要时整理文件（F4） |
| 实验页 | 加到这个实验，例如补测的样本、新的一块板 |
| 运行页的 Raw 阶段 | 加数据并生成新版本，旧版本保留 |
| AI 悬浮窗 | 作为附件，例如板图照片、笔记本照片、方法 PDF。按 BioManager 的规则：照片先转成 JPEG，长边不超过 2000 px；最多 10 个；发送前先预览 |

- **向 BioManager 学的：**
  - 拖进窗口时出现一层放置提示，写明"放在这里会发生什么"（`.is-over`、`.is-drop-target` 的样式）；
  - 支持粘贴（⌘V），截图和照片直接粘进 AI 窗口；
  - 不支持的文件当场说明原因，不静默忽略。
- **关键技术点：桌面版要用 Tauri 的原生拖放事件**（`onDragDropEvent`），拿到文件的**真实路径**，而不是用 HTML5 拖放把文件内容上传一遍。这样 NAS 上几十 GB 的数据就地分析，不会复制。浏览器版（`bioanalyst web`）没有真实路径，退回到上传。
- 改哪里：
  - 新建 `desktop/ui/lib/dropzone.js`，全局只有一个放置层，由各页面注册"放到我这里会怎样"；
  - `desktop/src-tauri/src/` 转发拖放事件；
  - 现在 `composer.js` 和侧栏里各自写的拖放逻辑并进来。
- 完成标准：从 Finder 拖一个 FCS 文件夹到主页，3 秒内出现 start sheet，检测类型已识别，没有发生任何复制。

### F2. 连接网络盘（NAS）（约 1 周）

- **设置里新增"存储"页**，列出所有项目根目录及其状态：已连接、未挂载、只读、云端占位。
- **"连接服务器"**：输入 `smb://nas.lab.local/LabShare`（也支持 afp、nfs）：
  - macOS 上调用系统挂载，密码交给系统钥匙串，BioAnalyst 自己不存；
  - 记住这个共享，下次启动时自动重新挂载，或者点一下重新挂载。
- **项目所在的盘没挂上时：**
  - 侧栏和主页把项目显示为"离线"，并给出"重新连接"按钮。现在 `/api/tree` 已经有 `missing` 字段；
  - 不能显示成"空项目"，更不能当成数据被删了。
- **云同步盘：** OneDrive、Dropbox 的"仅在线"占位文件要识别出来，分析前提示下载，不要读到 0 字节的文件。
- **大的共享盘：**
  - 扫描改成增量的，只看修改时间变了的文件夹；
  - 扫描在后台进行，并显示进度。现在扫到 20000 个文件夹就停（`MAX_DIRS`）。
- **和计算服务器的路径对应（给 F3 用）：** 同一个共享，在 Mac 上是 `/Volumes/LabShare`，在服务器上是 `/mnt/labshare`。在"存储"页里记下这个对应关系，计算时自动换算路径，数据不用传。
- 完成标准：
  - 断开 NAS 后，项目显示"离线"，点"重新连接"能恢复；
  - 只读共享上的分析照常进行，结果写到本机。

### F3. 连接计算服务器（分三步，从易到难）

| 步 | 内容 | 适合 | 工作量 |
|---|---|---|---|
| 3a | **模型服务器向导**：设置 › 模型里加"通过 SSH 连接"。把 `deploy/*/tunnel.sh` 的做法做进界面：主机、用户名、端口，SSH 密钥用系统里已有的（`~/.ssh`、ssh-agent），然后测试连接。 | 32 GB GPU 在实验室服务器上，Mac 上没有 GPU | 3–4 天 |
| 3b | **远程分析后端**：在实验室服务器或工作站上跑 `bioanalyst web`（或一个只提供服务的版本），桌面版不启动本地后端，经 SSH 隧道连过去。数据在服务器也挂载的 NAS 上，靠 F2 的路径对应，不传数据。界面不变，顶部显示"在 lab-gpu-01 上运行"。 | 大的 scRNA（超过 15 万细胞）、Cellpose、3-D 图像；整个实验室共用一台机器 | 1.5–2 周 |
| 3c | **把单个重的步骤交给集群**（Slurm）：只把 Cellpose、scRNA 整合这类步骤作为作业提交（`sbatch`），本机等结果、显示排队状态；其他步骤还在本机跑。 | 有 HPC 账号，没有常开的服务器 | 2–3 周 |

- 安全规则，和现在的隐私承诺一致：
  - 只连本机、局域网或用户自己的 SSH 主机，不连公共云端点；
  - 不存密码，只用系统的 SSH 密钥和钥匙串；
  - 每次分析的版本记录里写明它在哪台机器上跑、用了哪个软件环境，保证 `reproduce.py` 能复现。
- **建议先做 3a**，再做 3b。3c 等真有 HPC 用户需要时再做。
- 3b 要改的地方：
  - `desktop/src-tauri/src/backend.rs` 现在只管本地后端，要加"远程"模式和隧道；
  - `api()` 已经集中在 `app.js:73`，换地址比较容易。

### F4. 把拖进来的文件整理到对应文件夹（约 1.5 周，依赖 F1）

原则：**只在需要时整理**；**先给方案，再动手**；**能撤销**。

1. **判断要不要整理。** 文件已经在某个项目根目录下、并且所在的文件夹像一个实验（`detect_folder` 认得出），就**原地分析，不动文件**。只有散落的文件（桌面、下载、U 盘、仪器导出目录）才提出整理。
2. **识别每个文件**，用 `detect.sniff()`：检测类型、仪器、日期（从文件元数据或文件名读）、板号和样本名。
3. **找目标位置**，按优先级：
   - (a) 已有的实验：名称、日期、板号或样本名对得上；
   - (b) BioManager 里的实验：已连接时，按名称和日期匹配，目标是该实验所在项目文件夹的"Data folder"（`storage_path`）；
   - (c) 新建一个实验文件夹。
4. **命名规则**：
   - 从实验室现有的文件夹里学，例如现有文件夹多为 `2026-11-18_spleen_flow/raw/`，就照这个格式命名；
   - 学不出来时，用默认格式 `YYYY-MM-DD_<名称>_<检测类型>/raw/`；
   - 可以在设置 › 存储里改。
5. **给出方案，确认后执行**：
   - 弹出一个 Sheet，表格每行一个文件：原位置 → 新位置、新建的文件夹、匹配到的实验、理由。每行都能改目标或取消；
   - 点"整理"才执行。
6. **安全执行**：
   - 默认**复制**，可选**移动**；
   - 复制后逐个校验（大小加哈希）；同名文件不覆盖，自动加后缀；
   - 网络盘断开时整批暂停，不留下一半的状态。
7. **能撤销**：
   - 整理记成一批操作，toast 里给"撤销"（同 BioManager 的 `offerUndo`）；
   - 实验日志（`log.jsonl`）记下每个文件从哪来、到哪去，日后可查。
8. **AI 只在拿不准时帮忙**：规则匹配不上（比如文件名是 `Plate1_final_v2.xlsx`），才问 AI 悬浮窗里的模型给建议，并以提案卡片的形式出现。默认用规则，不依赖模型。

- 改哪里：
  - 新建 `benchanalyst/organize.py`，提供 `plan(files, library, biomanager)` 和 `apply(plan)`、`undo(batch)`；
  - 新建 `web_organize.py`；
  - 新建前端 `organize.js`，复用 P3.3 的 Sheet；
  - `library.py` 文件头里 "Nothing is copied or moved" 改成"只有你在整理方案里确认后才复制或移动"。
- 测试：
  - 用 `tests/` 里的合成数据：散文件进来，得到正确的方案；
  - 执行后撤销，文件和原来逐字节一致；
  - 同名冲突、只读盘、执行中途断开，这三种情况都要覆盖。

### 新功能的顺序

```
F1 拖放 ──→ F4 整理（依赖 F1 拿到真实路径）
F2 NAS ──→ F3b 远程后端（依赖 F2 的路径对应）
F3a 模型服务器向导（独立，随时可做）
```

---

## 6. 风险

- **评测可复现性。** 打过 tag 的评测版本（`versions/`、`round4-ba`）不受影响。但 P4.2 改了 CLI 的调用方式，Claude Code 一侧的结果可能变化，需要在开发数据上重跑一次冒烟测试，并记进 `PROTOCOL.md`。
- **共用包的版本管理。** 两个仓库各自锁定一个版本，升级时各自跑自己的测试。
- **隐私承诺。** 引入 BioManager 的 provider 层时，BioAnalyst 原有的限制必须保留（本地模型模式下拒绝公网端点、不存 API key），用测试锁住。
- **移动用户的数据。** 这是 F4 带来的新风险。默认只复制；移动前必须先校验、保留撤销记录；先在测试里覆盖断网和只读的情况，再上线。
- **远程后端。** F3b 会让数据离开这台 Mac，到实验室自己的服务器上。README 的"不离开实验室"仍然成立，但要写清楚。版本记录里要写明在哪台机器上跑的。

## 7. 需要你决定

已定：
- AI 保留悬浮窗，不改成侧栏；向 BioManager 学拖放、附件、提案卡片、历史等。
- 新增连接计算服务器、连接 NAS、整理拖进来的文件。

还要你定：
1. AI 的共享方式：抽共用包，还是先把需要的前端模块复制过来（快约一周，以后再收拢）？
2. BioAnalyst 是否开放 API key 类模型（例如 Anthropic API、OpenAI 兼容云端）？
3. 整理文件默认**复制**还是**移动**？（建议默认复制。）实验室有没有固定的文件夹命名规则？如果有，请给我一个真实的例子。
4. 计算服务器是哪种：一台常开的 GPU 工作站（适合 F3b），还是有 Slurm 的 HPC（适合 F3c）？NAS 是哪种（Synology、学校的 SMB 共享，还是其他）？服务器上能挂载同一个 NAS 吗？
5. 要不要支持 Windows？F2 的挂载和 F1 的原生拖放，在 Windows 上要另外做。
6. 先做什么。建议顺序：
   - P0 清理；
   - P3.1 运行页布局，加 4.3 悬浮窗改进（立刻解决遮挡）；
   - P2.1 主页；
   - F1 拖放，然后 F4 整理；
   - F2 NAS，然后 F3a，再 F3b；
   - P1 和其余各项穿插进行。
