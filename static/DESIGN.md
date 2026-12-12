# Marglot · 朱批 前端设计

> 本文件是 `static/` 下界面的设计约定：平铺窗口壳（第 0–8 节）、视觉 token（第 9 节）与界面遥控（第 10 节）。页面是原生 JS / CSS，无框架、无构建步骤。
> 工具名不写死在页面里：`<title>` 等由服务端按 `marglot/branding.py` 填入 `index.html` 的占位符（第 8 节）。

## 0. 目标与原则

这个工具是用来长时间读一篇中英对照论文、批注、看改前改后、一轮轮提交的；除桌面外，也要照顾在手机和 8–11 英寸平板上阅读与批注。
页面是 Hyprland 默认 dwindle 布局的阅读台：正文、补充材料、扩展结果、PDF、目录、批注、证据……都是“应用”，
各开在平铺窗口里；点引用就在旁边开一个窗口看目标，看完关掉。

- **正文是主角。** 每个界面元素都要回答“阅读或批注时需要它吗？什么时候需要？”：段落操作在悬停时（桌面）或轻点段落后（触屏）出现；
  待处理批注组只在有待处理时出现；手机上向下读时顶栏与底部栏收起。
- **一处信息只出现一次**；**颜色只给状态，不给装饰**（第 9 节）；层级靠字重、字号、留白和对齐。
- **手机与平板单独设计**（第 7 节），不是缩小的桌面。
- 代码可读性优先：短函数、清晰命名、中文分段注释、扁平少嵌套；不做多余防御、开关与预留字段。
- CSP 是 `script-src 'self'`（不写内联脚本与 `eval`）。
- **核心与渲染分离**：窗口管理的数据结构与操作是纯函数（`wm-core.js`），不碰 DOM，可在空白页里单测；
  渲染（`wm-view.js`）只把状态画成 DOM、把指针手势翻译成核心操作。
- 一份状态（`WmState`）描述全部工作区；桌面、平板与手机读同一份状态，只是画法不同。

## 1. 文件

```
static/
  index.html             页面（服务端 / 填入名称、插件清单与插件资源，见 §8）
  tokens.css             视觉 token（第 9 节）与 body、版心变量
  content.css            正文与通用控件：段落行、单元格、徽标、公式、表、图、批注卡、目录条目、浮层、触屏尺寸
  shell.css              窗口管理器与壳的外观：顶栏、窗口、启动器、底部栏、面板、段落操作条（后加载，同名规则以它为准）
  figures.css、evidence.css、pdf-view.css   插件样式（插件启用时由服务端注入，位于 content.css 与 shell.css 之间）
  readscope.js           已读进度、“读后有改动”计数与跳转的纯函数（window.ReadScope）
  shell/
    wm-core.js           纯逻辑：dwindle 树、浮动层、工作区、焦点、序列化（window.WmCore）
    wm-keys.js           纯逻辑：按键 → 动作（mainMod、event.code、输入框例外）（window.WmKeys）
    wm-view.js           渲染：窗口定位、FLIP 动画、分隔条、浮动拖动 / 缩放、工作区滑动（window.WmView）
    shell.js             壳：应用注册、窗口实例、持久化、快捷键分发、启动器、引用路由、顶栏（window.Tiling）
    doc-render.js        文档行 → HTML（按窗口实例取数据）
    review.js            每篇论文一份的批注、轮次与逐文档已读（window.Review），变化时发壳内事件 'review'
    quote.js             引文定位与高亮（window.Quote）
    sentence.js          按句定位与高亮（window.Sentence）：分句、中英对应句对齐、文档窗口里的句子高亮（PDF 按句定位与遥控 goto 共用，§4.4）
    review-bar.js        顶栏的审阅部分：待处理 j / k、阅读进度与 u / p、“N 段读后有改动”与 i、“提交批注 (n)”与提交对话框
    drafts.js            离线草稿（插件 drafts）：网络失败的新批注暂存本浏览器，顶栏“待发送 n 条”，恢复后用原请求 ID 补发
    touch.js             触屏（手机、平板，§7）：底部栏、窗口与工作区面板、段落操作条、面板下拉关闭、键盘跟随、左右滑切视图、手机顶栏收起
    zoom.js              图 / 表全屏查看（window.Zoom）：桌面点击关闭；触屏双指缩放、单指拖动、双击放大
    poll.js              20 s 轮询：按打开着的文档窗口查 /version（变了在窗口顶部出“重新载入”提示条），按各工作区论文查批注
    remote.js            界面遥控（§10）：SSE 收服务端推来的白名单指令、执行、应答；报告最近活跃、工作区与形态
    apps/doc.js          应用“文档”（正文 / 补充 / 扩展 / 任意登记文档）
    apps/doc-notes.js    文档窗口部件：批注卡片、编辑器、选区 → 批注、批注显示筛选
    apps/doc-rail.js     文档窗口部件：批注旁注（卡片放正文右侧一栏、连线到引文；放不下时退回段后，§4.2）
    apps/doc-filter.js   文档窗口部件：标题栏漏斗面板（各部件的选项与段落筛选）与窗口顶部的标签条
    apps/help.js         应用“快捷键”
    apps/settings.js     应用“设置”：mainMod、主题、字体、字号、版心、段落编号、“已同步”标记、图表位置、阅读选项
    apps/toc.js          应用“目录”（插件 toc）：跟随焦点文档窗口，未读数与“改 n / 注 n”，无文档窗口时点条目在旁边新开正文
    apps/notes-list.js   应用“批注”（插件 rail）：本论文全部批注按文档分组，点条目到文档窗口的该段并聚焦卡片
    apps/pdf.js          应用“PDF”（插件 pdf-view，§4.4）+ 文档扩展：⌘ / Ctrl + 单击按句定位、f 打开 PDF 窗口
    apps/evidence.js     应用“证据”（插件 evidence-ui）+ 文档扩展：主张标记与徽标、证据筛选、e / Shift+E、顶栏“证据 n”
    apps/docs.js         应用“文档管理”：信息（提交、同步点、对比基准、页数、渲染 / PDF 时间）、文档清单与构建、清单声明；顶栏页数
    ext/*.js             文档扩展（公式、PDF 插图、同步徽标、改动徽标、图表位置说明……，见 §4）
```

## 2. 窗口管理器核心（`wm-core.js`，纯函数）

### 2.1 数据结构

```js
WmState = {
  version: 2,
  active: 1,                       // 当前工作区 1..9
  nextId: 7,                       // 下一个窗口编号
  windows: { 'w3': { app: 'doc', state: {...} } },   // 窗口 → 应用名与应用自己的可序列化状态
  workspaces: { 1: Workspace, ... }                   // 只存非空或用过的工作区
}
Workspace = {
  tree: Node | null,               // 平铺层：dwindle 二叉树
  floats: [{ id, x, y, w, h }],    // 浮动层：像素矩形（相对工作区），数组末尾在最上
  focus: 'w3' | null,              // 焦点窗口
  fullscreen: 'w3' | null,         // 全屏窗口（占满工作区，盖住其余窗口）
  paper: 'my-paper' | null,            // 工作区绑定的论文（§2.3）；null 为尚未选论文
}
Node = { win: 'w3' }                                   // 叶：一个窗口
     | { split: 'h' | 'v', ratio: 0.5, a: Node, b: Node }  // 内部结点：h 左右切（a 在左），v 上下切（a 在上）
```

- 一个窗口只在一个工作区里，要么在树上、要么在浮动层。
- 分隔条用结点路径标识：根为 `''`，往 a 走加 `'a'`，往 b 走加 `'b'`（如 `'ab'`）。
- 矩形 `Rect = { x, y, w, h }`；工作区区域 `area` 与间隙 `gap`（窗间隙）由渲染层传入，核心不读 DOM。

### 2.2 操作（全部返回新对象，不改入参）

