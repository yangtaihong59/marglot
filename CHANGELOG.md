# 更新记录

## 2026-12-07（命令行与 MCP、PDF 阅读器、卡片布局等）

- **命令行与 MCP 皆可**（新设计原则，与“万物皆插件”并列）：网页能做的事，命令行和 MCP 都能做。新增 `python -m marglot mcp`（stdio MCP 服务，不依赖 MCP SDK）：工具清单由命令行注册表自动生成（参数定义 → 输入格式），调用即运行对应命令并返回标准输出；插件登记的命令自动同时是 MCP 工具，`serve` 等长驻命令不暴露。客户端配置见文档站“命令行与 MCP”。
- 新增命令 `note list|show|add|edit|delete|accept|followup`、`round list|submit`（与网页“提交”共用同一实现）、`plugins`；`list` 加 `--json`。
- **PDF 阅读器**（新内置插件 `pdf-view`，内置插件共 25 个）：本地 pdf.js（Apache-2.0，`static/vendor/pdfjs/`），文字可选中、搜索、缩放、目录与链接；SyncTeX 同步滚动与 ⌥/Alt + 单击按句互相定位。PDF 插图在页面里按显示宽度矢量渲染，不再需要 `pdftoppm` 生成预览。
- **卡片式布局**：目录、正文、批注侧栏与面板是浮动卡片，卡片之间的缝可拖动调宽，卡片可关闭，版心在卡片内居中。
- **目录**：按一种语言的标题序列建，双栏下配对的另一语言标题作副标题，标出中英结构不同；上下翻导航按页面上的文中顺序走。
- **跨文档引用**：支持 xr / xr-hyper 的 `\externaldocument`；子目录里的附件文档可登记并跨文档跳转；指向单语文档时跳到它有的语言。
- **对比**：“读后有改动”可点，显示标为已读时 → 现在的差异，之前轮次的改动也有对比入口；对比视图里表格按行对齐、在单元格内做差分。
- **渲染**：可配置表格环境别名，复杂宏降级渲染；`subequations` 按透明环境渲染。
- **回复署名**：`reply --by`（或配置 `reply_by`）记录回复者，网页显示“<署名> 回复”。
- **证据**：锚点与签名哈希忽略引用编号和交叉引用编号（`hash_v = 3`）；旧 v2 签名仍有效，`evidence migrate` 可登记迁移。

## 2026-11-29（插件化与文档站）

- **万物皆插件**：核心只管论文与文档注册、段落模型与中英对齐、批注存储协议、HTTP 与事件总线、插件加载；访问控制、SQLite 批注库、LaTeX 解析与渲染、KaTeX、图片、浮动体、中英同步、对比、构建、页数、导出、证据、提交事件，以及目录、批注侧栏、阅读进度、离线草稿、手机底栏、快捷键说明、同步徽标、改动对比界面，共 24 个内置插件，实现在 `marglot/ext/<插件>/`，唯一的名单是 `marglot/builtin.py`。核心不按名字认插件，`tests/test_boundaries.py` 检查依赖边界。
- **文档流水线钩子**：`doc.source` → `doc.assets` → `doc.render` → `doc.sync` → `doc.base` → 组装 → `doc.rows` → `doc.finish`，另有 `doc.signature`、`doc.rebuilt`、`doc.status`、`doc.compile`、`document.payload`、`round.sync_tag`、`store.open`、`http.guard`；`GET /api/plugins` 列出全部插件、启用状态、钩子、命令和外部命令声明。
- **前端插件**：`Marglot.plugin()` 注册，界面插进 `<template data-slot>` 插槽（`para-head`、`pbar`、`settings-section`、`settings-head`、`settings-view`、`drawer` 等）。
- **外部命令边界**：插件不直接用 `subprocess`，一律经 `ctx.run_tool` 按声明的白名单执行，参数列表、不经 shell、必须给超时。
- **第三方插件**：经 entry points 组 `marglot.plugins` 分发，只在 `[plugins] enable` 里点名才加载；示例见 `examples/marglot-hello/`，作者指南见 `PLUGINS.md`。
- **公开版默认集合**：默认关闭 `builds`、`zh-en-sync`、`sync-badges`、`evidence`、`evidence-ui`、`round-events`。需要编译按钮、中英同步徽标、证据核实或提交事件时，在 `config.toml` 的 `[plugins] enable` 里点名。
- 中英同步脚本随包分发，从 `scripts/zh_en_sync.py` 移到 `marglot/ext/zh_en_sync/zh_en_sync.py`。
- **文档站**：VitePress 文档站 <https://yangtaihong59.github.io/marglot/>（源码在 `docs/`，`pnpm docs:build` 构建，GitHub Actions 部署到 Pages）。

## 2026-11-29

- 更名为 Marglot（原 paper-review），中文名“朱批”。命令改为 `python -m marglot`，旧命令 `python -m paper_review` 打印提示后转发；环境变量前缀改为 `MARGLOT_`（旧前缀 `PAPER_REVIEW_` 仍接受）。批注库、轮次快照、`paper-review.toml` 等已有数据保持原名，无需迁移。

## 2026-11（第三次同步）

- 多篇论文与多个文档：一个服务管理多篇论文（显式登记 + 自动发现），每篇论文可有正文、补充材料、cover letter、审稿回复等多个 LaTeX 文档；`paper-review.toml` 声明文档清单，`init-docs` 生成；批注、已读按文档分开，轮次按论文；可选按声明的命令编译并显示构建状态。
- 界面第二版：重做视觉与设计 tokens（见 `static/DESIGN.md`）；一行顶栏、分组设置面板；论文名即切换器。
- 手机与平板专门版式：手机底部工具栏、段落操作条、底部抽屉、左右滑动切换语言、安全区；8–11 英寸平板竖屏单栏、横屏常驻目录。
- 阅读：跳到上一段 / 下一段未读，进度不计缺失段；突出未读段；快捷键功能补可见按钮；压缩引用组悬停列出全部文献；正文各类块统一左右边界。
- 图表按段落逻辑位置显示（显式 `after=` 锚点、段号前缀、首次引用），可切回源码位置。
- “和上一轮对比”以上一轮提交时的稿件快照为基准，并标出只在一种语言里删除的段。
- 新增 `PAPER_REVIEW_ALLOWED_HOSTS`，可放行私网反代的主机名。
- 新增可选的证据与双重核实：结构化主张与证据、AI 签名 + 作者确认、内容哈希 v2（英文引文变化只作提示）、证据总览、每处引用生成主张骨架、按 `.bib` 补全文献信息、共享文献笔记。
- 批注库新增 `doc` 列与轮次快照列，旧库首次打开时自动迁移并留备份。

## 2026-11-23

- 轮次筛选、提交页、对话串（接受 / 再改）、单侧折叠、页数与同步标记、离线草稿与幂等去重。

## 2026-11-17

- 首次发布。
