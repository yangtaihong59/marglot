# 更新日志

## 2026-12-10

- **界面遥控**：新增命令 `ui clients|layout|open|goto|workspace|focus|close|view`（也是 MCP 工具 `ui_*`），经运行中的服务把白名单指令推给已打开的页面（SSE），页面执行完应答：读布局、开窗、跳到段落或其中一句并高亮中英对应句（可同时让 PDF 跳过去）、切工作区、聚焦 / 关闭窗口、切视图。默认发给最近活跃的页面。见[命令行与 MCP](./guide/mcp#ui)。
- 新增命令 `reads list|mark|unmark`（也是 MCP 工具）：在命令行里查看与设置已读，与网页“标为已读”同一份记录。
- **PDF 下载**：PDF 窗口标题栏加下载按钮，把当前显示的 PDF 存为“论文-文档-语言.pdf”（服务端 `download=1` 时以附件返回）。
- **窗间分隔条**：细线居中于两窗之间的缝；拖动时只按帧预览，松手再保存布局与重排，拖动不再卡顿。

## 2026-12-09

- **平铺窗口界面**：页面改为 Hyprland 式平铺窗口的阅读台。正文、补充材料、PDF、目录、批注、证据、文档管理、设置都是开在窗口里的“应用”（启动器 `mainMod+Enter`）；新窗口按 dwindle 把焦点窗口一分为二，点交叉引用在旁边新开窗口看目标；窗口可用键盘或鼠标停靠、交换、浮动、全屏、移到工作区 1–9，布局按浏览器记住。每个工作区放一篇论文，批注、已读、提交按论文分开。手机上焦点窗口占满屏、引用与配套应用从底部滑出；平板最多两格并排。设计见 `static/DESIGN.md`。
- 旧界面（卡片布局、批注侧栏、目录栏、底部工具栏）与它的前端插件写法 `Marglot.plugin` 一并删除；前端插件改用 `Tiling.app` / `Tiling.docExt`（见[插件作者指南](./plugins/authoring#前端插件)）。内置插件 `mobile-dock`、`shortcuts-help` 删除（触屏界面与快捷键帮助属于壳）。后端 API 不变。
- 链接 `?paper=…&doc=…#锚点` 打开到该论文的工作区与文档并跳到目标。
- 首次打开（没有布局记录）时默认左边“目录”、右边正文，焦点在正文；手机只显示正文，平板两格为左目录、右正文。
- PDF 阅读器控件收进标题栏一行，补键盘、指针与双指缩放；⌘/Ctrl + 单击 PDF 上的一句，文档窗口里中英对应句同时高亮。
- 焦点窗口改为标题前的小圆点；之前轮次的读后对比与本轮对比同一位置、同一样式；`/static` 响应加 `Cache-Control: no-cache`。
- 修复：中文稿 `\emph{…}` 前多出“#”（宏体里的嵌套定义被当成顶层定义）。

## 2026-12-07

- **命令行与 MCP 皆可**（新设计原则）：网页能做的事，命令行和 MCP 都能做。新增 `python -m marglot mcp`（stdio MCP 服务）：工具清单由命令行注册表自动生成，插件登记的命令自动同时是 MCP 工具，见[命令行与 MCP](./guide/mcp)。
- 新增命令 `note list|show|add|edit|delete|accept|followup` 与 `round list|submit`，补齐网页上的批注与轮次操作；新增 `plugins`（同 `GET /api/plugins`）；`list` 加 `--json`。

## 2026-12-02

- **PDF 阅读器**（`pdf-view` 第 2 版）：逐页 PNG 换成本地打包的 pdf.js 阅读器，文字可选中、搜索、缩放、目录与链接，可看已登记的全部文档；SyncTeX 同步滚动与 ⌥/Alt + 单击按句互相定位。去掉 pdftoppm 逐页图与 `pdf-pages/` 缓存。
- **PDF 抽屉**（内置插件 `pdf-view`，默认启用）：在页面里看当前文档中 / 英文的构建产物 PDF（正文与补充材料），显示页数与构建时间；逐页转 PNG 懒加载，桌面、手机与 iPad 上都能完整翻页，另可打开原 PDF。顶栏“PDF”、设置 → PDF 或 `f` 键打开，默认收起。

## 插件化（2026-11-29）

Marglot 的功能改成了插件，核心只管注册、生命周期、事件与数据契约。分七步完成：

- **插件加载核心**：`marglot.plugins.Plugin` 与 `PluginHost`，内置插件显式列出；证据核实与提交事件率先改为插件。
- **外围功能插件**：构建状态（`builds`）、页数（`pages`）、导出与回复（`export-md`）、文档清单生成（`init-docs`）。
- **外部命令边界**：所有外部命令只经 `marglot/tools.py`（插件里用 `ctx.run_tool`）执行，按插件声明的白名单放行，`GET /api/plugins` 可查调用记录。
- **文档流水线钩子**：源 → 渲染 → 同步 → 基准 → 组装 → 收尾；LaTeX、KaTeX、浮动体、中英同步、对比、图片都改为内置插件。中英同步脚本随包分发。
- **前端插件**：目录、阅读进度、批注侧栏、离线草稿、手机底栏改为前端插件，界面插进 `<template data-slot>` 插槽。
- **存储与访问守卫**：批注库（`store-sqlite`）与回环访问控制（`access-loopback`）成为必须启用的基座插件。
- **第三方插件**：经 entry points 组 `marglot.plugins` 分发，只在 `[plugins] enable` 里点名才加载；附示例 `examples/marglot-hello/` 与[插件作者指南](./plugins/authoring)。
- **核心不按名字认插件**：后端核心与前端 `app.js`、`plugins.js` 只经钩子、插槽、事件与服务调用插件，内置插件实现收进 `marglot/ext/<插件>/`，唯一按名字列出插件的是 `marglot/builtin.py`；批注侧栏（`rail`）、快捷键说明（`shortcuts-help`）、同步徽标（`sync-badges`）、改动对比界面（`diff-view`）拆成前端插件；新增插槽 `para-head`、`pbar`、`settings-section`、`settings-head`、`settings-view`、`drawer`，钩子 `doc.figures` 改名 `doc.assets`，新增 `doc.signature`、`doc.rebuilt` 与 `Plugin.essential`；`tests/test_boundaries.py` 检查依赖边界。
- **公开版默认集合**：默认关闭 `builds`、`zh-en-sync`、`sync-badges`、`evidence`、`evidence-ui`、`round-events`，需要时在配置里打开，见[升级说明](./guide/upgrade#plugins)。

## 2026-11-29

- 更名为 Marglot（原 paper-review），中文名“朱批”。命令改为 `python -m marglot`，旧命令 `python -m paper_review` 打印提示后转发；环境变量前缀改为 `MARGLOT_`（旧前缀 `PAPER_REVIEW_` 仍接受）。批注库、轮次快照、`paper-review.toml` 等已有数据保持原名，无需迁移。

## 2026-11（第三次同步）

- **多篇论文与多个文档**：一个服务管理多篇论文（显式登记 + 自动发现），每篇论文可有正文、补充材料、cover letter、审稿回复等多个 LaTeX 文档；`paper-review.toml` 声明文档清单，`init-docs` 生成；批注、已读按文档分开，轮次按论文；可选按声明的命令编译并显示构建状态。
- **界面第二版**：重做视觉与设计 tokens（见 `static/DESIGN.md`）；一行顶栏、分组设置面板；论文名即切换器。
- **手机与平板专门版式**：手机底部工具栏、段落操作条、底部抽屉、左右滑动切换语言、安全区；8–11 英寸平板竖屏单栏、横屏常驻目录。
- **阅读**：跳到上一段 / 下一段未读，进度不计缺失段；突出未读段；快捷键功能补上可见按钮；压缩引用组悬停列出全部文献；正文各类块统一左右边界。
- 图表按段落逻辑位置显示（显式 `after=` 锚点、段号前缀、首次引用），可切回源码位置。
- “和上一轮对比”以上一轮提交时的稿件快照为基准，并标出只在一种语言里删除的段。
- 新增 `PAPER_REVIEW_ALLOWED_HOSTS`（现为 `MARGLOT_ALLOWED_HOSTS`），可放行私网反代的主机名。
- 新增可选的证据与双重核实：结构化主张与证据、AI 签名 + 作者确认、内容哈希 v2（英文引文变化只作提示）、证据总览、每处引用生成主张骨架、按 `.bib` 补全文献信息、共享文献笔记。
- 批注库新增 `doc` 列与轮次快照列，旧库首次打开时自动迁移并留备份。

## 2026-11-23

- 轮次筛选、提交页、对话串（接受 / 再改）、单侧折叠、页数与同步标记、离线草稿与幂等去重。

## 2026-11-17

- 首次发布。