| 函数 | 说明 |
|---|---|
| `emptyState()` | 空状态（工作区 1，无窗口） |
| `layout(tree, area, gap)` | 树 → `Map(窗口 → Rect)` 与 `splitters: [{ path, split, rect }]`；按比例切分，切口两侧各让半个 gap |
| `insertTiled(ws, id, area, { dir })` | dwindle 插入：把焦点叶一分为二，新窗口在 b 侧；`dir` 缺省时按焦点叶长宽比选（宽 ≥ 高 → `h`，否则 `v`）。树空时新窗口即根 |
| `removeWindow(ws, id)` | 从树或浮动层删掉；被删叶的兄弟结点顶替父结点；焦点移到顶替者的第一个叶（再无则浮动层最上一个） |
| `swapWindows(ws, a, b)` | 交换两个平铺叶的位置（树形不变） |
| `neighbor(ws, id, dir, area, gap)` | 方向焦点：`dir ∈ l r u d`。在该方向上、垂直轴有重叠的窗口里取边距最近者（重叠多者优先）；含浮动窗 |
| `setRatio(ws, path, ratio)` | 改分隔比例，夹在 0.1–0.9 |
| `toggleSplit(ws, id)` | 焦点叶的父结点 h ↔ v |
| `toggleFloat(ws, id, area)` | 平铺 → 浮动：从树上摘下，矩形取原位置缩到 70% 居中；浮动 → 平铺：从浮动层摘下，按 `insertTiled` 插回 |
| `toggleFullscreen(ws, id)` | 全屏开 / 关（同一工作区同时只有一个） |
| `focusWindow(ws, id)` | 设焦点；浮动窗同时移到浮动层最上（置顶） |
| `moveFloat(ws, id, rect)` | 浮动窗新矩形（拖动、缩放） |
| `dockWindow(ws, id, target, side)` | 鼠标停靠：窗口从原处摘下，贴到目标平铺窗的 `l r u d` 一侧（目标一分为二）；`c` 为交换 |
| `floatWindow(ws, id, rect)` | 平铺窗拖到空处：变为浮动窗，放在给定矩形 |
| `openWindow(state, app, appState, { area, float, rect })` | 在当前工作区新开窗口（平铺或浮动），返回 `{ state, id }` |
| `closeWindow(state, id)` | 关窗：从所在工作区与 `windows` 一起删 |
| `closeWorkspace(state, n)` | 关整个工作区：其全部窗口（平铺、浮动、全屏）从 `windows` 一起删，工作区回到 `emptyWorkspace()`（论文绑定也解除）；不改入参 |
| `switchWorkspace(state, n)` | 切到工作区 n（不存在则建空的） |
| `moveToWorkspace(state, id, n, area)` | 把窗口移到工作区 n：原工作区删掉，目标工作区按原形态（平铺 / 浮动）插入并获得焦点；`canMoveTo` 不允许时原样返回；目标未选论文时绑定为窗口的论文 |
| `workspaceOf(state, id)`、`tiledIds(tree)`、`allIds(ws)` | 查询 |
| `paperOfWindow(state, id)` | 窗口所属论文：应用状态里的 `pid`（文档类窗口有，帮助 / 设置等没有） |
| `canMoveTo(state, id, n)` | 窗口能否移到工作区 n：不属于论文的窗口总能移；属于论文的只能移到同一论文或未选论文的工作区 |
| `setPaper(state, n, pid)` | 给工作区 n 绑定论文 |
| `serialize(state)` / `deserialize(text)` | JSON 往返；版本不符或解析失败返回 `emptyState()` |

焦点规则：新开窗口获得焦点；关窗焦点见上；切工作区恢复该工作区记住的焦点。全屏时方向焦点照常在树上移动，
全屏跟着焦点走（焦点移到别的窗口时退出全屏，与 Hyprland 一致）。

### 2.3 工作区与论文

工作区 1–9 是最外层容器，**每个工作区绑定一篇论文**（`Workspace.paper`），不同工作区可以放不同论文，互不串扰。

- 窗口里的应用一律用所在工作区的论文：文档窗口的 `state.pid` 总等于所在工作区的 `paper`（下面各条保持这一点），
  批注、已读、对比、提交计数都按 `pid` 分开（`env.review(pid)` 每篇论文一份）。壳里没有“全局当前论文”。
- 顶栏论文选择器作用于**当前工作区**：切工作区时显示该工作区的论文；在某工作区换论文只影响该工作区——
  其中的文档窗口原位改开新论文的同名文档（新论文没有该文档时开正文），布局不变；空工作区换论文后弹启动器选文档。
- 未选论文的工作区（新建 / 空）：切过去时自动弹出启动器，列出**全部论文的全部文档**（提示行写论文名），选中即绑定。
  已绑定的工作区里，启动器只列该论文的文档。
- 关闭整个工作区：顶栏编号（有窗口或已绑论文的）悬停时右上角浮出 ×（触屏是 `#m-sheet` 格子里常显的 ×），点它关掉该工作区的全部窗口并解除论文绑定，
  留在原地显示空工作区，不切走也不弹启动器；不弹确认框，底部提示“已关闭工作区 N（k 个窗口）· 撤销”停留 8 秒，点“撤销”恢复关闭前的整份工作区
  （窗口、布局、浮动、全屏、焦点、论文；窗口按序列化状态重新实例化，滚动位置丢失）。唯一的确认：有窗口存在未保存的源码修改
  （文档窗口部件的 `dirty()` 钩子，block-edit 取打开着的编辑器）时先 `confirm`。入口 `Tiling.closeWorkspace(n)`（返回关掉的窗口数），
  `toast(message, error, { label, run })` 可带一个动作按钮。
- 顶栏工作区编号上除窗口数外显示论文简称（论文 `id`），悬停显示全名。
- 移动窗口（拖到工作区编号、标题栏下拉、右键菜单、mainMod+Shift+数字）只允许在同一论文的工作区之间（或移到未选论文的空工作区，
  后者随之绑定）；拖动时悬停在别的论文的工作区编号上显示“不可放”提示（编号变红并标出该工作区的论文），松手不移动。
- 跨论文的引用（`?paper=` 指向另一篇）与页面 URL `?paper=`：打开到绑定该论文的工作区；没有则占第一个空的未选论文工作区（URL 的其余参数见 §6）。
- 顶栏“提交批注 (n)”是当前工作区论文的本轮计数（工作区里没有文档窗口也照常显示）；阅读进度与待处理跳转跟随当前工作区的焦点文档窗口。
- 序列化：`paper` 存在工作区记录里（`WmState.version` 为 2；版本不符的记录作废，从空状态开始）。
- 服务端无需改动：一个服务进程本就服务 `config.toml` 登记与自动发现的全部论文（`/api/papers`、`/api/papers/<id>/…`），
  `serve --paper` 只决定首次打开的论文。

## 3. 快捷键（`wm-keys.js`，纯函数）

浏览器拿不到 Super，mainMod 取：

| 平台 / 设置 | mainMod | “mainMod+Shift” 组合 |
|---|---|---|
| Linux / Windows（默认） | `Alt` | `Alt+Shift` |
| Mac（默认） | `Option ⌥`（即 `altKey`） | `⌥+Shift` |
| 设置改为 Ctrl+Shift | `Ctrl+Shift` | `Ctrl+Shift+Alt`（Shift 已被 mainMod 占用） |

- **一律按 `event.code` 匹配**（`KeyH`、`Digit1`、`Enter`……）：Mac 上 ⌥+字母的 `event.key` 是特殊字符（⌥H = `˙`）。
- 匹配时要求修饰键**完全一致**：Alt 模式下 `ctrlKey`、`metaKey` 必须为假；**从不使用 Cmd（metaKey）组合**，Cmd+W/Q 留给浏览器。
- 绑定（参照 Hyprland）：

| 键 | 动作 |
|---|---|
| mainMod + h / j / k / l（或方向键） | 焦点左 / 下 / 上 / 右 |
| mainMod + Shift + h / j / k / l | 与该方向的窗口交换 |
| mainMod + 1…9 | 切到工作区 |
| mainMod + Shift + 1…9 | 把焦点窗口移到工作区 |
| mainMod + f | 全屏开 / 关 |
| mainMod + v | 浮动开 / 关 |
| mainMod + q | 关闭焦点窗口 |
| mainMod + Enter | 应用启动器 |
| mainMod + e | 切换分割方向 |
| mainMod + 左键拖动 | 等同拖标题栏（停靠 / 交换 / 浮动 / 移到工作区，见 §5.4） |
| mainMod + 右键拖动 | 缩放浮动窗 |
| `?`（无修饰） | 快捷键帮助（应用“快捷键”） |
| `Esc` | 关闭启动器 / 浮层 |

