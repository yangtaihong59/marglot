"""插件核心：注册、依赖解析、生命周期、事件与扩展点登记（设计见任务目录 DESIGN-plugins.md）。

核心只做四件事：
1. 收集插件声明（``Plugin``，冻结数据类）——内置插件在 ``marglot.builtin`` 显式列出，第三方插件由调用方显式传入
   或经 entry points 点名加载；不做目录扫描、不按配置里的字符串动态 import。核心模块只认钩子、事件与服务，
   不按名字认插件（唯一的名单在 ``marglot.builtin``）。
2. 按配置决定启用集合（``[plugins] enable / disable``），按 ``requires`` 拓扑排序；缺依赖或依赖被禁用时直接报错（fail closed）。
3. 依次调用 ``setup(ctx)``，插件通过 ``PluginContext`` 登记自己的扩展：HTTP 路由、命令行子命令、``serve`` 参数、
   前端脚本与样式、事件处理器、对其他插件公开的服务。
4. 事件总线：``emit`` 把核心事件（如 ``round.submitted``）分发给订阅者；处理器出错只记入 ``errors``，不影响核心请求。

插件之间不互相导入私有符号：要用别的插件的能力，声明 ``requires`` 后经 ``ctx.service(<插件>, <名字>)`` 取。
"""

from __future__ import annotations

import re
import sys

from . import tools
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

ENTRY_GROUP = "marglot.plugins"  # 第三方插件的 entry points 组；只加载 [plugins] enable 里点名的
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
# 官方插件功能分类（按显示顺序）；第三方插件 category 可选，省略或空白归“其他”。
CATEGORIES = (
    "稿件解析与渲染",
    "阅读与导航",
    "批注与协作轮次",
    "多语言同步",
    "写作质量",
    "编译与导出",
    "存储与访问",
)
DEFAULT_CATEGORY = "其他"
# 资产路径：只允许 static/ 下的相对路径（由 StaticFiles 提供，受 CSP script-src 'self' 约束）。
ASSET_RE = re.compile(r"^static/[A-Za-z0-9_./-]+\.(?:js|css)$")
# 核心发出的事件（原型只接了 round.submitted；其余见 DESIGN-plugins.md 的事件表）；
# 插件也可以发、订阅已启用插件命名空间下的事件（"<插件名>.<事件>"）。
CORE_EVENTS = frozenset({"round.submitted", "activity.changed"})
# 核心钩子：核心在固定位置调用，插件按合同返回结果（与事件不同，钩子的返回值会被核心使用；异常照常外抛）。
#   doc.status(paper, doc, state_dir, parsed) -> dict       文档清单每一项的附加字段（如构建状态 {"status": …}）
#   doc.compile(paper, doc, state_dir, langs=None) -> dict  按声明编译一个文档（langs 限定语言）（至多一个插件提供）
#   document.payload(paper, doc, store, payload) -> dict    /document 响应的附加字段（返回要合并的字段）
#   文档流水线（marglot.document.build；pipe 是 document.Pipeline；条目与渲染结果的合同见 marglot.model）：
#   doc.source(pipe, provider|None, lang) -> env           文档源：一种语言的遍历结果（provider 为 None 时给空环境）
#   doc.render(pipe, env, lang, assets, base=False) -> Rendered   渲染一种语言
#   doc.assets(pipe, envs) -> assets|None                   渲染前准备图片等资源（没有提供者时渲染器拿到 None）
#   doc.sync(pipe) -> {check, per_id, global, header}|None  逐段同步状态（多个提供者按插件顺序取第一个非 None；各自只认自己版本的 SYNC.json；没有提供者时各行不带 sync）
#   doc.base(pipe) -> {name, commit, note, error, rendered} 对比基准（没有提供者时不标改动）
#   doc.rows(pipe, rows, item_of) -> (rows, warnings)       行变换，按插件依赖顺序串联（如浮动体重排）
#   doc.finish(pipe, envs, payload) -> None                 收尾：给 /document 响应补字段（如公式宏表）
#   doc.signature(paper, repo, state_dir, ext) -> [str]     页面版本指纹的附加部分（如图片源文件、默认基准）
#   doc.rebuilt(state, built, args) -> {fields, lines}      rebuild 的附加输出（缓存回执字段与文字行）
#   round.sync_tag(paper) -> str|None                       提交一轮时记下的同步点（多个提供者取第一个非 None）
#   store.open(paper, path) -> AnnotationStore              批注库后端（必须恰有一个提供者；协议见 store.AnnotationStore）
#   http.guard(request) -> Response|None                    访问守卫，按插件依赖顺序串联，任何一个返回响应即拒绝；
#                                                          第一个守卫必须来自 essential 插件（见 Plugin.essential）
CORE_HOOKS = {"mcp.instructions": "many",  # (cfg, paper 或 None) -> str，仅返回该层原文
              "cli.receipt": "many",  # (command, paper, args, round_info) -> 回执附加字段
              "doc.reference_excerpts": "many",  # (paper, bib_key) -> 标准化的原文摘录迭代器，见 PLUGINS.md
              "doc.reference_keys": "many",  # (paper) -> 已登记本地文献键，原件仍须通过 doc.reference_pdf 解析
              "doc.reference_pdf": "many",  # (paper, bib_key) -> 已登记原件的论文内相对路径迭代器
              "doc.status": "many", "doc.compile": "one", "document.payload": "many",
              "doc.source": "one", "doc.render": "one", "doc.assets": "one", "doc.sync": "many", "doc.base": "one",
              "doc.rows": "many", "doc.finish": "many", "lang.profile": "many",  # () -> {语言: 档案}，见 marglot/langs.py
              "doc.signature": "many", "doc.rebuilt": "many",
              "round.sync_tag": "many", "store.open": "one", "store.lookup": "one", "http.guard": "many"}


