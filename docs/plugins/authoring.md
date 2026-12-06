# 插件作者指南

这一页讲怎么给 Marglot 写插件：后端插件挂路由、命令、钩子和事件，前端插件往页面里加筛选、快捷键和界面。内置插件与第三方插件用的是同一套接口，读内置插件的源码（`marglot/ext/<插件>/`）是最好的参考；完整可运行的示例在 `examples/marglot-hello/`。

## 最小插件

```python
from marglot.plugins import Plugin, PluginContext

def setup(ctx: PluginContext) -> None:
    def routes(app, services):
        @app.get("/api/x-hello")
        def hello() -> dict:
            return {"greeting": ctx.config.get("greeting", "hello")}
    ctx.add_routes(routes)

PLUGIN = Plugin(name="hello", version="0.1", summary="示例", setup=setup, default=False)
```

`Plugin` 是一个冻结的数据类，字段如下：

| 字段 | 说明 |
|---|---|
| `name` | 须匹配 `^[a-z][a-z0-9-]{0,39}$`。它同时是配置命名空间（`[plugins.hello]`）和前端插件名 |
| `version`、`summary` | 版本与一句话说明，显示在 `/api/plugins` |
| `requires` | 依赖的插件名。被启用插件的依赖没有启用时，服务启动即报错，不会隐式拉起 |
| `default` | 配置里没提到它时是否启用。**第三方插件一律写 `False`** |
| `capabilities` | 声明会写哪里、执行哪些外部命令；`exec:` 开头的项会被强制执行，见[外部命令](#run-tool) |
| `essential` | 必须启用：在 `disable` 里关掉它时启动报错，访问守卫链的第一个守卫也只能来自这类插件。只有内置插件可以声明，经 entry points 加载的插件声明了会被拒绝 |
| `setup(ctx)` | 只做登记，不做 I/O |

核心不按名字认插件：后端核心模块与前端 `app.js`、`plugins.js` 只经钩子、插槽、事件与服务调用插件，唯一按名字列出内置插件的地方是组合根 `marglot/builtin.py`。`tests/test_boundaries.py` 检查核心不导入 `marglot.ext`、插件之间不互相导入、插件不导入核心的私有符号。

## 分发与启用

在插件包的 `pyproject.toml` 里声明 entry point，组名为 `marglot.plugins`，名字必须等于 `Plugin.name`：

```toml
[project.entry-points."marglot.plugins"]
hello = "marglot_hello:PLUGIN"
```

安装后，还要在配置里**点名**才会加载：

```toml
[plugins]
enable = ["hello"]

[plugins.hello]
greeting = "你好"      # 插件里经 ctx.config 读取
```

已安装但没点名的包不会被 import。Marglot 不扫描目录，也不按配置里的字符串动态 import。试一下示例：

```bash
python -m pip install -e examples/marglot-hello
# 在配置里 enable = ["hello"] 之后
python -m marglot hello --paper example
```

## 扩展点

`setup(ctx)` 里能调用的登记方法：

| 方法 | 作用 |
|---|---|
| `ctx.add_routes(register)` | `register(app, services)` 挂 FastAPI 路由。`services` 含 `registry`、`cfg`、`get_built`。路由自动经过访问守卫与 CSP |
| `ctx.options` | 宿主运行参数：`create_app(..., **options)` 的关键字参数，命令行 `serve` 上插件登记的参数也原样放在这里 |
| `ctx.add_command(name, add_parser, run, order=70, mcp=True)` | 命令行子命令。`add_parser(subparsers, add_common)`；`run(cfg, paper, args) -> int`。`order` 决定在帮助里的位置。它自动也是 MCP 工具（见[命令行与 MCP](../guide/mcp)），插件不用写任何 MCP 代码；输出 JSON 最便于代理使用。只有长驻、交互式的命令才传 `mcp=False` |
| `ctx.add_serve_args(fn)` | 给 `serve` 加参数 |
| `ctx.add_script(path, early=False)`、`ctx.add_style(path, early=False)` | 前端资源，只允许 `static/` 下的 `.js` / `.css`；`early=True` 放在核心脚本与样式之前（用于第三方库） |
| `ctx.add_hook(name, fn)` | 核心钩子，见下表 |
| `ctx.on(event, fn)` | 订阅事件：核心事件 `round.submitted`，或已启用插件命名空间下的 `<插件>.<事件>`。处理器出错只记入 `/api/plugins` 的 `errors`，不影响请求 |
| `ctx.provide(key, value)`、`ctx.service(plugin, key)` | 插件之间提供与取用服务。取用前必须在 `requires` 里声明对方 |
| `ctx.run_tool(argv, timeout=…)` | 执行外部命令，见[外部命令](#run-tool) |
| `ctx.allow_tools(names)` | 把用户在本插件配置命名空间里写的命令加进白名单，只对当前这次启动有效 |

命令行先读 `--config`（子命令前后都可以写，也接受 `--config=…`），再按那份配置构建解析器。内置插件的命令在插件未启用时仍会出现在帮助里（插件开关不改变帮助文本），执行时报“未启用”；第三方插件的子命令只在 `--config` 指向点名它的配置时可用。

## 钩子

`one` 表示至多一个提供者，`many` 表示按插件依赖顺序依次调用。

| 钩子 | 签名 | 用途 |
|---|---|---|
| `doc.source` (one) | `(pipe, provider \| None, lang) -> env` | 文档源 |
| `doc.render` (one) | `(pipe, env, lang, assets, base=False) -> Rendered` | 渲染。合同见 `marglot/model.py`：`items`（`Item` 列表）、`title`、`aux_info`、`stats()`、`bib_tables(lang)`、`classify(zh, en) -> (kind, wide)`、`differ`（`same`、`whole`、`html`）；源环境须有 `files` 与 `warnings` |
| `doc.assets` (one) | `(pipe, envs) -> assets \| None` | 渲染前准备图片等资源；插件跨构建的状态放在 `pipe.ext[<插件名>]` |
| `doc.sync` (one) | `(pipe) -> {check, per_id, global, header}` | 中英同步状态 |
| `doc.base` (one) | `(pipe) -> {name, commit, note, error, rendered}` | 对比基准；`pipe.render_at(provider)` 用同一组插件渲染另一个版本 |
| `doc.rows` (many) | `(pipe, rows, item_of) -> (rows, warnings)` | 行变换 |
| `doc.finish` (many) | `(pipe, envs, payload) -> None` | 给 `/document` 响应补字段 |
| `doc.signature` (many) | `(paper, repo, state_dir, ext) -> [str]` | 页面版本指纹的附加部分（如图片源文件的修改时间） |
| `doc.rebuilt` (many) | `(state, built, args) -> {fields, lines}` | 命令行 `rebuild` 的附加输出：`--json` 里的字段与文字行 |
| `doc.status` (many) | `(paper, doc, state_dir, parsed) -> dict` | 文档清单每项的附加字段 |
| `doc.compile` (one) | `(paper, doc, state_dir) -> dict` | 编译 |
| `document.payload` (many) | `(paper, doc, store, payload) -> dict` | `/document` 响应的附加字段 |
| `round.sync_tag` (one) | `(paper) -> str \| None` | 提交一轮时记下的同步点 |
| `store.open` (one) | `(paper, path) -> AnnotationStore` | 批注库后端，必须有一个提供者 |
| `http.guard` (many) | `(request) -> Response \| None` | 访问守卫。第一个守卫必须来自 essential 插件（内置的 `access-loopback`），别的守卫只能追加在它之后 |

### 文档流水线

`/document` 的数据由一条流水线生成，前四步都是钩子，核心只负责组装：

```text
源 doc.source → 渲染 doc.render（先经 doc.assets 准备图片等资源）→ 同步 doc.sync
  → 基准 doc.base → 组装（核心：按 %%¶ 对齐、改动标记、doc.rows 行变换、统计）→ 收尾 doc.finish
```

核心不解析 LaTeX，只认 `Rendered` 的合同。所以要支持另一种源格式，替换 `doc.source` 与 `doc.render` 的提供者即可，其余插件照常工作。

## 外部命令 {#run-tool}

插件里**不能直接 import `subprocess`**。外部命令一律经 `ctx.run_tool(argv, timeout=…, cwd=…)` 执行：

- 只允许 `capabilities` 里声明过的可执行文件，写法如 `exec:pdftotext、pdftoppm（说明）`；`python` 指当前解释器；
- 参数必须是列表，不经 shell，标准输入为空，必须给超时；
- 未声明的命令抛出 `marglot.tools.ToolDenied`（`OSError` 的子类）；
- 每次调用都被记录，`/api/plugins` 的 `tools.recent` 可以查看最近 30 次（含被拒绝的）。

需要让用户自己扩充白名单时（比如编译命令要用 `make`），读取本插件配置命名空间里的列表，再调用 `ctx.allow_tools(names)`。

## 前端插件

前端没有构建步骤，插件脚本直接全局注册：

```js
window.Marglot.plugin('hello', (ctx) => ({
  load({ pid, docId }) {},              // 文档载入（可返回 Promise）
  decorateRow(el, row) {},              // 每段渲染之后
  rowBadges: (row) => '<span class="badge">…</span>',   // 段头徽标（插槽 para-head）
  rowActions: (row) => '<button class="btn ghost act-x">…</button>',
  rowClicks: { '.act-x': (rowEl, target, ev) => {} },
  filters: [{ key, label, options, test(row, v), chip(v), order, reset(all) }],
  hotkeys: { x: () => {} },             // 不能覆盖核心快捷键
  keyHelp: [{ order: 75, keys: '<kbd>x</kbd>', text: '说明' }],
  slots: { 'filters-foot': '<button id="x">…</button>', pbar: { html: '…', order: 40 } },
  mount() {},                           // 插槽内容插入之后
  header(doc) {}, metaLines: (doc) => [html], docLoaded(doc) {},
  docItem: (d) => ({ badge, parts, extra, buttons }), docsFoot: (info) => html,
  actions: { act: { run({ did, item, button }), refresh: true } },
  provides: { mycap: { /* … */ } },     // 按能力名提供服务：别的插件 ctx.service('mycap')
  api: {},                              // 别的插件经 ctx.plugin(name) 取用（须声明 requires）
}), { requires: [] });
```

完整的钩子清单写在 `static/plugins.js` 开头：载入与渲染（`load`、`docLoaded`、`decorateRow`、`docRendered`、`rendered`、`rowOrder`、`rowsReordered`）、段头与段落（`rowBadges`、`rowActions`、`rowPrefix`、`foldMarks`、`rowClicks`、`noteActions`、`noteClicks`、`pbar`）、版式（`applyUi`、`layout`、`relayout`、`viewChanged`、`breakpoint`、`sheetsClose`、`sheetOpen`、`scrolled`、`filtered`、`countsChanged`、`cardsChanged`、`focusChanged`、`pin`、`hover`）、信息栏与文档面板（`header`、`metaLines`、`docItem`、`docsFoot`、`actions`）、单一提供者（`math`、`offline`）。同一钩子按插件顺序（服务端的依赖顺序）调用，插件里出错只记入错误表，不影响核心与别的插件。

- 后端用 `ctx.add_script("static/hello.js")` 登记脚本；服务端只为已启用的插件把脚本和样式注入页面。
- `ctx` 提供核心服务：`api`、`esc`、`toast`、`$`、`S`、`UI`、`prefs`、`setFilter`、`applyFilters`、`applyUi`、`relayout`、`setActive`、`marksFor`、`openSettings`、`closeSettings`、`selectPara`、`reorderRows`、`renderMath`、`setBase`、`countsChanged`、`keyHelp()`、`attachSheetDrag`、`mountDrawer` 等，以及 `on` / `emit`、`service(name)`。
- **插槽**（`<template data-slot="…">`，同一插槽按 `order` 排，默认 50）：`bar-status`、`bar-drafts`（顶栏胶囊）、`para-head`（段头徽标与操作区，经 `rowBadges` / `rowActions`）、`pbar`（手机段落操作条）、`settings-head`（设置标题栏）、`settings-view`（设置 → 视图）、`filters`、`filters-foot`、`jump-actions`、`settings-section`（设置末尾的整节）、`keys`（快捷键说明末尾，旧写法）、`dialogs`、`drawer`（抽屉挂载点，`ctx.mountDrawer(el)`）。插槽内容里也可以有插槽。
- 插件状态存在 localStorage 时，键名用 `paper-review:plugin:<名字>:<键>`。
- 纯后端插件对应的界面，在 `index.html` 里标 `data-plugin="<名字>"`，插件未启用时核心会把它隐藏；脚本里也可以用 `Marglot.enabled(name)` 判断。

## 数据与安全约定

- 只写自己声明过的目录。核心只写批注库和 `paper-session/review/`；稿件源文件、构建产物和 Git 工作区对所有插件只读。
- 插件自己的持久化 schema 名要带插件名，形如 `marglot.<插件>.<对象>.v1`。已有的 `paper_review.*` 不改名。
- 插件不能另开端口，也不能放宽 CSP。
- 插件之间不互相导入私有符号，只导入核心公开模块：`marglot.plugins`、`marglot.store`、`marglot.config`、`marglot.tools`。