- **输入框例外**：焦点在 `input / textarea / select / [contenteditable]` 里时，不拦截任何无 mainMod 的按键（`?`、
  应用单键等照常输入）；mainMod 组合仍归窗口管理器（与 Hyprland 一致，在批注框里也能切窗）。
- 应用的单键（文档窗口的 j / k / u / p / n / f / e……）发给焦点窗口的应用（`instance.keys[code]`），不是全局的；
  同一个键在不同应用里可以有不同含义。
- 已知浏览器保留键：Ctrl+Shift 模式下 Ctrl+Shift+Q（Linux / Windows Chrome 退出浏览器，需长按才生效）与
  Ctrl+Shift+J（开发者工具）无法被页面拦下；设置说明里写明，默认 Alt 模式不受影响。
- **可自定义**：上表是默认绑定。命令表在 `wm-keys.js`（全局命令）与各应用 / 插件里的 `WmKeys.registerApp(键名, 说明, { plugin })`
  （应用命令，键名即 `keys` 表里的键与默认组合）。用户在“快捷键”窗口里改、加、删组合，单条或全部恢复默认；
  改动整条记在浏览器偏好 `keymap`（命令 id → 组合数组，空数组为不绑定），mainMod 改了时未自定义的命令随之变化。
  同一组合只对应一条命令（录入时从原命令移走）。带 Ctrl / Alt 的组合在输入框里也生效，其余不拦截；
  未登记的应用键（PDF 窗口的 g、空格等）照旧按 `event.code` 发给应用。
- `WmKeys.match(ev, mainMod, overrides)` 返回 `{ action, arg }` 或 `null`；`WmKeys.isEditable(target)`；
  `WmKeys.defaultMod(platform)`（`navigator.platform` 含 Mac → `'alt'` 也是 ⌥，名称显示为 ⌥）。

## 4. 应用接口与文档扩展

### 4.1 应用

```js
Tiling.app('doc', {
  label: '文档',
  plugin: null,                 // 依赖的服务端插件名；未启用时不出现在启动器（如 'pdf-view'、'evidence'）
  launchItems(env) {            // 启动器条目（可按文档清单动态生成）
    return [{ label: '正文', state: { doc: 'main' } }, ...];
  },
  create(host) {                // 每个窗口一次；host 见下
    ...
    return {
      serialize() { return { pid, doc, view, anchor } },   // 存进 WmState.windows[id].state
      open(target) {},          // 可选：在本窗口内跳到目标（如锚点）
      resized() {},             // 可选：窗口尺寸变了（动画结束后调用一次）
      focused() {},             // 可选：成为焦点窗口
      keys: { KeyJ: fn },       // 可选：焦点在本窗口、无修饰键时的单键
      destroy() {},             // 可选：关窗前释放观察器等
    };
  },
});
```

`host`（每个窗口一份）：

| 字段 | 说明 |
|---|---|
| `id`、`state` | 窗口编号；恢复时的应用状态（新开时为启动器 / 引用给的状态） |
| `body` | 内容容器（窗口内滚动的元素） |
| `tools` | 标题栏里给应用放控件的容器（如文档的“中 / 双 / 英”与文档切换） |
| `setTitle(text)` | 标题栏文字 |
| `save()` | 应用状态变了（滚动、视图），壳防抖后写 localStorage |
| `openBeside(req, { float })` | 在本窗口旁新开窗口：`req = { app, state, target }` |
| `env` | 共享服务：`api`、`esc`、`prefs`、`docsOf(pid)`、`loadDocument(pid, doc, base)`（同一文档多窗口共用一次请求）、`review(pid)`（每篇论文一份的批注与已读，见 `review.js`）、`on / emit`（壳内事件：focus、review、progress、doc、reload、compile、floats）、`focusedDoc()`、`showDoc(pid, doc, target)`、`showApp(app, state, target, from)`（配套应用每工作区一个）、`whenDoc(pid, doc, fn)`、`reloadDoc(pid, doc)`、`windows()`、`papersInUse()`、`paperName(pid)`、`exts`、`toast`、`tooltip` |

引用路由：应用调 `host.openBeside(req, { float })`，壳在当前工作区以**发起窗口为焦点**做 dwindle 插入（float 时开浮动窗，
叠在发起窗口中央偏右下），新窗口获得焦点，应用实例创建后调用 `open(req.target)`。

### 4.2 文档扩展

一个页面有多个文档窗口，扩展按窗口调用。简单的扩展直接给钩子：

```js
Tiling.docExt('sync-badges', {          // 名字即服务端插件名，未启用时不加载
  rowBadges(row, view) { return html },  // 段头徽标（view = { pid, doc, data, view, root, scroller }）
  rowPrefix(row, view) { return html },  // 段头之后的说明行
  math: { ready(), render(el, tex, { display, lang, view }) },   // 公式引擎（单一提供者）
  decorate(view) {},                     // 正文渲染完（如 PDF 插图的懒加载观察器以窗口滚动容器为 root）
});
```

需要窗口状态的扩展写成**窗口部件**：`Tiling.docExt(name, { attach(win) })` 每个文档窗口实例化一次，返回部件对象；
批注（`doc-notes.js`）、旁注（`doc-rail.js`）与筛选（`doc-filter.js`）也是部件。`win` 是窗口上下文：`id、env、host、root、scroller、pid、doc、view、base、data、
rowEls()、rowOf(el)、rowElOf(pid)、reveal(pid)、flash(el)、scrollTo(el)、offsetIn(el)、renderMath(el)、applyFilters()、setFilter(key, v)、
setBase(ref)、part(name)、parts()`。部件可选的钩子：

| 钩子 | 说明 |
|---|---|
| `rowBadges / rowPrefix / rowActions / headingActions / foldMarks(row, i)` | 段头徽标、说明行、段头右侧操作按钮（标为已读、+ 批注、对比）、标题操作、折叠条标记 |
| `clicks: { selector: fn(el, ev) }`、`onClick(ev)` | 窗口内点击（按选择器分派） |
| `keys: { KeyJ: fn }` | 窗口单键（焦点窗口、无修饰键、非输入框时由壳分派） |
| `filters: [{ key, order, control, chip, test(row) }]` | 段落筛选：面板控件、标签条文字、判定 |
| `panel() → { order, html, bind(el) }` | 漏斗面板里的一节（批注显示、对比基准、改动段落显示对比……） |
| `load() / rendered() / afterFilter() / viewChanged() / resized() / destroy()` | 生命周期（`resized`：窗口尺寸变了，拖分隔条时只在松手后） |
| `notesChanged() / noteFocus(id, sticky)` | 批注部件发出：某段批注区重画、编辑框开合；悬停 / 点选的批注变了 |
| `provides: { name: api }` | 给其他部件用（如 `paraDiff`、`reading`）；`noteActions / noteClicks` 往批注卡片加按钮 |

同一文档开在多个窗口时，段落 DOM id 不加前缀（各窗口重复），所有查找限定在本窗口 `root` 内；批注与已读经 `review.js` 共享并广播，
各窗口同步重画。

#### 批注位置：旁注 / 段后（`doc-rail.js`）

- 设置在文档窗口漏斗面板的“批注位置”一节（分段控件“旁注 | 段后”），默认旁注；偏好 `notesPlace` 记在本浏览器，所有文档窗口共用
  （改了即时通知各窗口，壳内事件 `notesPlace`）。想要旁注但放不下时面板里注明“暂时显示在段后”。
- 旁注：`.doc-root.notes-side` 右侧让出 `--rail-gap`（36 px）+ `--rail-w`（300 px），整行（双栏时是中 | 英两栏之外）右侧是旁注栏，
  不插在两栏之间。卡片仍在各段的 `.notes` 里（回复、再改、接受、编辑、草稿、历史批注、筛选、“批注”列表跳转后闪一下都由批注部件照常处理），
  `.notes` 绝对定位到段落右侧，卡片按 CSS 变量 `--rail-y` 纵向定位。