class PluginError(ValueError):
    """声明、配置或依赖错误（启动时即报，不静默跳过）。"""


@dataclass(frozen=True)
class Plugin:
    name: str
    version: str
    summary: str
    setup: Callable[["PluginContext"], None]
    requires: tuple[str, ...] = ()
    default: bool = True               # 基础插件，所有预设都启用，仍可用 disable 关闭非必需项
    capabilities: tuple[str, ...] = ()  # 声明性：写入哪些目录、执行哪些外部命令（见 DESIGN-plugins.md 安全一节）
    essential: bool = False            # 必须启用（disable 时启动报错）；访问守卫链的第一个守卫只能来自这类插件。
    #                                    只对宿主的内置清单生效：entry points 加载的第三方插件不能声明 essential。

    display_name: str = ""            # 设置中的中文短名，省略时显示插件标识。
    category: str = ""                # 功能分类；官方插件必填（见 CATEGORIES），第三方可选，省略归“其他”。

    def __post_init__(self):
        if not NAME_RE.match(self.name):
            raise PluginError(f"插件名不合法：{self.name!r}")
        for dep in self.requires:
            if not NAME_RE.match(dep):
                raise PluginError(f"插件 {self.name} 的依赖名不合法：{dep!r}")
        if not isinstance(self.category, str):
            raise PluginError(f"插件 {self.name} 的分类必须是字符串：{self.category!r}")


def plugin_source(plugin: Plugin) -> str:
    """来源决定是否官方：仅 marglot.builtin.BUILTIN 中的实例为 official，第三方不能自称官方。"""
    from .builtin import BUILTIN

    return "official" if any(p is plugin for p in BUILTIN) else "third-party"


def plugin_tier(plugin: Plugin, source: str | None = None) -> str:
    """官方插件按 default / essential 分为基础（base）和扩展（extension）；第三方统一为 extension。"""
    src = plugin_source(plugin) if source is None else source
    return "base" if src == "official" and (plugin.default or plugin.essential) else "extension"


