# Marglot 插件作者指南

Marglot 的核心只管论文与文档注册、段落模型与中英对齐、批注存储合同、HTTP 与事件总线、插件加载。其余功能，包括 LaTeX 解析、KaTeX、diff、同步、导出、构建、页数、证据、目录、批注列表、阅读进度和草稿，都是插件。内置插件与第三方插件用的是同一套接口。

**命令行与 MCP 皆可**：网页能做的事，命令行和 MCP 都能做。插件用 `ctx.add_command` 登记的命令行子命令自动也是 MCP 工具（`python -m marglot mcp`），插件作者不用写任何 MCP 代码。

核心不按名字认插件：后端核心模块与前端壳的公共脚本只经钩子、事件与服务调用插件；唯一按名字列出插件的是组合根 `marglot/builtin.py`。内置插件的实现在 `marglot/ext/<插件>/`。`tests/test_boundaries.py` 检查：核心不导入 `marglot.ext`、插件之间不互相导入、插件不导入核心的私有符号、核心文件里不出现插件名（例外逐条写明原因）。

## 1. 最小插件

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

- `name` 须匹配 `^[a-z][a-z0-9-]{0,39}$`。它同时用作 `config.toml` 的配置命名空间（`[plugins.hello]`）和前端插件名。
- `display_name` 是设置里显示的中文短名，例如“中英同步”。省略时显示 `name`。未加载的第三方插件先显示入口标识。
- `requires`：依赖的插件名。被启用插件的依赖如果没有启用，服务启动时直接报错，不会隐式拉起依赖。
- `default`：是否属于基础插件。可选插件由预设或 `enable` 决定。第三方插件一律写 `False`。
- `capabilities`：声明插件会写哪里、执行哪些外部命令。`exec:` 开头的项会被**强制执行**，见第 4 节。
- `essential`：必须启用（`disable` 时启动报错），访问守卫链的第一个守卫只能来自这类插件。只有内置插件可以声明；经 entry points 加载的插件声明了会被拒绝。
- `setup(ctx)` 只做登记，不做 I/O。

## 2. 分发与启用（entry points）

在插件包的 `pyproject.toml` 里声明：

```toml
[project.entry-points."marglot.plugins"]
hello = "marglot_hello:PLUGIN"
```

entry point 的名字必须等于 `Plugin.name`。安装后可从设置 → 插件开启，也可以在主配置里指定。打开列表只读取发行包简介，用户选择开启时会导入模块来读取依赖和权限，确认后才登记路由。热切换会重建宿主，`setup` 应能在新宿主上重复登记。

```toml
[plugins]
enable = ["hello"]
[plugins.hello]
greeting = "你好"
```

打开列表不会导入插件模块。Marglot 不扫描目录，也不按配置里的字符串动态 import。示例见 `examples/marglot-hello/`。

命令行先读 `--config`（子命令前后都可以写，也接受 `--config=…`），叠加网页或 CLI 保存的开关后构建解析器，第三方插件的子命令在实际启用后可用。显式给的配置读不到时直接报错。

## 3. 扩展点