- 排布：锚点是引文高亮第一行的顶端（无引文时是段首；新建编辑框锚在实时引文）。按锚点顺序依次下推，卡片之间 10 px，互不重叠；
  点选粘住的卡片若被推离锚点，则让它对齐锚点、前面的卡片向上让位（不越过窗口顶端，否则维持依次下推）。悬停不移动卡片，只加强连线。
- 连线：`.rail-lines` 是正文里的一层 SVG（在卡片之下、不接收指针）。每张卡片一根：从引文第一行末端（下沿）水平走到段落右缘外 6 px，
  再以三次曲线接到卡片左缘、卡片头一行的高度；无引文时从段落右缘起。平时是 24% 的正文色细线（深色模式同样按 `--text` 混色，看得清），
  焦点卡片（悬停或点选）的线为 1.5 px 强调色并画在最上层。
- 何时重排：卡片和连线都在滚动内容里，滚动时自然跟随、不重排。正文或卡片尺寸变化（ResizeObserver：公式排版、展开回复、追问框）、
  批注重画、换视图、窗口尺寸变化时，按帧（rAF）合并重排一次。拖窗间分隔条期间不重排、连线隐藏（与正文只按帧预览一致），
  松手后壳通知 `resized` 再排；版式（旁注或段后）在正文重画、换视图、`resized` 时同步定下，再恢复阅读位置，避免行宽变化带偏位置。
- 退回段后：只在桌面形态（手机、平板总是段后），且正文区内容宽（窗口宽减两侧内边距）≥ 正文最小宽度 + `--rail-w` + `--rail-gap`，
  正文最小宽度双栏为 2 × 28 em + 40 px、单语为 30 em（沿用旧侧栏阈值；默认字号 16.5 px 时双栏约需 1300 px、单语约 830 px 内容宽）。

### 4.3 插件在前端的位置

前端脚本都列在 `index.html` 里；属于插件的应用与文档扩展按 `<meta name="marglot-plugins">` 的清单决定是否启用（`Tiling.app` 的 `plugin`、
`Tiling.docExt` 的名字）。插件关闭时对应的应用不出现在启动器，扩展不加载，顶栏的胶囊与触屏入口隐藏。

| 插件 | 前端 |
|---|---|
| katex、figures、floats、sync-badges、diff-view、reading-progress | 文档扩展 `ext/*.js`：公式、PDF 插图懒加载、“PDF 中位于…”说明、同步徽标、改动徽标与段内对比 / 对比基准 / 改动筛选 / 批注改前改后、已读与读后对比 / 未读跳转 / 顶栏进度 |
| toc、rail、pdf-view、evidence-ui | 应用“目录”“批注”“PDF”“证据”（`apps/*.js`；PDF 与证据另带文档扩展：按句定位、`f`；主张标记、证据筛选、`e` / Shift+E、顶栏“证据 n”） |
| builds、pages、init-docs | 应用“文档管理”里的构建、页数、清单声明；顶栏页数胶囊 |
| drafts | 壳级服务 `drafts.js`（离线暂存、顶栏“待发送”） |
| 不属于插件 | 文档窗口（渲染、视图、引用开窗、文献提示、图表全屏、阅读位置）、批注部件 `doc-notes.js`、筛选 `doc-filter.js`、提交（`review-bar.js`）、轮询（`poll.js`）、遥控（`remote.js`、`sentence.js`）、设置、快捷键帮助、触屏（`touch.js`） |

第三方插件的前端脚本由后端 `ctx.add_script` 登记，服务端放在壳的脚本之后（§8），在里面调用 `Tiling.app` / `Tiling.docExt` 注册（见 `PLUGINS.md`）。

### 4.4 PDF 阅读器（`apps/pdf.js`、`pdf-view.css`）

参照 macOS 预览 / Skim / Zathura 的克制做法：**控件全在标题栏一行**（`host.tools`，与文档窗口一样），窗口里只有页面。
标题只写“PDF”（论文名在顶栏，不重复）。

```
● PDF  ☰  英文 · 正文 ▾  [5]/13 ············ 适合宽度 ▾  ⌕  ⇅  ⊙
```

| 控件 | 说明 |
|---|---|
| ☰ 目录 | 侧栏开关：PDF 书签目录（宽窗口在左侧占 240 px，窄窗口盖在页面上，点条目后收起） |
| 文档下拉 `.pdf-file` | 中 / 英 × 已登记文档，只列构建出 PDF 的组合（单语言时不写语言）；悬停提示文件名、页数、构建时间 |
| 页码 | 小输入框 + “/总页数”；Enter 跳页，Esc 还原 |
| 缩放下拉 `.pdf-zoom` | 适合宽度 / 适合页面 / 自动 / 50–200%；按比例缩放后标签显示当前百分比 |
| ⌕ 搜索 | 点了（或 ⌘ / Ctrl + F，指针或焦点在本窗口时）才在页面右上角浮出搜索条：计数、上一处 / 下一处、×；Esc 收起并清掉高亮 |
| ⇅ 同步滚动 | 与焦点文档窗口两向跟随；不是同一文档或没有 SyncTeX 时禁用并在提示里说明（按句定位不受此开关影响，见下） |
| ⊙ 更多 | 菜单：文件信息（文件名 · 页数 · 构建时间 · 无 SyncTeX）、重新读取 PDF、在新标签页打开原 PDF；点外面或 Esc 关闭（图标与窗口的“⋯”区分） |

- **窄窗口**（容器查询）：≤ 560 px 标题让位、目录改为覆盖层；≤ 440 px 缩放下拉收起（仍可用键盘与手势缩放）；≤ 340 px 同步按钮收起。
  文档下拉与页码始终保留。手机上标题隐藏，按钮 34 px、输入框 16 px（iOS 不放大页面）。
- **缩放**：Ctrl / ⌘ + 滚轮与触控板捏合、触屏双指（`.pdf-scroll` 设 `touch-action: pan-x pan-y`，不缩放整页）都以指针 / 两指中点为不动点
  （pdf.js `updateScale` 的 `origin` 是相对滚动容器 offsetParent 的坐标）；连续小幅缩放从累计目标比例算，避免 pdf.js 取 0.01 后卡住。
  预设缩放在窗口尺寸变化时重新适配；切换缩放保持当前阅读位置。
- **单键**（焦点窗口、非输入框，经 `keys`）：j / k、↓ / ↑ 滚动 60 px；空格 / Shift + 空格、PageDown / PageUp 翻一屏；+ / - 缩放、0 适合宽度；
  g 聚焦页码框，Shift + G / End 末页，Home 首页。
- **渲染**：pdf.js `PDFViewer` 只渲染可见页附近，画布按 `devicePixelRatio` 出图；页面白纸、深色下也保持白底，四周留出窄边。
  载入时阅读区中央显示“正在载入…”，没有 PDF / 读取失败也在那里说明。同一文件的新版本（重新读取、文档窗口重新载入时收到 `reload`）留在原滚动位置。
  按块编辑保存后的自动编译（`ext/block-edit.js` 轮询 `/blocks/compile`）经壳事件 `compile`（`{pid, doc, state: building|done|failed}`）通知 PDF 窗口，右下角 `.pdf-build` 显示“编译中… / 已更新 / 编译失败：看日志”（`done` 3 秒后隐去）；成功后 `reloadDoc` 触发 `reload`，PDF 窗口按文件版本（mtime-size）换上新版。

#### 按句定位（PDF ⇄ 审阅栏）

在 PDF 上点正文里的一句，文档窗口（中英双栏）滚到这一句所在的段落，并把这一句和另一种语言里对应的那一句一起短暂高亮；反过来在文档窗口里点一句，
阅读器跳到 PDF 上的这一句并高亮。