def plugin_category(plugin: Plugin) -> str:
    return plugin.category.strip() or DEFAULT_CATEGORY


@dataclass(frozen=True)
class McpAction:
    """公开动作对应的 CLI 子路径或位置 action；未指定时按同名匹配。"""
    signature: str = ""
    help: str = ""
    example: dict = field(default_factory=dict)
    path: tuple[str, ...] = ()
    choice: str = ""
    fields: tuple[str, ...] | None = None
    required: tuple[str, ...] = ()


@dataclass
class CliCommand:
    name: str
    add_parser: Callable  # (subparsers, add_common) -> None
    run: Callable         # (cfg, paper, args) -> int
    plugin: str = ""
    order: int = 70       # 帮助文本中的位置（核心：serve 10、rebuild 40、list 90；同值按登记顺序）
    mcp: bool = True
    group: str = ""
    actions: dict[str, McpAction] = field(default_factory=dict)


@dataclass
class Contributions:
    instructions: list[str] = field(default_factory=list)
    routes: list[Callable] = field(default_factory=list)       # (app, services) -> None
    commands: list[CliCommand] = field(default_factory=list)
    serve_args: list[Callable] = field(default_factory=list)   # (serve_parser) -> None
    scripts: list[str] = field(default_factory=list)        # 壳的脚本之后（可调用 Tiling.app / Tiling.docExt 登记应用与文档扩展）
    styles: list[str] = field(default_factory=list)         # content.css 之后、shell.css 之前
    early_scripts: list[str] = field(default_factory=list)  # 壳的脚本之前，如第三方库（KaTeX）
    early_styles: list[str] = field(default_factory=list)   # tokens.css 之前，使核心样式可以覆盖


@dataclass(frozen=True)
class SearchSource:
    owner: str
    scan: Callable