| 登记方法 | 作用 |
|---|---|
| `ctx.add_routes(register)` | `register(app, services)` 挂 FastAPI 路由。`services`：`registry`、`cfg`、`get_built`。路由自动经过访问守卫与 CSP |
| `ctx.options` | 宿主运行参数：`create_app(..., **options)` 的关键字参数，命令行 `serve` 上插件登记的参数也原样放在这里 |
| `ctx.add_command(name, add_parser, run, order=70, mcp=True, *, group="", actions=None)` | 命令行子命令。`add_parser(subparsers, add_common)`；`run(cfg, paper, args) -> int`。它自动也是 MCP 工具：参数定义转成工具的输入格式，调用即运行该命令、返回标准输出；输出 JSON 最便于代理使用。只有长驻、交互式的命令才传 `mcp=False` |
| `ctx.add_serve_args(fn)` | 给 `serve` 加参数 |
| `ctx.add_script(path, early=False)` / `ctx.add_style(path, early=False)` | 前端资源，只允许 `static/**.js/.css`。脚本放在壳的脚本之后、样式放在正文样式与壳样式之间；`early=True` 放在最前（第三方库，如 KaTeX） |
| `ctx.add_hook(name, fn)` | 核心钩子，见下表 |
| `ctx.on(event, fn)` | 订阅事件：核心事件 `round.submitted`，或已启用插件命名空间下的 `<插件>.<事件>`。处理器出错只记入 `/api/plugins` 的 `errors`，不影响请求 |
| `ctx.provide(key, value)` / `ctx.service(plugin, key)` | 插件间服务。取用前必须在 `requires` 里声明对方 |
| `ctx.run_tool(argv, timeout=…)` | 执行外部命令（第 4 节） |
| `ctx.allow_tools(names)` | 把用户在本插件配置命名空间里写的命令加进白名单，只对当前宿主有效 |

核心钩子（`one` 表示至多一个提供者，`many` 表示按插件依赖顺序依次调用）：

| 钩子 | 签名 | 用途 |
|---|---|---|
| `doc.source` (one) | `(pipe, provider|None, lang) -> env` | 文档源 |
| `doc.render` (one) | `(pipe, env, lang, assets, base=False) -> Rendered` | 渲染。合同见 `marglot/model.py`：`items`（`Item` 列表）、`title`、`aux_info`、`stats()`、`bib_tables(lang)`、`classify(zh, en) -> (kind, wide)`、`differ`（`same`、`whole`、`html`）；源环境须有 `files` 与 `warnings` |
| `doc.assets` (one) | `(pipe, envs) -> assets|None` | 渲染前准备图片等资源；插件跨构建的状态放在 `pipe.ext[<插件名>]`（即 `PaperState.ext`） |
| `doc.sync` (many，第一个非 None 生效) | `(pipe) -> {check, per_id, global, header}` 或 `None` | 逐段同步状态；`SYNC.json` 不是自己认的版本（lang-sync 使用 v2）或跳过检查时返回 `None`，保证同一文档只有一个同步插件生效 |
| `doc.base` (one) | `(pipe) -> {name, commit, note, error, rendered}` | 对比基准；`pipe.render_at(provider)` 用同一组插件渲染另一个版本 |
| `doc.rows` (many) | `(pipe, rows, item_of) -> (rows, warnings)` | 行变换 |
| `doc.finish` (many) | `(pipe, envs, payload) -> None` | 给 `/document` 响应补字段（按插件顺序排在核心字段 `bib` 之后、`sync_global` 之前） |
| `lang.profile` (many) | `() -> {语言: 档案}` | 语言档案（字数口径、断句、分词、数字写法、术语匹配、引擎偏好等声明性字段，见 `ext/lang_profiles.py`）；核心合并后随 `/document` 的 `profiles` 下发 |
| `doc.signature` (many) | `(paper, repo, state_dir, ext) -> [str]` | 页面版本指纹的附加部分（如图片源文件的修改时间） |
| `cli.receipt` (many) | `(command, paper, args, round_info) -> dict` | 默认导出路径和重建回执的附加字段。`nextSteps` 按加载顺序追加，其他字段用独立名称。重建的 `round_info` 为 None |
| `doc.rebuilt` (many) | `(state, built, args) -> {fields, lines}` | `rebuild` 将 fields 存到 `cache.report` 指向的 JSON 文件，文字模式附加 lines |
| `doc.status` (many) | `(paper, doc, state_dir, parsed) -> dict` | 文档清单项的附加字段 |
| `doc.compile` (one) | `(paper, doc, state_dir) -> dict` | 编译 |
| `document.payload` (many) | `(paper, doc, store, payload) -> dict` | `/document` 的附加字段 |
| `round.sync_tag` (many，第一个非 None 生效) | `(paper) -> str|None` | 提交一轮时记下的同步点 |
| `store.open` (one) | `(paper, path) -> AnnotationStore` | 批注库后端，必须有一个提供者 |
| `http.guard` (many) | `(request) -> Response|None` | 访问守卫。第一个守卫必须来自 essential 插件（内置的 `access-loopback`）；别的守卫只能追加在它之后 |