- **触发**：⌘ / Ctrl + 单击（⌥ / Alt + 单击同样可用）；触屏上长按 PDF 文字（手指不动 500 ms）。
  普通单击、拖选、双击选词与 PDF 链接（含 ⌘ / Ctrl + 单击链接在新标签页打开）都照旧，带 Shift 的组合留给窗口管理。
  选 ⌘ / Ctrl 而不只用 ⌥ / Alt：默认 mainMod 是 Alt，Alt + 按住拖动会拖窗口（§5.4），Linux 桌面也常把 Alt + 单击拿去移窗口；
  LaTeX Workshop 等编辑器的 SyncTeX 反查也是 Ctrl + 单击。Mac 上 Ctrl + 单击是右键菜单，用 ⌘。
  触屏上长按 PDF 不弹系统菜单、不选字（`.textLayer` 设 `user-select: none`），PDF 里的选字只在桌面上用。
- **句子定位**（用已有的 `/pdf/{lang}/sync` 段落映射，接口不变）：取点中的那个词起、文字层里往后约 30 个字符（归一化：去空白、连字符断行、
  引号统一），先在这一页附近各段该语言的格子里比对（长片段比对不上再缩短到 20、12 个字符，多段都比对上时取 SyncTeX 位置离点击处最近的一段），
  落在哪一句就是哪一句；比对不上时按 SyncTeX 的分栏带找段，只标整段。分句（`sentences()`）：`。！？；` 与后接空白的 `.!?;` 处断开，
  公式内与 e.g.、Fig. 等常见缩写不断。SyncTeX 只到行（且行号落在段内哪句不可靠），只用来找段与限定比对范围。
  文档 → PDF 反方向同理：在该段所在页附近比对句子的首尾文字片段，高亮其间的文字块。触屏上文档一侧用段落操作条的“PDF 定位”（段落级）。
- **对应句**：后端没有句子级对齐，前端现算（`sentence.js` 的 `alignSentence`，Gale–Church 式）：同一段两种语言各自分句，按句长（去空白的字符数）
  做单调对齐，每组 1–1、1–2 或 2–1 句，代价是组内句长比偏离全段句长比的对数，非 1–1 另加 0.4。译文常把一句拆成两句或用分号并句，
  只按句序对应时实测一篇约 70 段的稿件，近半数段句数不同；对齐后 391 句里 383 句对得上，句数相同的段 95% 与按句序一致。
  点中的句子所在组在另一侧是一句就标一句、是两句就标两句；分不成这样的组或这一组句长比偏离全段一倍以上时，另一侧只标整段（不硬配）。
  单语视图里另一种语言的格子是隐藏的：照样在隐藏的格子里比对，高亮只画在看得见的一侧。
- **SyncTeX 段落映射的修正**（后端 `synctex.para_positions`，接口不变）：标题写在段落标记之后（`%%¶ p` 下一行是 `\subsubsection{…}`，
  标题行的键为 `h:<级>:p`）时，原先整段正文的记录都归到标题名下，段 p 在映射里缺失（实测一篇稿件近半数段缺失），同步滚动与按句定位都只能落到标题。
  现在这样的标题只占它自己那一行，其后的正文仍归段 p（修正后只有题名段不在映射里）。
- **文档窗口**：焦点文档窗口（§5.3）显示的就是这份 PDF 的文档时用它；否则用本工作区里开着这篇文档的窗口，没有就在旁边新开（`env.showDoc` +
  `env.whenDoc`，载入好再定位）。手机上 PDF 在底部面板里时先收起面板，把文档窗口换到前面。换了窗口时等窗口动画结束（`SETTLE_MS`）再定位：动画结束时尺寸变了的文档窗口会按记住的阅读位置复位一次。
  定位时先排好该段的公式（平时进入视口附近才排版，会改换行）再量矩形；滚动只做一次，让两种语言的高亮都落在窗口中部（放不下时以点中的一句为准），远于两屏直接跳过去，不平滑滚动（否则到了高亮已淡出）。
  长按松手时浏览器可能补发的那一次单击被吞掉（手机上会点到面板收起后露出的文档）。PDF 没有 SyncTeX 时提示不能定位。
- **效果**：强调色淡底（`color-mix(accent, --soft × 1.5)`，浅色约 18%、深色约 27%），按行画成覆盖层挂在该段 `.row` 上（跳过去后上方公式、插图排好版高度变了也跟着段落走），不改正文 DOM；
  对不上句子的整段只画一圈 1.5 px 的细描边。150 ms 淡入、停留、约 1.8 s 后淡出移除（`FLASH_MS`），减少动态效果时不做淡入淡出。
  PDF 上的高亮是固定浅蓝（页面始终白底）乘色叠加，同样 1.8 s。

## 5. 渲染（`wm-view.js`）与外观

### 5.1 结构

```
body
  header#wbar          顶栏（waybar 式）：工作区 1–9 指示（有窗口的实心点，当前高亮）· 论文切换 · 启动器 · 设置 · 帮助
  main#desk            工作区容器
    section.ws[data-ws="1"]   每个工作区一层（只有当前与动画中的那层显示）
      div.win[data-id]        窗口：标题栏 .win-head（标题、副标题、应用控件、窗口按钮）+ 内容 .win-body + 8 个缩放命中区 .win-edge
      div.split[data-path]    分隔条（平铺内部结点各一条）
```

- 每次状态变化调用 `WmView.render(state)`：按 `WmCore.layout` 算矩形，给窗口设 `left/top/width/height`；
  浮动窗 z 序取数组顺序，全屏窗盖满工作区区域。窗口 DOM 一旦创建就不重建（内容与滚动位置保留），只改位置与类。
- 窗口在未访问过的工作区里不实例化（懒创建），切过去时才创建应用。

### 5.2 动画（FLIP）

- 移动 / 改尺寸：先把窗口放到新矩形（一次重排），再用 `transform: translate + scale` 从旧矩形过渡回原位，
  内容只重排一次，不在动画中逐帧重排长文档。曲线 `--wm-ease` 取 Hyprland 默认 `bezier(.05, .9, .1, 1.05)`（快起、略过冲），
  时长 `--wm-dur` 300 ms（与 `wm-view.js` 的 `ANIM_MS` 一致；尺寸变了的窗口在动画结束后收到 `resized()`）。
- 开窗：从 0.92 倍、透明淡入（同一曲线，略过冲）；关窗：缩到 0.92 倍淡出后移除。手机 / 平板换到另一个窗口：淡入上移 8 px（`win-show`）。
- 切工作区：新旧两层横向滑动（编号大的在右，两层间留 16 px），动画期间 `will-change: transform`。
- `prefers-reduced-motion: reduce` 时全部瞬时完成（含面板不滑入）。

### 5.3 外观

- 窗间隙内 8 px、外 10 px（`wm-view.js` 的 `GAP_IN / GAP_OUT`），圆角 `--wm-r`（10 px），所有窗口同一条 1 px `--sep-strong` 描边。
  焦点信号刻意做小（彩色描边太抢眼）：焦点窗口标题前一个 6 px `--accent` 小圆点；非焦点窗口盖一层很轻的
  `--wm-dim` 遮罩（浅色 4%、深色 10%），焦点切换时淡入淡出。标题栏与内容各自按内圆角裁切。
- 桌面底色 `--desk`；窗口底色 `--bg`；标题栏 28 px，次要色文字，可作为浮动窗拖动把手。
- 配色全部取 `tokens.css` 的 token（含暗色两处覆盖）。
- “跟随焦点”：目录、PDF、证据等配套应用与顶栏的进度、待处理跳转、页数跟随**当前工作区最近获得焦点的文档窗口**
  （`env.focusedDoc()`，焦点变化时广播 `focus`）。

### 5.4 鼠标操作（全部窗口管理功能不按键盘也能用鼠标完成，不依赖 mainMod+鼠标）

- **标题栏**（每个窗口，30 px）：标题（应用 / 论文名）、副标题（打开的目标，如 `→ fig:concept`）、应用控件（文档切换、中 / 双 / 英）；
  右侧按钮：左右切开新开、上下切开新开（点后弹启动器，新窗口按该方向切分本窗口）、浮动 / 取消浮动、全屏 / 还原、
  移到工作区（下拉 1–9）、关闭。双击标题栏切换全屏。