class PluginContext:
    """传给 ``setup`` 的登记接口。``config`` 是 config.toml 的 ``[plugins.<名字>]`` 表（只读拷贝）。"""

    def __init__(self, host: "PluginHost", plugin: Plugin, config: dict, options: dict):
        self._host = host
        self.plugin = plugin
        self.name = plugin.name
        self.config = dict(config)
        self.options = options  # 宿主传入的运行参数（命令行 serve 的参数等），按键取，没有时为 None
        self.extra_tools: frozenset[str] = frozenset()

    # -- 后端扩展点 --
    def add_note_source(self, name: str, *, actions: tuple[str, ...], scan: Callable, dispatch: Callable,
                        decisions: Callable | None = None) -> None:
        """登记统一批注查询及网页用户操作，来源名称必须唯一。"""
        from .notes import NoteSource

        if not NAME_RE.fullmatch(name) or name in self._host.note_sources:
            raise PluginError(f"批注来源重名或名称不合法：{name}")
        if (not callable(scan) or not callable(dispatch) or (decisions is not None and not callable(decisions))
                or not all(isinstance(a, str) and a for a in actions)):
            raise PluginError(f"批注来源接口不合法：{name}")
        self._host.note_sources[name] = NoteSource(self.name, tuple(actions), scan, dispatch, decisions)

    def add_history_source(self, name: str, *, scan: Callable) -> None:
        """登记只读历史源，scan(registry, pid) 返回事件序列。"""
        if not NAME_RE.fullmatch(name) or name in self._host.history_sources or not callable(scan):
            raise PluginError(f"历史来源不合法或重名：{name}")
        self._host.history_sources[name] = scan
        self._host.history_owners[name] = self.name

    def add_search_source(self, name: str, *, scan: Callable) -> None:
        """为可选搜索服务提供只读对象流。"""

        if not NAME_RE.fullmatch(name) or name in self._host.search_sources or not callable(scan):
            raise PluginError(f"搜索来源不合法或重名：{name}")
        self._host.search_sources[name] = SearchSource(self.name, scan)

    def add_link(self, kind: str, *, title: str, path: tuple[str, ...], resolve: Callable,
                 query: tuple[str, ...] = (), fragment: str | None = None,
                 version_field: str | None = None, describe_object: Callable | None = None) -> None:
        """注册只读内容目标。禁止覆盖其他插件或宿主的同名目标。"""
        from .links import LinkTarget

        if kind in self._host.links:
            raise PluginError(f"链接类型重名：{kind}")
        try:
            self._host.links[kind] = LinkTarget(kind, title, tuple(path), resolve, tuple(query), fragment, self.name,
                                                version_field, describe_object)
        except ValueError as exc:
            raise PluginError(str(exc)) from None

    def add_routes(self, register: Callable) -> None:
        self._host._contrib(self.name).routes.append(register)

    def add_command(self, name: str, add_parser: Callable, run: Callable, order: int = 70, mcp: bool = True,
                    *, group: str = "", actions: dict[str, McpAction] | None = None) -> None:
        """登记命令行子命令；它自动也是 MCP 工具（mcp=False 只给长驻、交互式的命令用）。"""
        self._host._add_command(CliCommand(name, add_parser, run, self.name, order, mcp, group, actions or {}))

    def add_mcp_instructions(self, text: str) -> None:
        parts = self._host._contrib(self.name).instructions
        if len("\n".join([*parts, text]).encode()) > 256:
            raise PluginError(f"插件 {self.name} 的 MCP 指引超过 256 字节")
        parts.append(text)

    def add_hook(self, hook: str, fn: Callable) -> None:
        """登记核心钩子（见 CORE_HOOKS）。"""
        self._host._add_hook(self.name, hook, fn)

    def providers(self, hook: str) -> tuple[tuple[str, Callable], ...]:
        """运行期查询可选提供者，返回注册顺序的 (插件名, 实现) 快照。"""
        if CORE_HOOKS.get(hook) != "many":
            raise PluginError(f"仅可查询已声明的多提供者钩子：{hook}")
        return tuple(zip(self._host.hook_owners(hook), self._host.hooks(hook)))

    def add_serve_args(self, add: Callable) -> None:
        self._host._contrib(self.name).serve_args.append(add)

    # -- 前端扩展点 --
    def add_script(self, path: str, early: bool = False) -> None:
        c = self._host._contrib(self.name)
        (c.early_scripts if early else c.scripts).append(_asset(path, self.name))

    def add_style(self, path: str, early: bool = False) -> None:
        c = self._host._contrib(self.name)
        (c.early_styles if early else c.styles).append(_asset(path, self.name))

    # -- 事件与服务 --
    def on(self, event: str, handler: Callable) -> None:
        self._host._subscribe(self.name, event, handler)

    def provide(self, key: str, value: Any) -> None:
        self._host.services[(self.name, key)] = value

    # -- 外部命令（只允许 capabilities 里 exec: 声明过的可执行文件，见 marglot.tools）--
    def run_tool(self, argv, **kw):
        return tools.run(self.name, argv, extra=self.extra_tools, **kw)

    def allow_tools(self, names) -> None:
        """把用户在本插件配置命名空间里写的命令追加进白名单（如 [plugins.<名字>] tools = ["make"]），
        只对这个宿主有效；/api/plugins 的 extra_tools 会列出来。"""
        self.extra_tools = self.extra_tools | tools.clean_names(self.name, names)
        self._host.extra_tools[self.name] = sorted(self.extra_tools)

    def service(self, plugin: str, key: str) -> Any:
        if plugin not in self.plugin.requires:
            raise PluginError(f"插件 {self.name} 未声明依赖 {plugin}，不能取它的服务 {key}")
        try:
            return self._host.services[(plugin, key)]
        except KeyError:
            raise PluginError(f"插件 {plugin} 没有提供服务 {key}") from None