## 4. 外部命令

插件里不能直接 import `subprocess`。外部命令一律经 `ctx.run_tool(argv, timeout=…, cwd=…)` 执行：

- 只允许 `capabilities` 里声明过的可执行文件，例如 `exec:pdftotext、pdftoppm（说明）`；`python` 指当前解释器；
- 参数必须是列表，不经 shell，`stdin` 为空，必须给超时；
- 未声明的命令会抛 `marglot.tools.ToolDenied`（它是 `OSError` 的子类）；
- 每次调用都记录下来，`/api/plugins` 的 `tools.recent` 可以查看。

## 5. 前端插件

页面是平铺窗口壳（设计见 `static/DESIGN.md`），无构建步骤。服务端把已启用的插件名写进 `<meta name="marglot-plugins">`。

加号菜单按条目、应用、应用名的顺序取第一个已指定的图标名。可用名称见 `static/shell/shell.js` 的 `launchIcons`。未知名称显示通用插件图标，不接受 HTML 或 URL。

插件的脚本（`ctx.add_script`）放在壳的全部脚本之后加载，在里面注册两种东西：

```js
// 应用：开在窗口里，出现在启动器；plugin 未启用时不注册
window.Tiling.app('hello', {
  label: '你好',
  icon: 'notes',   // 可选，launchItems 返回的单项也能指定 icon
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

## 6. 数据与安全约定

- 只写自己声明过的目录。核心只写批注库和 `paper-session/review/`；稿件源文件、构建产物和 git 工作区对所有插件只读。
- 插件自己的持久化 schema 名要带插件名（`marglot.<插件>.<对象>.v1`）。已有的 `paper_review.*` 不改名。
- 插件不能另开端口，也不能放宽 CSP。
- 插件之间不互相导入私有符号，只导入核心公开模块（`marglot.plugins`、`marglot.store`、`marglot.config`、`marglot.tools`）。

## 7. 默认集合

`Plugin.default` 标记基础插件。省略 `[plugins] enable` 时，组合根 `PRESETS["default"]` 在基础插件上加开 `builds`、`lang-sync`、`sync-badges`、`evidence`、`evidence-ui`、`round-events`、`block-edit`、`style-memory`。显式 `enable` 只加开列出的插件，`minimal` 写入 `enable = []`。设置 → 插件与 `marglot plugins enable/disable` 共用独立覆盖文件，优先于主配置。仅使用手写列表时要关闭某项，直接移除该项。省略列表时可以用 `disable` 关闭指定插件。两种方式都要同时处理依赖。

`builds` 仅执行论文清单里声明的编译命令。`block-edit` 保存时会写回原 `.tex`，有编译命令时默认自动重编。双语稿默认使用随包脚本，单语稿不运行检查、不显示同步徽标。

默认启用、不改稿件的插件 `skeleton`（论证骨架，`marglot/ext/skeleton/`）是“命令行 + 接口 + 应用 + 文档扩展”同在一个插件里的小例子：前端脚本与样式经 `ctx.add_script` / `ctx.add_style` 登记，配置命名空间 `[plugins.skeleton]`（`file`，默认 `skeleton.yaml`），格式见 `docs/skeleton.md`。`GET /api/plugins` 列出全部插件、启用状态、钩子、命令和外部命令声明。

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

## 通用链接目标

插件在 `setup(ctx)` 声明类型，目录只收当前启用插件的声明。同名类型直接报错。`path` 是按顺序必需的路径字段，`query` 是可选查询字段，`fragment` 是可选片段字段。解析器接收已通过语法检查的对象，核对实际资源与权限后返回规范对象，失败抛 `ValueError`；不得创建资源、改写缓存或执行外部命令。

```python
def setup(ctx):
    def resolve_specimen(registry, link):
        # 示例：由本插件的只读存储核验 token；不要在这里初始化库或变更状态。
        item = read_allowed_specimen(registry, link["token"])
        if item is None:
            raise ValueError("标本不存在或不可访问")
        return {**link, "token": item.id}

    ctx.add_link("specimen", title="标本", path=("token",), query=("mode",),
                 resolve=resolve_specimen)