- **标题栏右键菜单**：上述全部操作，另加“切换分割方向”。
- **拖标题栏**（移动超过 4 px 才算拖动，单击 / 双击照常）：
  - 平铺窗：指针下的另一个平铺窗显示停靠预览——按指针在目标里的位置取上 / 下 / 左 / 右半区，中间 40% × 40% 为交换（整窗预览）；
    松手即停靠（`dockWindow`）或交换；松手处没有窗口（窗间缝、拖出工作区）则变为浮动窗放在松手处（`floatWindow`）。
  - 浮动窗：跟手移动。
  - 拖到顶栏工作区编号上松手：移到该工作区（编号高亮提示）；别的论文的工作区编号显示“不可放”，松手不移动（§2.3）。
- **浮动窗缩放**：拖四边与四角（8 个命中区）。
- **分隔条**：拖动时每帧按最新比例重排窗口（不加动画、不保存，屏外的正文行与 PDF 页不参与重排，PDF 先按宽度比例缩放显示），松手才改 `ratio` 并保存一次、通知变过尺寸的窗口；双击恢复 0.5。
- **顶栏工作区栏**：1–9 点击切换，右上角小数字为该工作区窗口数（有窗口或已绑论文的，悬停时换成 ×，点它关闭整个工作区，§2.3）；“+”打开启动器；启动器是可点选的面板（点条目平铺打开，
  Shift+点击浮动打开），键盘只是附加。
- mainMod+左键在窗口任意处等同拖标题栏；mainMod+右键拖动缩放浮动窗（此时屏蔽右键菜单）。
- 点窗口任意处获得焦点。

## 6. 持久化

- `localStorage['paper-review:tiling']` = `WmCore.serialize(state)`（读写都 try/catch，失败当没有）。
- 窗口状态由应用 `serialize()` 给出；文档窗口为 `{ pid, doc, view, anchor: { id, offset } }`。
- 保存时机：每次结构操作后立即；滚动、视图变化经 `host.save()` 防抖 400 ms。
- 首次打开（无记录）：工作区 1 绑定默认论文（`serve --paper`），左边“目录”（约 28% 宽）、右边“正文”，焦点在正文；
  论文新占一个空工作区时同样如此（插件 toc 未启用时只开正文）。手机只显示焦点窗口，即正文；平板两格为左目录、右正文（比例沿用平板偏好）。
- URL：`?paper=`（论文编号或目录名）打开到绑定该论文的工作区，没有则占第一个空工作区（§2.3）；`&doc=`（旧写法 `&supp=1` 即 `doc=supp`）
  在那里打开该文档，`#锚点`（段落 `p-<编号>`、标签 `L-zh-… / L-en-…`）跳到目标；已开着这篇文档的窗口就用它。

## 7. 触屏：手机与平板

### 7.1 形态

壳按视口分三种形态（`Tiling.mode`，body 上 `wm-desk / wm-tablet / wm-phone`，后两者另有 `wm-touch`），转屏、拉宽窗口时即时切换：

| 形态 | 判定 | 版面 |
|---|---|---|
| 平板 `tablet` | 触屏、视口宽 600–1500 px、屏幕两边都 ≥ 600 px（不看视口高度：键盘弹出不换版式） | 最多两格 |
| 手机 `phone` | 其余 ≤ 900 px 的视口（含窄的桌面浏览器窗口） | 单窗占满 |
| 桌面 `desk` | 其余 | dwindle 平铺（§5） |

平板判定要求触屏，所以窄的桌面窗口不会被当成平板；要求屏幕两边都 ≥ 600 px，所以横放的手机（如 932 × 430）不算；
不看视口高度，因为 Android 的 `interactive-widget=resizes-content` 在键盘弹出时会把视口压矮。`content.css` 的平板媒体查询与 `shell.js` 的 `TABLET_Q` 写同一个条件。

同一份 `WmState`，三种形态只是画法不同（`wm-view.js` 的 `planDesk / planTablet / planPhone`），换形态不改布局记录。
没显示的窗口也放在合理的矩形里（`visibility: hidden`，保留滚动位置），切过去不重排。

- **手机**：只显示当前工作区的焦点窗口（全屏窗优先），占满顶栏与底部栏之间（无间隙、无圆角、无描边）；标题栏只留文档切换、中 / 双 / 英与筛选。PDF 窗口同样隐藏标题、只留阅读器控件（§4.4）。
  不拖动、不浮动；窗口管理走底部栏。
- **平板**：显示焦点窗口与上一个获得焦点的窗口两格（横屏左右、竖屏上下）；默认各半，拖中间的缝在 25%–75% 间调整、双击恢复一半，比例存在 `paper-review:tabletRatio`，不进布局树；两格按树上的先后排，换焦点不换位置；
  第三个窗口获得焦点时顶替较早的那格。不拖动停靠、不浮动（标题栏没有“浮动”按钮）；全屏照常（一格）。这样平板上
  “文档 + PDF / 目录 / 证据 / 引用目标”并排读，又不会切出一堆过窄的格子。

### 7.2 底部栏与窗口面板（手机、平板）

- 底部栏 `#mbar`（手机 52 px、平板 60 px，加 `--safe-bottom`）：窗口与工作区（右上角是当前工作区编号）· 目录（插件 toc）·
  阅读进度与未读上 / 下（顶栏的 `#unread-group` 搬过来，回到桌面时放回）· 启动器。点按目标 ≥ 44 px。
- 窗口与工作区面板 `#m-sheet`：本工作区窗口（轻点切换，× 或左滑超过 96 px 关闭），下面是 1–9 工作区（3 × 3，写论文简称与窗口数，轻点切换；有窗口或已绑论文的格子右上角常显 ×，关闭整个工作区并给撤销提示，§2.3）。
- 手机顶栏只留论文选择、待发送草稿、提交、设置（工作区编号、启动器、帮助、待处理、页数、证据胶囊收起）；向下读时顶栏与底部栏一起收起
  （`body.header-away`，正文区随之变高），向上滚、读到窗口底部、轻点段落、切窗口时回来；程序滚动（切视图、跳转、操作条）后 0.7 s 内不收起，
  写批注时不收起。

### 7.3 底部面板（手机）

- 从窗口里打开的窗口（`openBeside`：点引用、PDF、证据徽标、目录按钮……；`showApp` 带发起窗口）不占满屏，而是从底部滑出（`.win.sheet`，
  高 78 dvh，PDF 88 dvh，贴键盘上沿），**焦点留在原窗口**（PDF 同步、目录跟随都对着它）。面板顶端：“在新窗口打开”（成为焦点窗口、占满屏）与收起 ×。
- 收起：面板专门开的窗口关掉；借来显示的已有窗口（如已开着的证据窗口）回到后面。点遮罩、下拉面板、点目录条目（已跳转）、
  从面板里跳到文档（`showDoc`）都会收起。同时只有一个面板，新的顶替旧的。
- 面板状态不入 `WmState`（换形态时面板里的窗口留作普通窗口）。

### 7.4 段落操作条、批注编辑框、手势、键盘

- 轻点段落（正文、段头、媒体；链接、按钮、批注区、引文高亮、文献编号、表格、图除外）选中并浮出操作条 `#pbar`，再点一次取消；
  选中段滚出窗口、窗口切走时取消。按钮：批注、标为已读 / 取消已读、对比（段头操作 `.row-actions` 的**代理**：点了就点原按钮，行为与桌面完全一致）、
  看英文 / 看中文（`.row.peek`）、PDF 定位（插件 pdf-view）。触屏上段头操作按钮本身收起。
- 批注编辑框是贴底的面板（平板居中 680 px），头部是“取消 / 标题 / 保存”，`bottom: var(--kb)`；打开时不滚动页面、聚焦不滚动；操作条打开它前把该段放到窗口顶部。
- 面板（窗口面板、底部面板、编辑框）按住顶部或内容在顶端时下拉超过 1/4 或快速下滑即关闭（编辑框有未保存内容先确认）。
- 键盘：`visualViewport` 算出被挡住的高度写进 `--kb`、可视高度写进 `--vvh`；viewport 带 `interactive-widget=resizes-content`。
- 正文上左右滑切换中 / 双 / 英（设置“触屏”里可关）；屏幕两侧 24 px 内起手、表格 / 公式 / 编辑框里、有选区时不触发；单语文档不切。
- 触屏上文献引用轻点弹出（没有悬停）；轻点图、表全屏查看，可双指缩放（`zoom.js`）。手机首次打开（没记过视图）默认中文单语。
- 安全区：顶栏 `padding-top: var(--safe-top)`（收起时只上移到安全区为止），底部栏、面板、编辑框底部加 `--safe-bottom`，左右加 `--safe-left/right`。