def _asset(path: str, owner: str) -> str:
    if not ASSET_RE.match(path) or ".." in path:
        raise PluginError(f"插件 {owner} 的前端资源路径不合法：{path!r}（只允许 static/ 下的 .js/.css）")
    return path


def entry_point_plugins(names: Iterable[str]) -> list[Plugin]:
    """按名字从 entry points 组 marglot.plugins 加载第三方插件（只加载点名的；名字须与 Plugin.name 相同）。

    entry point 由已安装包的元数据声明（pyproject 的 [project.entry-points."marglot.plugins"]），
    这里不接受配置里写的模块路径字符串，也不扫描目录。
    """
    from importlib.metadata import entry_points

    wanted = list(dict.fromkeys(names))
    if not wanted:
        return []
    found = {}
    for ep in entry_points(group=ENTRY_GROUP):
        if ep.name in wanted and ep.name in found:
            raise PluginError(f"已安装多个同名插件 {ep.name}，请先解决冲突")
        found[ep.name] = ep
    out = []
    for name in wanted:
        ep = found.get(name)
        if ep is None:
            raise PluginError(f"[plugins] enable 点名了 {name}，但没有找到已安装的插件（entry points 组 {ENTRY_GROUP}）")
        try:
            plugin = ep.load()
        except Exception as exc:
            raise PluginError(f"无法加载插件 {name}：{exc}") from exc
        if not isinstance(plugin, Plugin) or plugin.name != name:
            raise PluginError(f"entry point {name} 必须指向 name={name!r} 的 marglot.plugins.Plugin，实际是 {plugin!r}")
        if plugin.essential:
            raise PluginError(f"第三方插件 {name} 不能声明 essential（只有内置插件可以）")
        out.append(plugin)
    return out


def available_plugins(builtin: Sequence[Plugin], table: dict | None) -> tuple[Plugin, ...]:
    """内置插件，加上 [plugins] enable 里点名、而内置清单里没有的第三方插件（经 entry points 加载）。"""
    names = {p.name for p in builtin}
    extra = [n for n in (table or {}).get("enable", []) or [] if n not in names]
    return (*builtin, *entry_point_plugins(extra))


def enabled_names(available: Sequence[Plugin], table: dict | None) -> list[str]:
    """基础插件加上 enable 指定的插件。省略 enable 时使用默认预设，disable 从中扣除。"""
    table = table or {}
    names = {p.name for p in available}
    enable = list(table.get("enable", []) or [])
    disable = list(table.get("disable", []) or [])
    for key in enable + disable:
        if key not in names:
            raise PluginError(f"[plugins] 里的插件不存在：{key}；可选：{', '.join(sorted(names))}")
    clash = set(enable) & set(disable)
    if clash:
        raise PluginError(f"[plugins] 同时 enable 与 disable：{', '.join(sorted(clash))}")
    for p in available:
        if p.essential and p.name in disable:
            raise PluginError(f"插件 {p.name} 必须启用（{p.summary}），不能在 [plugins] disable 里关闭")
    if "enable" not in table:
        from .builtin import BUILTIN, PRESETS

        # 预设只作用于内置插件，不为第三方插件或独立宿主隐式开启同名插件。
        enable = [p.name for p in available if p.name in PRESETS["default"] and p in BUILTIN]
    return [p.name for p in available if (p.default or p.name in enable) and p.name not in disable]


def resolve_order(available: Sequence[Plugin], wanted: Iterable[str]) -> list[Plugin]:
    """按依赖拓扑排序；被启用插件的依赖未启用时报错（不自动拉起，避免隐式启用）。"""
    by_name: dict[str, Plugin] = {}
    for plugin in available:
        if plugin.name in by_name:
            raise PluginError(f"插件重名：{plugin.name}")
        by_name[plugin.name] = plugin
    wanted = list(dict.fromkeys(wanted))
    chosen = set(wanted)
    for name in wanted:
        for dep in by_name[name].requires:
            if dep not in by_name:
                raise PluginError(f"插件 {name} 依赖的 {dep} 不存在")
            if dep not in chosen:
                raise PluginError(f"插件 {name} 依赖 {dep}，但 {dep} 未启用（在 [plugins] 里一起启用或一起禁用）")
    order: list[Plugin] = []
    state: dict[str, int] = {}

    def visit(name: str, path: tuple[str, ...]) -> None:
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            raise PluginError("插件循环依赖：" + " → ".join(path + (name,)))
        state[name] = 1
        for dep in by_name[name].requires:
            visit(dep, path + (name,))
        state[name] = 2
        order.append(by_name[name])

    for name in wanted:
        visit(name, ())
    return order