```

`LinkCatalog(registry).describe()` 返回 `[{kind,title,path,query,fragment,plugin}]`。`make(link, base="")` 和 `check(raw, base="")` 共用同一份注册及权限核验，成功返回 `{ok,link,short,web}`，失败返回 `{ok:false,reason}`。路径和查询值按声明编码；短链接和 `?to=…` 网页形式指向同一规范对象。

前端用 `window.Tiling.registerLink(kind, ({env,link,from}) => …)` 登记只读打开器；由插件自身决定如何用 `env.showApp` 定位资源。打开器可异步返回 `false` 取消跳转。复制入口用 `env.copyLink(link, "web"|"short"|"markdown", 可选标题)`；不要自行拼接 URL。关闭插件后不再注册对应类型和打开器，原链接文本保留。

CLI `links list/describe/make/check` 和 MCP `links` 直接读取这个目录，不按类型名分支。插件字段通过 JSON `--data`、`--file` 或 `--field KEY=VALUE` 传入；文档及终端示例见 [通用链接指南](docs/guide/links.md)。当前只迁移了基础旧链接和文献 PDF 等已注册类型，计划中的其它窗口必须各自实现声明和打开器后才可宣传支持。

## 文献摘录与插件协作

需要另一插件必备服务时在 `requires` 声明依赖，通过 `ctx.service(plugin, key)` 取得。可选数据由 `many` 钩子汇集，运行期用 `ctx.providers(name)` 取得按依赖顺序排列的 `(owner, callable)` 快照。事后通知用事件，例如 `round.submitted`。可分享目标通过 `ctx.add_link` 注册。链接解析和悬停不派发任务。前端扩展见 [阅读器插件协作](docs/guide/plugin-architecture.md)。

`doc.reference_excerpts(paper, bib)` 是可选只读钩子。提供者只返回给定文献的摘录，不依赖 PDF 窗口，也不写回数据。示例可在插件 setup 中登记。

```python
def excerpts(paper, bib):
    if bib == "sample":
        yield {"id": "source-42", "original": "Our method compares multiple samples.",
               "source": {"bib": bib, "page": 2}, "doc": "main", "para": "intro-01",
               "claim": "c0001", "statement": "本文表述", "translation": "本方法比较多个样本。"}

ctx.add_hook("doc.reference_excerpts", excerpts)
```

`id` 和 `original` 必填。ID 在提供者和文献内稳定唯一，不能按显示顺序编号。可选 `prefix/suffix` 表示原句上下文，`notes` 为备注，`anchor` 为本文引句，`overall` 为整体核实对象（status_name、ai、author），不用于单条评价。页码从 1 开始。无提供者时独立旁注和摘要仍可用。不同插件的 ID 按 owner 分隔。单个提供者冲突、来源不符或异常时跳过该插件的本次结果，返回通用 warnings，不显示内部异常。禁用 PDF 阅读器不影响证据库。

`pages` 提供 `pdf_text(data: bytes)` 和 `pdf_locate(pages, quote, page=None, prefix="", suffix="")`。前者经审核的 pdftotext 提取各页词、行号和相对坐标，后者只接受唯一匹配，返回 location、page、rects。插件自己的小型状态可用 `marglot.sidecar.VersionedRecords`，路径由插件固定在声明的状态目录下。读写按对象与版本隔离，事务失败回滚。使用说明见 [文献阅读](docs/pdf-evidence.md)。

### 批注来源

用 `ctx.add_note_source` 注册只读查询和网页动作。参考 [共用批注接口](docs/common-notes.md) 的来源、任务和版本规则。