### 7.5 窄窗口（桌面，容器查询）

窗口是容器（`container: win / inline-size`）。窗宽 ≤ 560 px：标题栏的窗口按钮收进“⋯”（打开窗口菜单），副标题让位，正文左右留白收窄；
≤ 380 px：文档窗口的标题（论文名）让位、分段控件收紧。正文双栏在内容宽 ≤ 720 px 时中英上下堆叠（`.win-body` 容器）。

### 7.6 字号与点按尺寸

- 正文：桌面 `--fs` 16.5 px，手机 17 px（行高 1.78 / 1.56），平板 19 px（中文版心 39 字封顶）；小 / 大档各在此基础上调。
  在 35 cm 处平板 19 px 与手机 17 px（30 cm）、桌面 16.5 px（60 cm）的视角相当或略大。
- 触屏上点按目标 ≥ 44 px（平板的批注计数、“历史批注”用负外边距撑开点按区，不改行高）；段落编号在触屏上不是链接（轻点段落头即选中这一段）。
- iOS 不放大页面：触屏上 `input / textarea / select` 字号 ≥ 16 px。

## 8. 服务端与页面

- `GET /` 读 `static/index.html`，填入名称（`{{APP_TITLE}}` 等）、插件清单 `{{PLUGIN_NAMES}}` 与插件资源：
  早期样式（KaTeX）在 `tokens.css` 之前，插件样式在 `content.css` 之后、`shell.css` 之前，早期脚本（KaTeX）在壳之前，
  插件脚本在壳的全部脚本之后（第三方插件在那里调用 `Tiling.app` / `Tiling.docExt`）。内置插件的前端都在 `index.html` 里直接列出。
- API 与页面无关；页面只经 `/api/…` 取数据。

## 9. 视觉 token

### 9.1 颜色

| token | 浅色 | 深色 | 用途 |
|---|---|---|---|
| `--bg` | `#ffffff` | `#161618` | 阅读底色（正文区） |
| `--desk` | `#f7f7f8` | `#131315` | 工作区底色：窗口之间的间隙、顶栏 |
| `--desk-muted` | `#636367` | `#98989d` | 顶栏上的次要文字，对比度不低于白底上的 `--muted` |
| `--chrome` | 白 82%（触屏 90%） | `rgb(28 28 30 / .8)`（触屏 .9） | 半透明材质（配合 `backdrop-filter`） |
| `--chrome-solid` | `#f9f9fb` | `#1c1c1e` | 手机顶栏、触屏底部栏的实底 |
| `--surface` | `#ffffff` | `#232325` | 浮起的面：弹层、对话框、底部面板 |
| `--fill-1/2/3` | 灰 6% / 11% / 18% | 白 5% / 8.5% / 14% | 分组列表底、分段控件轨道、段下批注底、悬停 |
| `--text` / `--text-2` | `#1d1d1f` / `#424245` | `#e8e8ed` / `#c7c7cc` | 正文 / 引文、次要正文 |
| `--muted` / `--faint` | `#6e6e73` / `#a1a1a6` | `#98989d` / `#6e6e73` | 标签与元信息 / 段落编号、占位 |
| `--sep` / `--sep-strong` | 12% / 22% 灰 | 白 9% / 16% | 细分隔线 |
| `--accent` | `#0071e3` | `#0a84ff` | 唯一强调色：主要按钮、当前位置、未读 |
| `--accent-soft` / `--accent-wash` | accent 10% / 5% | 18% / 8% | 选中底、筛选标签 / 手机选中段落的底 |
| `--link` | `#0066cc` | `#3d9bff` | 正文内链接、引用编号 |

语义色分两套：**文字用** `--orange #b25000`、`--purple #8944ab`、`--green #248a3d`、`--red #d70015`、`--gray`（深色用系统深色值），
只在状态名本身（如批注卡片的“待处理”）和出错（页数超限）时着色；**圆点用** `--dot-orange #ff9500`、`--dot-purple #af52de`、
`--dot-green #34c759`、`--dot-red #ff3b30`、`--dot-gray`（系统色，6 px 小圆点更清楚）。

柔和底色用 `color-mix(in srgb, <语义色> var(--soft), transparent)` 现场生成（浅色 12%、深色 18%），不另设 token。
差异着色：`--ins-fg/--ins-bg`（蓝）、`--del-fg/--del-bg`（红）。`\devnum` 待定数字：`--yellow-bg` + `--yellow-line`。

### 9.2 字体与字号

- 界面：`--ui`（-apple-system、SF Pro、PingFang SC、Noto Sans CJK……）。标题与界面同用无衬线体，字重 600。
- 正文默认衬线（设置里可切无衬线）：中文 `--zh-serif`（Source Han Serif / Noto Serif CJK / Songti SC 回退链照旧），
  英文 `--en-serif`（`ui-serif` 即 Safari 的 New York、Charter、Georgia）。不打包字体，离线只用系统字体。
- 等宽：`--mono`（段落编号、提交号）。
- 界面字号阶梯（px）：11、12、13、14、15、17。段落编号 11；徽标、元信息、目录计数 12；批注正文 14（手机 15）；
  按钮 13（手机 15）；面板 / 对话框标题 17。
- 正文：桌面 `--fs` 16.5 px（小 15、大 18.5），中文行高 1.8、英文 1.6；**手机 17 px**（小 16、大 19），行高 1.78 / 1.56。
- 版心：单语中文每行约 44 字、英文约 95 字符（标准档）；窄档英文约 72 字符。双栏一行约 32 字。
- 节号：单独的罗马 / 阿拉伯数字加句点（“I.”，否则无衬线体的 I 像一条竖线），`III-A` 保持原样；目录里小节只写“A.”。
- iOS 不放大页面：手机上所有 `input / textarea / select` 字号 ≥ 16 px（包括叠在标签上的透明下拉框）。

### 9.3 状态的颜色与形状

| 状态 | 形状 | 颜色 |
|---|---|---|
| 未读段 | 段落头左侧页边 7 px 圆点 + 编号变蓝；目录右侧蓝色数字 | accent |
| 本轮修改 / 新增 / 删除 | 段落头徽标（圆点 + 次要色文字） | dot-purple / dot-purple / dot-red |
| 英文过期、检查告警 | 徽标 `.badge.sync.warn`、`.badge.chk` | dot-orange（手机中文视图隐藏） |
| 英文缺失 / 中文缺失 | 徽标 `.badge.sync.bad` | dot-red |
| 已同步 | 徽标 `.badge.sync.ok.synced`（设置可关） | dot-green |
| 读后有改动 | 徽标 `.read-mark`（只在这种情况显示；有对比服务时是按钮，区分“读后有改动 · 本轮 / 之前轮次”，悬停加底色、虚下划线，点开读时 → 现在的差异，与本轮对比同一位置、同一样式；之前轮次改动段在段头与手机操作条也提供“对比”入口；顶栏进度旁 `#stale-next`“N 段读后有改动”逐段跳转（`i`）并展开差异，差异说明行末“重新标为已读”） | dot-green |
| 批注 待处理 / 已处理 / 不采纳 / 已接受 | 卡片头圆点 + 着色状态名 | orange / green / gray / gray |
| 页数紧张 / 超限 | 顶栏页数前的圆点；超限时文字变红 | dot-orange / dot-red |
| 引文高亮 | 浅底 + 2 px 下划线；编辑中的引文 orange；被筛掉的历史批注为淡色点线 | accent |
| 手机选中的段落 | 段落底 `--accent-wash`，四周外扩 10 px 圆角 | accent |

徽标统一写法：`<span class="badge <状态类>">文字</span>`，6 px 圆点由 `.badge::before` 生成，颜色取
`var(--badge-dot, var(--badge-c))`。新的状态只需定义 `.badge.<类> { --badge-c: var(--green); --badge-dot: var(--dot-green); }`；
只设 `--badge-c` 也能用（圆点退回文字色）。徽标文字默认是次要色，**不要**把整段文字染成状态色。