class PluginHost:
    def __init__(self, available: Sequence[Plugin], table: dict | None = None, options: dict | None = None):
        from .links import CORE_TARGETS

        self.links = dict(CORE_TARGETS)
        self.note_sources = {}
        self.search_sources = {}
        self.history_sources = {}
        self.history_owners = {}
        self.available = tuple(available)
        for plugin in self.available:
            tools.declare(plugin.name, plugin.capabilities)
        table = dict(table or {})
        self.order = resolve_order(self.available, enabled_names(self.available, table))
        self.enabled = [p.name for p in self.order]
        self.signature = repr([(p.name, p.version, table.get(p.name, {})) for p in self.order])
        self.options = dict(options or {})
        self.services: dict[tuple[str, str], Any] = {}
        self.errors: list[dict] = []
        self._contribs: dict[str, Contributions] = {}
        self._handlers: dict[str, list[tuple[str, Callable]]] = {}
        self._commands: dict[str, CliCommand] = {}
        self._hooks: dict[str, list[tuple[str, Callable]]] = {}
        self.extra_tools: dict[str, list[str]] = {}
        for plugin in self.order:
            ns = table.get(plugin.name, {})
            if not isinstance(ns, dict):
                raise PluginError(f"[plugins.{plugin.name}] 必须是表")
            self._contribs[plugin.name] = Contributions()
            plugin.setup(PluginContext(self, plugin, ns, self.options))

    # -- 登记（PluginContext 调用）--
    def _contrib(self, name: str) -> Contributions:
        return self._contribs[name]

    def _add_command(self, cmd: CliCommand) -> None:
        if cmd.name in self._commands:
            raise PluginError(f"命令 {cmd.name} 已被插件 {self._commands[cmd.name].plugin} 占用")
        self._commands[cmd.name] = cmd
        self._contribs[cmd.plugin].commands.append(cmd)

    def _add_hook(self, owner: str, hook: str, fn: Callable) -> None:
        kind = CORE_HOOKS.get(hook)
        if kind is None:
            raise PluginError(f"插件 {owner} 登记了未知钩子 {hook}；可选：{', '.join(sorted(CORE_HOOKS))}")
        have = self._hooks.setdefault(hook, [])
        if kind == "one" and have:
            raise PluginError(f"钩子 {hook} 只能由一个插件提供，已被 {have[0][0]} 占用")
        have.append((owner, fn))

    def _subscribe(self, owner: str, event: str, handler: Callable) -> None:
        if event not in CORE_EVENTS and not any(event.startswith(p + ".") for p in self.enabled):
            raise PluginError(f"插件 {owner} 订阅了未知事件 {event}")
        self._handlers.setdefault(event, []).append((owner, handler))

    # -- 宿主使用 --
    def mount(self, app, services: dict) -> None:
        for plugin in self.order:
            for register in self._contribs[plugin.name].routes:
                register(app, services)

    def emit(self, event: str, **payload) -> list:
        """同步分发；单个处理器异常不外抛（记入 errors 并打到 stderr），返回各处理器的返回值。"""
        results = []
        for owner, handler in self._handlers.get(event, []):
            try:
                results.append(handler(**payload))
            except Exception as exc:  # noqa: BLE001 - 插件故障不拖垮核心请求
                self.errors.append({"plugin": owner, "event": event, "error": f"{type(exc).__name__}: {exc}"})
                print(f"插件 {owner} 处理事件 {event} 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return results

    def hooks(self, hook: str) -> list[Callable]:
        """某个钩子的全部实现（按插件依赖顺序）。"""
        return [fn for _, fn in self._hooks.get(hook, [])]

    def hook_owners(self, hook: str) -> list[str]:
        return [owner for owner, _ in self._hooks.get(hook, [])]

    def hook(self, hook: str) -> Callable | None:
        """单一提供者的钩子；没有插件提供时为 None（对应功能整体关闭）。"""
        found = self._hooks.get(hook)
        return found[0][1] if found else None

    def first(self, hook: str, *args):
        """“多个提供者、第一个非 None 生效”的钩子：按插件顺序调用，返回第一个非 None 的结果。"""
        for fn in self.hooks(hook):
            result = fn(*args)
            if result is not None:
                return result
        return None

    def scripts(self, early: bool = False) -> list[str]:
        return [s for p in self.order for s in getattr(self._contribs[p.name], "early_scripts" if early else "scripts")]

    def styles(self, early: bool = False) -> list[str]:
        return [s for p in self.order for s in getattr(self._contribs[p.name], "early_styles" if early else "styles")]

    def receipt(self, command, paper, args, round_info=None) -> dict:
        result = {}
        for fn in self.hooks("cli.receipt"):
            for key, value in fn(command, paper, args, round_info).items():
                if key == "nextSteps":
                    result.setdefault(key, []).extend(value)
                else:
                    result[key] = value
        return result

    def mcp_fragments(self) -> dict[str, str]:
        return {name: "\n".join(self._contribs[name].instructions) for name in self.enabled}

    def mcp_instructions(self, cfg, paper=None) -> str:
        return "\n".join(filter(None, (fn(cfg, paper) for fn in self.hooks("mcp.instructions"))))

    def commands(self) -> dict[str, CliCommand]:
        return dict(self._commands)

    def serve_args(self) -> list[Callable]:
        return [a for p in self.order for a in self._contribs[p.name].serve_args]

    def sdk(self) -> dict:
        """开发者目录仅含公开元数据，不导出运行参数、工具追加名单和回调。"""
        plugins = self.describe()
        for row in plugins:
            owner = row["name"]
            row.pop("extra_tools", None)
            contribution = self._contribs.get(owner, Contributions())
            row.update(
                links=[key for key, spec in self.links.items() if spec.plugin == owner],
                notes=[key for key, source in self.note_sources.items() if source.owner == owner],
                search=[key for key, source in self.search_sources.items() if source.owner == owner],
                history=[key for key, name in self.history_owners.items() if name == owner],
                services=[key for name, key in self.services if name == owner],
                events=[key for key, handlers in self._handlers.items() if any(name == owner for name, _ in handlers)],
                scripts=contribution.early_scripts + contribution.scripts,
                styles=contribution.early_styles + contribution.styles,
            )
        return dict(version=1, plugins=plugins, events=sorted(CORE_EVENTS), hooks=dict(CORE_HOOKS))

    def describe(self) -> list[dict]:
        on = set(self.enabled)
        defaults = set(enabled_names(self.available, None))
        out = []
        for p in self.available:
            source = plugin_source(p)
            out.append({
                "name": p.name, "display_name": p.display_name or p.name,
                "version": p.version, "summary": p.summary, "enabled": p.name in on,
                "default": p.name in defaults, "source": source, "tier": plugin_tier(p, source),
                "category": plugin_category(p),
                "requires": list(p.requires), "capabilities": list(p.capabilities),
                "hooks": sorted(h for h, fns in self._hooks.items() if any(o == p.name for o, _ in fns)),
                "commands": [c.name for c in self._commands.values() if c.plugin == p.name],
                "extra_tools": self.extra_tools.get(p.name, []),
            })
        return out
