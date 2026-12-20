# 插件作者指南

[插件 SDK v1](./sdk) 提供可直接运行的模板、开发者目录、版本约定和自动验收命令。

这一页讲怎么给 Marglot 写第三方插件：后端插件挂路由、命令、钩子和事件，前端插件往页面里加筛选、快捷键和界面。

**官方插件即示范。** Marglot 的 27 个官方插件（`marglot/ext/`）与第三方插件使用完全同一套 `Plugin` 接口、钩子、事件、服务与前端注册方式，没有私有特权。写新插件时，建议按形态先看这三个结构清晰的官方范例（完整可运行的独立打包示例另见 `examples/marglot-hello/`）：

- **纯前端文档扩展** — `word-count`（后端声明见 `marglot/ext/ui.py`，前端见 `static/shell/ext/word-count.js`）：最小的前端扩展写法，通过 `Tiling.docExt` 接入阅读窗口，无需后端路由。
- **纯后端事件插件** — `round-events`（`marglot/ext/round_events.py`）：不到 45 行，演示如何订阅核心事件 `round.submitted` 并声明 `write:` 目录权限。
- **全栈功能插件** — `style-memory`（`marglot/ext/style_memory/` 与 `static/shell/apps/style-memory.js`）：完整示范 HTTP 路由、CLI / MCP 子命令、`mcp.instructions` 与 `cli.receipt` 钩子、以及独立平铺窗口应用 `Tiling.app`。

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
| `display_name` | 可选的中文短名，显示在设置列表中。省略时使用 `name`。未加载的第三方插件先显示入口标识 |
| `category` | 可选的功能分类字符串，用于在设置页“第三方”分区与 `marglot plugins` 中归组。第三方插件可省略（缺省归“其他”），也可填入自定义分类名或复用官方分类（如“写作质量”“阅读与导航”） |
| `requires` | 依赖的插件名。被启用插件的依赖没有启用时，服务启动即报错，不会隐式拉起 |
| `default` | 是否属于官方基础插件。**第三方插件一律写 `False`**（第三方插件的层级统一为 `extension`） |
| `capabilities` | 声明会写哪里、执行哪些外部命令；`exec:` 开头的项会被强制执行，见[外部命令](#run-tool)。声明了 `write:` 或 `exec:` 的第三方插件在网页应用前会触发汇总确认 |
| `essential` | 必须启用：在 `disable` 里关掉它时启动报错，访问守卫链的第一个守卫也只能来自这类插件。只有官方插件可以声明，经 entry points 加载的插件声明了会被拒绝 |
| `setup(ctx)` | 只做登记，不做 I/O |

> “官方（`official`）”与“第三方（`third-party`）”**不由字段声明，而由来源决定**：只有登记在 `marglot.builtin.BUILTIN` 中的内置实例是官方插件，经 entry points 加载的插件一律为 `third-party`，不能自称官方。

核心不按名字认插件：后端核心模块与前端壳的公共脚本只经钩子、事件与服务调用插件，唯一按名字列出内置插件的地方是组合根 `marglot/builtin.py`。`tests/test_boundaries.py` 检查核心不导入 `marglot.ext`、插件之间不互相导入、插件不导入核心的私有符号。

## 分发与启用

在插件包的 `pyproject.toml` 里声明 entry point，组名为 `marglot.plugins`，名字必须等于 `Plugin.name`：

```toml
[project.entry-points."marglot.plugins"]
hello = "marglot_hello:PLUGIN"
```

安装后可从设置 → 插件开启，也可以在主配置里指定。打开列表只读取发行包简介，用户选择开启时会导入模块来读取依赖和权限，确认后才登记路由。热切换会重建宿主，`setup` 应能在新宿主上重复登记。

```toml
[plugins]
enable = ["hello"]

[plugins.hello]
greeting = "你好"      # 插件里经 ctx.config 读取
```

打开列表不会导入插件模块。Marglot 不扫描目录，也不按配置里的字符串动态 import。试一下示例：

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
| `ctx.add_command(name, add_parser, run, order=70, mcp=True, *, group="", actions=None)` | 命令行子命令。`add_parser(subparsers, add_common)`；`run(cfg, paper, args) -> int`。`order` 决定在帮助里的位置。它自动也是 MCP 工具（见[命令行与 MCP](../guide/mcp)），插件不用写任何 MCP 代码；输出 JSON 最便于代理使用。只有长驻、交互式的命令才传 `mcp=False` |
| `ctx.add_serve_args(fn)` | 给 `serve` 加参数 |
| `ctx.add_script(path, early=False)`、`ctx.add_style(path, early=False)` | 前端资源，只允许 `static/` 下的 `.js` / `.css`。脚本放在壳的脚本之后、样式放在正文样式与壳样式之间；`early=True` 放在最前（用于第三方库，如 KaTeX） |
| `ctx.add_hook(name, fn)` | 核心钩子，见下表 |
| `ctx.on(event, fn)` | 订阅事件：核心事件 `round.submitted`，或已启用插件命名空间下的 `<插件>.<事件>`。处理器出错只记入 `/api/plugins` 的 `errors`，不影响请求 |
| `ctx.provide(key, value)`、`ctx.service(plugin, key)` | 插件之间提供与取用服务。取用前必须在 `requires` 里声明对方 |
| `ctx.run_tool(argv, timeout=…)` | 执行外部命令，见[外部命令](#run-tool) |
| `ctx.allow_tools(names)` | 把用户在本插件配置命名空间里写的命令加进白名单，只对当前这次启动有效 |

命令行先读 `--config`（子命令前后都可以写，也接受 `--config=…`），叠加网页或 CLI 保存的开关后构建解析器。内置插件的命令在插件未启用时仍会出现在帮助里（插件开关不改变帮助文本），执行时报“未启用”；第三方插件的子命令仅在实际启用后可用。

## 钩子

`one` 表示至多一个提供者，`many` 表示按插件依赖顺序依次调用。

| 钩子 | 签名 | 用途 |
|---|---|---|
| `doc.source` (one) | `(pipe, provider \| None, lang) -> env` | 文档源 |
| `doc.render` (one) | `(pipe, env, lang, assets, base=False) -> Rendered` | 渲染。合同见 `marglot/model.py`：`items`（`Item` 列表）、`title`、`aux_info`、`stats()`、`bib_tables(lang)`、`classify(zh, en) -> (kind, wide)`、`differ`（`same`、`whole`、`html`）；源环境须有 `files` 与 `warnings` |
| `doc.assets` (one) | `(pipe, envs) -> assets \| None` | 渲染前准备图片等资源；插件跨构建的状态放在 `pipe.ext[<插件名>]` |
| `doc.sync` (many，第一个非 None 生效) | `(pipe) -> {check, per_id, global, header}` 或 `None` | 逐段同步状态；`SYNC.json` 不是自己认的版本（lang-sync 使用 v2）或跳过检查时返回 `None`，保证同一文档只有一个同步插件生效 |
| `doc.base` (one) | `(pipe) -> {name, commit, note, error, rendered}` | 对比基准；`pipe.render_at(provider)` 用同一组插件渲染另一个版本 |
| `doc.rows` (many) | `(pipe, rows, item_of) -> (rows, warnings)` | 行变换 |
| `doc.finish` (many) | `(pipe, envs, payload) -> None` | 给 `/document` 响应补字段 |
| `doc.signature` (many) | `(paper, repo, state_dir, ext) -> [str]` | 页面版本指纹的附加部分（如图片源文件的修改时间） |
| `cli.receipt` (many) | `(command, paper, args, round_info) -> dict` | 默认导出路径和重建回执的附加字段。`nextSteps` 按加载顺序追加，其他字段用独立名称。重建的 `round_info` 为 None |
| `doc.rebuilt` (many) | `(state, built, args) -> {fields, lines}` | `rebuild` 将 fields 存到 `cache.report` 指向的 JSON 文件，文字模式附加 lines |
| `doc.status` (many) | `(paper, doc, state_dir, parsed) -> dict` | 文档清单每项的附加字段 |
| `doc.compile` (one) | `(paper, doc, state_dir) -> dict` | 编译 |
| `document.payload` (many) | `(paper, doc, store, payload) -> dict` | `/document` 响应的附加字段 |
| `round.sync_tag` (many，第一个非 None 生效) | `(paper) -> str \| None` | 提交一轮时记下的同步点 |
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

页面是平铺窗口壳（设计见仓库里的 `static/DESIGN.md`），无构建步骤。服务端把已启用的插件名写进 `<meta name="marglot-plugins">`，
插件的脚本（`ctx.add_script`）放在壳的全部脚本之后加载，在里面注册两种东西：

```js
// 应用：开在窗口里，出现在启动器；plugin 未启用时不注册
window.Tiling.app('hello', {
  label: '你好',
  plugin: 'hello',
  launchItems: (env) => [{ hint: '示例', state: {}, single: true }],
  create(host) {                         // 每个窗口一次；host.body 是内容容器，host.env 是共享服务
    host.body.innerHTML = '<div class="app-pane">…</div>';
    return { serialize: () => ({}), keys: { KeyX: () => {} } };
  },
});

// 文档扩展：名字即插件名，插件未启用时不加载。无状态的直接给钩子，各阅读窗口共用：
window.Tiling.docExt('hello', {
  rowBadges: (row, view) => '<span class="badge">…</span>',   // 段头徽标；另有 rowPrefix、rowActions、foldMarks、math
});
// 需要窗口状态时写成部件：attach(win) 每个阅读窗口调用一次，返回的对象就是这个窗口里的扩展
window.Tiling.docExt('hello-x', {
  attach(win) {
    return {
      rowActions: (row) => '<button class="btn ghost act-x" type="button">…</button>',
      clicks: { '.act-x': (el, ev) => {} },
      filters: [{ key: 'x', order: 60, control: { type: 'check', label: '有英文' },
                  chip: () => '有英文', test: (row) => !!row.en }],
      keys: { KeyX: () => {} },          // 窗口单键：焦点窗口、无修饰键、不在输入框里
    };
  },
});
```

应用接口（`host`、`serialize / open / resized / focused / keys / destroy`）、文档扩展与窗口部件的全部钩子
（`rowBadges / rowPrefix / rowActions / headingActions / foldMarks`、`clicks`、`keys`、`filters`（段落筛选）、`displayOptions`（本窗显示）、生命周期、`provides`）
与共享服务 `env`（`api`、`prefs`、`review(pid)`、`on / emit`、`focusedDoc`、`showDoc`、`showApp`、`toast`、`tooltip` 等）见
`static/DESIGN.md` 第 4 节。同一钩子按插件顺序（服务端的依赖顺序）调用。

阅读窗口的文档扩展通过 `displayOptions() → { order, html, bind(el) }` 把控件放进 ⋯ 下节的“显示”组，绑定事件时只查找传入的 `el`。隐藏段落的条件交给 `filters`，由“筛选”组统一处理标签和清除。其他应用用 `menuItems()` 提供本窗命令和配置，见 `static/DESIGN.md` 第 5.4 节。

插件状态存在 localStorage 时，键名用 `paper-review:plugin:<名字>:<键>`（`env.prefs` 已带 `paper-review:` 前缀）。

后端用 `ctx.add_script("static/hello.js")` 登记脚本；服务端只为已启用的插件把脚本和样式注入页面。

## 数据与安全约定

- 只写自己声明过的目录。核心只写批注库和 `paper-session/review/`；稿件源文件、构建产物和 Git 工作区对所有插件只读。
- 插件自己的持久化 schema 名要带插件名，形如 `marglot.<插件>.<对象>.v1`。已有的 `paper_review.*` 不改名。
- 插件不能另开端口，也不能放宽 CSP。
- 插件之间不互相导入私有符号，只导入核心公开模块：`marglot.plugins`、`marglot.store`、`marglot.config`、`marglot.tools`。

## 让命令加入 MCP 领域

在 `setup(ctx)` 中登记，完整示例见 `examples/marglot-hello`。第三方插件需在本机安装并启用。

```python
from marglot.plugins import McpAction
from marglot.output import compact, emit, next_step

def run(cfg, paper, args):
    step = next_step("hello", action="help", topic="greet")
    return emit(compact({"text": paper.name, "nextSteps": [step]}) + "\n")

ctx.add_command("hello", add_parser, run, group="hello", actions={
    "greet": McpAction("greet(paper)", "只读问候", {"paper": "demo"})})
ctx.add_mcp_instructions("用 hello.greet 测试问候。")
```

改为 `group="paper"` 即可加入已有领域，记得同步调整 next_step 和指引。动作不可重名或占用 help，同组同名参数类型须一致。
`McpAction` 可用 `path` 元组指定子路径，`choice` 指定位置 action 值，`fields` 限定适用 dest，`required` 补充必填。
未标注时用顶层命令作组，子路径用连字符连接，位置 action 沿用 choices，单叶动作名 run。长驻命令传 `mcp=False`。
用 `action="help",topic="greet"` 取动作帮助。导航只指向已启用的只读动作或帮助。

列表先返回目录或分页摘要，用 `read_step` 引导按 ID 读取详情。将含末尾换行的整份结果一次交给 `emit`，用 `hint` 写明如何缩小范围或从哪里读取已生成的文件。终端、管道与 MCP 超过 32 KiB 时整份拒发，返回 3（原失败码优先）。仅直接重定向到普通文件时免字节上限。内部批处理请调用 Python 函数或读文件。插件权限与外部命令用 `plugins --id NAME` 核对。

每插件静态指引合计最多 256 UTF-8 字节。动态内容另用 `ctx.add_hook("mcp.instructions", fn)`，
`fn(cfg, paper)` 返回带作用域的原文，无内容返回空串。paper 为 None 时只取全局，给 PaperConfig 时只取该篇。
握手先取全局，指定论文或只有一篇时再调用论文钩子。`ctx.options` 在 MCP 宿主中提供显式指定的 `mcp_paper`（未指定为 None）和 `state_root`。例如 `style-memory` 仅在对应的那次调用合并提醒，省略 `--paper` 时只列全局。条目按顺序最多注入 8 条，余项提示用 `style show` 查全。批注索引不附倾向。

导出插件在写完文件后调用 `args.receipt("export", paper, args, payload["round_info"])` 征集回执字段。`style-memory` 只给整轮待处理导出附上 `writingStyle`，重建只附读取导航。`GET /api/papers/{pid}/style` 读取两层，POST 写单个动作，`GET /api/papers/{pid}/style/sources` 按轮或编号读批注素材。网页的解锁不注册 CLI 与 MCP 动作。

用 `scripts/mcp_initial_cost.py` 测握手总量，
`breakdown(box)` 按启用顺序计各插件净增量。