### 9.4 间距、圆角、阴影

- 间距按 4 的倍数：`--s-1` 4、`--s-2` 8、`--s-3` 12、`--s-4` 16、`--s-5` 20、`--s-6` 24、`--s-8` 32；
  双栏栏距 `--col-gap` 40（≤ 1100 px 时 24）。
- 圆角：`--r-xs` 4（行内标记）、`--r-sm` 6（小控件）、`--r-md` 8（按钮、输入框）、`--r-lg` 12（卡片、弹层、分组列表）、
  `--r-xl` 14（对话框、底部面板顶角）、`--r-pill` 999。
- 阴影：`--shadow-1` 小浮层、`--shadow-2` 弹层 / 操作条 / 提示、`--shadow-3` 对话框与底部面板。深色下加重并加 0.5 px 亮描边。
- 分隔线 0.5 px，颜色 `--sep`；分组列表行间用 `inset 0 .5px 0 var(--sep)`，不画外框。

### 9.5 控件

- 按钮三级：主要 `.primary` / `.btn.primary`（实心 accent）；次要 `.btn`（`--fill-2` 底）；文字 `.link`、`.btn.ghost`。
  顶栏 28 px、行内小号 24 px；手机上提交按钮改为浅色填充胶囊（`--accent-soft` 底 + accent 字，一轮只点一次，不该最醒目）。
- 图标按钮 `.ib`：28×28（触屏底部栏 44×44），图标 16–22 px、线宽 1.5 的线性 SVG（内嵌，不引外部资源），必须有 `aria-label`。
- 分段控件 `.seg`：`--fill-2` 轨道 + 选中项白色浮起块（深色为 `--fill-3`）。
- 切换器 `.picker`：标签 + 小箭头，透明原生 `<select class="picker-native">` 铺满其上，点击即系统选择器（iPhone 上是滚轮）。
- 设置是**分组列表**：`.group` 里一行一个 `.set-row`（标签在左、控件在右，最小 40 px，手机 44 px），复选框画成 iOS 开关
  （38×22，手机 51×31，打开为 `--dot-green`）。动作按钮放 `.btn-row`，不要借用分段控件的样式。
- 焦点：`:focus-visible` 一律 3 px 柔和外圈 `--focus-ring`；对话框打开时焦点落在标题上（`tabindex="-1"`），不出现焦点框。

### 9.6 材质与动效

- 顶栏画在工作区底色上（`--desk`），不用毛玻璃与分隔线；浮起的段落操作条用 `--surface` 加 `backdrop-filter`。
- 动效短而轻：`--dur-1` 150 ms（悬停、颜色）、`--dur-2` 200 ms（弹层、顶栏与底部栏收起）、`--dur-3` 250 ms（底部面板、提示）；
  缓动 `--ease: cubic-bezier(.2, .8, .2, 1)`。窗口动画另用 `--wm-ease` / `--wm-dur`（§5.2）。
- `prefers-reduced-motion: reduce` 时关闭全部过渡与动画。

## 10. 遥控（`remote.js`，服务端 `marglot/remote.py`）

窗口、工作区、跳转与高亮只存在浏览器里。遥控让命令行 `marglot ui …`（因而 MCP 工具 `ui_*`）也能做界面上最常用的几件事：
AI 代理改完一处稿件，可以把用户已打开的页面跳到那一句并高亮中英两侧，或开一个 PDF 窗口对照。

**通道**：服务端 → 页面用 SSE（`GET /api/ui/events?client=<编号>&mode=<形态>`），浏览器断线自动重连（服务重启后页面自己连回来）；
页面 → 服务端用普通写接口（带 `X-Paper-Review` 头）。不用轮询：指令要秒级送达，而 20 s 的稿件轮询（`poll.js`）只管“有没有更新”。

```
marglot ui goto …  ──POST /api/ui/command {client?, action, args, timeout}──▶  服务（marglot/remote.py）
                                                                                │ SSE data: {id, action, args}
                                                                                ▼
                    ◀──── {client, result} 或 404 / 422 / 504 ────   页面（remote.js）执行 ──POST /api/ui/ack {id, ok, result | error}
```

- **页面编号**：每次载入新生成（`p` + 6 位），壳启动完（壳内事件 `ready`）才连接。连接存在即“已连接”，断开即撤销登记；同一编号重连时新连接顶替旧的。
- **最近活跃**：键盘、鼠标、滚轮、可见性变化时报告 `active`，切工作区、换形态时只报告状态（`POST /api/ui/clients/<编号>`，最多每秒一次）；
  服务端以收到报告的时刻记最近活跃（不用页面的时钟，不同设备的时钟不必一致）。`ui clients` 按最近活跃排序列出编号、最近活跃时间、当前工作区与论文、形态、是否可见。
- **路由**：不给 `--client` 时发给最近活跃的页面；没有页面连接时 404“没有已连接的页面”；给了不存在的编号时 404 并列出已连接的。
- **应答**：页面执行完回 `ack`；服务端等 `timeout`（默认 5 秒）秒，超时 504（晚到的应答丢弃）；页面执行失败（没有这个段落、窗口不是文档窗口……）时 422，带页面给的原因。
- **白名单**：服务端只接受 `ACTIONS` 里的指令（其余 400），页面也只按同一张表执行（`Object.hasOwn(ACTIONS, action)`），参数都是数据，不执行任意代码。

| 指令 | 页面做什么 | 返回 |
|---|---|---|
| `layout` | — | `client`、`mode`、`active`、`focus`、`apps`（可开的应用名）、`workspaces: [{ n, paper, focus, fullscreen, tree, windows: [{ id, app, floating, …应用状态 }] }]`（文档窗口的状态为 `pid、doc、view、base、anchor`） |
| `open { app, paper?, doc?, lang?, workspace? }` | 与启动器相同：在焦点窗口处 dwindle 切开（`Tiling.open`）。文档窗口可以开多个（`lang` 为单语视图）；别的应用每个工作区一个，已开着就聚焦（`env.showApp`，PDF 的 `lang` / `doc` 是它的语言与文档）。给了 `workspace`，或论文不是当前工作区的论文时，先切到该工作区（不弹启动器） | `window`、`workspace` |
| `goto { paper, doc, para, sentence? \| quote?, lang?, pdf? }` | `env.showDoc` 找到或开出文档窗口，载入并等窗口动画结束后，找段落里的那一句（`sentence` 为 `lang` 一侧从 1 数的第 N 句；`quote` 为含这段文字的那一句，不给 `lang` 时先中文后英文；都不给时整段），与 PDF 按句定位相同地高亮这一句与对应句并滚到窗口中部（`Sentence.highlight`）；`pdf` 时经文档窗口部件提供的 `pdfLocate` 让 PDF 窗口也跳过去 | `window`、`para`、`highlight: { zh, en }`（两边高亮的文字，整段为 null） |
| `workspace { n, paper? }` | 切到工作区 n，给了论文时绑定；工作区还空着时按首次打开的版面（左目录、右正文）开窗；放着别的论文的窗口时报错 | `workspace`、`paper` |
| `focus { window }` | 聚焦窗口，在别的工作区时先切过去 | `window`、`workspace` |
| `close { window }` | 关窗 | `closed` |
| `close-workspace { n }` | `Tiling.closeWorkspace(n)`：关整个工作区（窗口与论文绑定），页面上同样给撤销提示；有未保存的源码修改时页面先确认，取消则 `closed` 为 0 | `workspace`、`closed`（关掉的窗口数） |
| `view { window, view }` | 文档窗口的视图 `zh` / `both` / `en`（同标题栏“中 / 双 / 英”，保持阅读位置；单语文档不换） | `window`、`view` |

只做这几种：窗口的停靠、浮动、调比例等留给键盘和鼠标。壳为遥控只加了很少的接口：`Tiling.showWorkspace(n, pid, layout)`、`Tiling.closeWorkspace(n)`、`env.showApp` 返回窗口编号、
文档窗口实例的 `setView`；文档窗口里的句子高亮由 `sentence.js` 提供，PDF 阅读器与遥控共用。
