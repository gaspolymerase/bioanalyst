# BioAnalyst 优化计划：对齐 BioManager 的结构、界面与 AI 面板（2026-12-31）

依据：
- BioManager `98da2aa`（3.7.0：Mac 式设置、用撤销代替确认、能记住过往实验的 AI）。
- BioAnalyst `e966ece`（0.2.2）。
- 在本机用 `desktop/dev/demo_server.py` 跑起 BioAnalyst，逐页截图看过：运行页、新建分析、项目、实验室聊天、BioManager、设置。

本文件是计划，不改代码。每一项都写了"改哪里"和"做到什么算完成"。

---

## 0. 先回答：BioManager 的 AI 面板，BioAnalyst 能不能直接用？

**不能原样直接用，但大部分可以复用。** 前端界面和"谁来跑模型"这一层值得共用；后端的 agent 和工具不能共用。

| 层 | BioManager 里的文件 | 能否给 BioAnalyst 用 | 原因 |
|---|---|---|---|
| 面板界面 | `ai-panel.js` 1264 行、`ai-panel.css` 981、`ai-blocks.js` 419、`ai-cell.js` 502 | **能，需要一层适配** | 它只通过约 15 个 `/ai/*` HTTP 接口和后端说话。依赖的全局对象有限：`BioHtml.escape`、`BioDialog`、`t()`、`icons.svg`、Tailwind 设计变量。BioAnalyst 的 `app.css` 已经抄了同一套变量。 |
| 模型提供方 | `ai_providers.py` 407 行（只用标准库）、`ai_cli.py` 584 行 | **能，而且比 BioAnalyst 现在的好** | 见下方说明。 |
| Agent 循环与工具 | `ai_agent.py`、`assistant_tools.py`（约 41 个工具）、`proposals.py` | **不能** | 这些工具读写的是动物、笼位、试剂等记录。BioAnalyst 的 agent 跑的是分析工具，数字必须经引用检查，还有复核节点。两边语义不同。 |
| 存储与推送 | SQLAlchemy 表 `AiConversation/AiMessage/AiEvent/AiMemory`；前端每 400 ms 轮询 `/events?since=` | **不能直接用** | BioAnalyst 是 FastAPI，没有 SQLAlchemy；它已经用 SSE 推送（`/api/ask/stream`、`/api/runs/{id}/live`），比轮询更好。 |
| 登录与权限 | Flask 会话、`ApiToken`、OAuth（`oauth.py`）、MCP（`mcp_http.py`） | 不搬过来，**但可以接上** | BioAnalyst 可以像 claude.ai 一样，用 OAuth 连接 BioManager，不用再手贴 `bmt_` token。 |

模型提供方这一层为什么值得换：
- BioManager 的 CLI 驱动通过 **MCP** 把工具交给 Claude Code、Codex、Gemini CLI 和 Qwen Code。BioAnalyst 的 `providers.py` 用的是"JSON 信封"。BioManager 的 `docs/plans/ai-inside.md:122` 写明了这一点更好。
- 它还支持 Ollama、LM Studio、vLLM、SGLang，以及各家 API。
- 这层代码最初就是从 BioAnalyst 的 `providers.py` 借过去的，现在两边已经分叉。

### 推荐做法：做成"共用包 + 适配器"，不要复制粘贴

1. **先抽出共用包**，暂名 `biofamily-ai`，用 git subtree 或一个小的 pip 包：
   - `providers/`：来自 `ai_providers.py` 和 `ai_cli.py`。把"实验室策略检查"（BioManager 的 `ai_settings.refusal`）做成可注入的钩子。BioAnalyst 在这里放自己的规则：本地模型模式下拒绝公网端点、不存 API key。
   - `panel/`：`ai-panel.js`、`ai-blocks.js`、`ai-cell.js` 和 CSS，改成不依赖框架的模块。用 `mountAiPanel(adapter)` 注入以下内容：
     - 接口地址；
     - `escape`、`t()`、`dialog`、图标路径；
     - 推送方式（轮询或 SSE）；
     - 页面上下文 `{path, title, selection}`。
2. **BioManager 先换用这个包**，行为不变，用它现有的测试保证。
3. **BioAnalyst 写适配器** `benchanalyst/web_ai.py`，在 FastAPI 上实现同一份 `/ai/*` 接口：

   | BioManager 面板的概念 | BioAnalyst 里对应的东西 |
   |---|---|
   | conversation | 当前分析或实验的线程，即现有 `ask` |
   | events | 现有的 `livefeed.py` 和 SSE，面板改用 EventSource |
   | proposal 卡片（批准 / 修改 / 丢弃） | 复核节点：`/review`、`/revise`、`/answer` |
   | block | 结果表、统计、门控图、板图。`ai-blocks.js` 已经有 table、stats、plate 等类型。 |
   | `data-ref` 描边（"AI 正在读这个"） | 运行页里正在被 agent 处理的步骤或样本 |

4. 完成后，BioAnalyst 删掉"实验室聊天"页（`renderChat`）和浮在运行页上的对话线程，只留**一个右侧 AI 面板（⌘J）**，和 BioManager 一模一样。这也正是 BioManager 自己的计划（`ai-inside.md`）选择侧栏、放弃独立聊天窗口的理由。

**工作量粗估：**

| 做法 | 工作量 | 代价 |
|---|---|---|
| 推荐做法（共用包 + 适配器） | 约 2–3 周（抽包 1 周，BioAnalyst 适配 1–2 周） | — |
| 最快的做法：把面板前端复制进 BioAnalyst，加几个兼容函数，后端写适配器 | 约 1 周 | 以后两份代码会分叉 |

**需要你定的事**（见第 6 节）：BioAnalyst 是否也开放 API key 类提供方，例如 Anthropic API、OpenAI 兼容云端？现在它的隐私承诺是"只有本地模型，或 Claude Code、Codex 用自己的登录"。

---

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
┌ 侧栏（玻璃，可折叠）──┐┌ 顶部一行：⌘K 搜索 · 运行中/等待 指示 · 账户/模型 ──────────┐
│ ＋ 新建分析            ││ 页面工具栏：标题 · 副标题 · 主要操作（只放一个主按钮）       │
│ 工作区                 │├──────────────────────────────────────────┬──────────────┤
│   主页 (Needs you 9)   ││ 内容（不透明）                              │ 检查器/AI 面板 │
│   项目                 ││                                           │ （⌘J，推开页面， │
│   资料库               ││                                           │  不覆盖）       │
│ 来源                   ││                                           │              │
│   BioManager           ││                                           │              │
│   公共数据 / 复现      ││                                           │              │
│ 工具                   ││                                           │              │
│   流程模板 (Workflows) ││                                           │              │
│ ─────                  ││                                           │              │
│ 设置 · 帮助            ││                                           │              │
└────────────────────────┘└──────────────────────────────────────────┴──────────────┘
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
- **Lab chat、Conflicts 从侧栏移除。** 聊天并入 AI 面板，冲突并入主页。
- **AI 面板**：右侧、推开页面、⌘J。它替代运行页的浮层线程和 Lab chat 页。上下文条（"On: Analysis"）保留在面板的输入框上方。
- **右栏统一**为"检查器 / AI 面板"二选一：
  - 运行页的 Figure 预览改到 Results 和 Figures 阶段里显示；
  - 分析没完成时不占位。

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

### P4：AI 面板与 BioManager 连接（约 2–3 周，可以和 P3 并行）

| # | 做什么 | 完成标准 |
|---|---|---|
| 4.1 | 和 BioManager 一起抽出 `biofamily-ai` 共用包，含 providers、cli 和 panel（见第 0 节） | BioManager 的测试在新包上全部通过 |
| 4.2 | BioAnalyst 的 `providers.py` 换成共用包。CLI 改为通过 MCP 拿到工具：BioAnalyst 起一个本地 MCP，暴露分析工具，取代 JSON 信封。 | `test_providers_claude.py`、`test_agent.py` 通过；本地模型模式下仍然拒绝公网端点 |
| 4.3 | `web_ai.py` 适配器加上前端面板挂载；删除 Lab chat 页、浮层线程和第二个模型选择器 | 只有一个聊天入口；⌘J 打开面板；复核节点显示为提案卡片 |
| 4.4 | 用 OAuth 连接 BioManager：设置 › BioManager 改成"连接"按钮，在 BioManager 里同意即可，不再贴 token（保留贴 token 作为后备） | 连接一步完成；token 仍然只本机可读 |
| 4.5 | 可选：BioAnalyst 的 agent 通过 BioManager 的 `/api/v1/mcp` 读动物、分组记录，不再自己写 REST 调用 | — |

---

## 5. 风险

- **评测可复现性。** 打过 tag 的评测版本（`versions/`、`round4-ba`）不受影响。但 P4.2 改了 CLI 的调用方式，Claude Code 一侧的结果可能变化，需要在开发数据上重跑一次冒烟测试，并记进 `PROTOCOL.md`。
- **共用包的版本管理。** 两个仓库各自锁定一个版本，升级时各自跑自己的测试。
- **隐私承诺。** 引入 BioManager 的 provider 层时，BioAnalyst 原有的限制必须保留（本地模型模式下拒绝公网端点、不存 API key），用测试锁住。

## 6. 需要你决定

1. 是否同意 AI 面板走"共用包 + 适配器"？还是先走"复制前端 + 适配器"，大约一周，以后再收拢？
2. BioAnalyst 是否开放 API key 类模型（例如 Anthropic API、OpenAI 兼容云端）？这会改变 README 里"不离开实验室"的表述。
3. 首页叫什么：主页、等你的，还是用 BioManager 的 "Home"？界面文字是否也要像 BioManager 一样做中英双语？
4. 先做哪一阶段。建议顺序是 P0 → P2.1（主页）→ P3.1（运行页布局）：用户感受最明显，风险最小。
