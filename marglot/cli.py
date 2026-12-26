"""命令行：serve / export / reply / rebuild / sync-reader / dedupe / init-docs / list / note / round / reads / ui / plugins / mcp。

用法（在源码仓库根目录，安装后也可直接使用 marglot）：
  python -m marglot serve   --paper my-paper --port 8790
  python -m marglot export  --paper my-paper [--round N|latest|current|all] [--status open|...|all]
  python -m marglot reply   --paper my-paper --id 3 --status replied --reply "已改"
  python -m marglot reply   --paper my-paper --batch replies.json
  python -m marglot rebuild --paper my-paper [--doc supp | --all] [--compile] [--base zh-en-sync/6]
  python -m marglot rebuild --all-papers                     # 全部论文的全部文档
  python -m marglot sync-reader --paper my-paper            # 整批改完后同步已打开的阅读页
  python -m marglot init-docs --paper example [--write] # 生成 paper-review.toml（文档清单）
  python -m marglot links <list|describe|make|check> [--json]  # 只读通用链接目录
  python -m marglot list [--json]                             # 论文与各自的文档
  python -m marglot note <list|show|add|edit|delete|accept|followup> --paper …  # 批注（JSON 输出）
  python -m marglot round <list|submit> --paper …             # 轮次（submit 与网页“提交”相同）
  python -m marglot reads <list|mark|unmark> --paper …        # 已读（与网页“标为已读”同一份记录）
  python -m marglot ui <clients|layout|open|goto|workspace|focus|close|close-workspace|view|briefs> …  # 遥控已打开的页面（JSON 输出）
  python -m marglot plugins                                   # 插件与启用状态（JSON）
  python -m marglot doctor [--json]                           # 环境自检（Python、依赖、git、TeX、poppler）
  python -m marglot init-config [--preset default|minimal] [--write]  # 在论文仓库根生成 marglot.toml（插件预设）
  python -m marglot mcp                                       # MCP 服务（stdio）：按领域和 action 调用
  python -m marglot evidence <list|show|para|add|import|sign|check|crop|extract> --paper …  # 证据与核实
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import branding, plugin_settings, tasks, update_check, upgrade
from . import briefs as briefsmod
from . import config as configmod
from . import store as storemod
from . import tools
from .briefs_cli import add_brief, run_brief
from .links_cli import add_links, run_links
from .doctor import add_doctor, run_doctor
from .init_config import add_init_config, run_init_config
from .migrate_langs import add_migrate_langs, run_migrate
from .output import compact, emit, navigated, read_step
from .notes_cli import add_note, add_round, run_note, run_round
from .plugins import CliCommand, McpAction, PluginError, PluginHost, available_plugins
from .store import StoreError
from .ui_cli import add_reads, add_ui, call, run_reads, run_ui, server_url
from .upgrade import add_upgrade, run_upgrade


def builtin_plugins() -> tuple:
    """内置插件清单（显式名单在 marglot.builtin；核心只经它拿到默认可用的插件）。"""
    from .builtin import BUILTIN

    return BUILTIN


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, default=None, help="配置文件（默认先找源码仓库根目录的 config.toml，再找论文仓库根的 marglot.toml）")
    parser.add_argument("--repo", type=Path, default=None,
                        help="论文仓库根目录（默认取配置的 repo，无配置时取当前目录）")
    parser.add_argument("--state-dir", type=Path, default=None,
                        help="批注库与缓存的根目录（默认各论文的 paper-session/review/；测试与演示用）")


def add_serve(sub, add_common) -> argparse.ArgumentParser:
    serve = sub.add_parser("serve", help="启动本机审阅服务（只监听 127.0.0.1）")
    add_common(serve)
    serve.add_argument("--paper", default=None,
                       help="默认打开的论文（编号、目录名或路径）；不给时取第一篇。其他论文在页面上切换")
    serve.add_argument("--port", type=int, default=None, help="端口（默认 config.toml 的 server.port）")
    serve.add_argument("--host", default=None, help="监听地址，只能是 127.0.0.1 / localhost / ::1")
    serve.add_argument("--next-free", action="store_true", help="端口被占用时依次尝试后续端口")
    return serve


def add_rebuild(sub, add_common) -> None:
    rebuild = sub.add_parser("rebuild", help="重新解析与渲染（稿件修改后），打印统计并通知运行中的服务")
    add_common(rebuild)
    rebuild.add_argument("--paper", default=None)
    rebuild.add_argument("--doc", default=None, help="文档 id（默认 main）")
    rebuild.add_argument("--all", action="store_true", help="重建这篇论文的全部文档")
    rebuild.add_argument("--all-papers", action="store_true", help="重建全部论文的全部文档")
    # --compile 由提供钩子 doc.compile 的插件执行；参数留在核心解析器里，使帮助文本不随插件开关变化。
    rebuild.add_argument("--compile", action="store_true", help="先按 paper-review.toml 的 build 命令编译")
    rebuild.add_argument("--base", default=None, help="对比基准 ref（默认：本稿上一个同步 tag）")
    rebuild.add_argument("--supp", action="store_true", help="正文后接补充材料一起解析（旧用法；也可用 --doc supp）")
    rebuild.add_argument("--json", action="store_true", help="每文档一行摘要，cache 下的 stats、document、report 分别指向统计、文档和回执文件")


def add_sync(sub, add_common) -> None:
    sync = sub.add_parser("sync-reader", help="整批改稿并检查后，让已打开的阅读页同步这篇论文")
    add_common(sync)
    sync.add_argument("--paper", required=True, help="要同步的论文（编号或目录名）")


def add_list(sub, add_common) -> None:
    listing = sub.add_parser("list", help="列出论文与各自的文档")
    add_common(listing)
    listing.add_argument("--json", action="store_true", help="以 JSON 输出")


def add_plugins(sub, add_common) -> None:
    plugins = sub.add_parser("plugins", help="查询或切换服务插件")
    add_common(plugins)
    plugins.add_argument("operation", nargs="?", choices=("list", "enable", "disable"), default="list")
    plugins.add_argument("plugin_name", nargs="?", help="开启或关闭的插件名")
    plugins.add_argument("--yes", action="store_true", help="确认依赖联动及写入、执行权限")
    plugins.add_argument("--id", help="按插件名查版本、简介、依赖、钩子、权限和外部命令")
    plugins.add_argument("--json", action="store_true", help="以 JSON 输出（含 source/tier/category）")


def add_mcp(sub, add_common) -> None:
    mcp = sub.add_parser("mcp", help="MCP 服务（stdio）：按领域调用命令，action=help 查看动作")
    add_common(mcp)
    mcp.add_argument("--paper", help="连接时读取指定论文的指引")


# 核心子命令；插件子命令按各自的 order 插在中间。mcp=False 的命令不作为 MCP 工具。
CORE_COMMANDS = (CliCommand("serve", add_serve, None, "", 10, mcp=False),
                 CliCommand("rebuild", add_rebuild, None, "", 40, group="paper", actions={
                     "rebuild": McpAction("重建 rebuild*(paper|all_papers) 写缓存，可编译并通知",
                                          "指定 paper，默认 main，all 取该论文全部文档。all_papers 重建所有论文。", {"paper": "demo"})}),
                 CliCommand("sync-reader", add_sync, None, "", 41, mcp=False),
                 CliCommand("note", add_note, None, "", 80, group="note", actions={
                     "list": McpAction("批注 list(paper)"),
                     "show": McpAction("show(paper,id)"),
                     "add": McpAction("add*(paper,para,text) AI 传 by≤40 字，省略为 user"),
                     "edit": McpAction("edit*(paper,id) 限本轮"),
                     "delete": McpAction("delete*确认(paper,id) 限本轮"),
                     "accept": McpAction("accept*(paper,id) 关整串"),
                     "followup": McpAction("followup*(paper,id,text) 重开根")}),
                 CliCommand("round", add_round, None, "", 85, group="round", actions={
                     "list": McpAction("轮次 list(paper)"),
                     "submit": McpAction("submit*确认(paper) 记快照并开新轮")}),
                 CliCommand("reads", add_reads, None, "", 86, group="reads", actions={
                     "list": McpAction("已读 list(paper)"),
                     "mark": McpAction("mark*(paper,paras|all) 记快照", example={"paras": ["intro-01"]}),
                     "unmark": McpAction("unmark*(paper,paras) 取消已读")}),
                 CliCommand("ui", add_ui, None, "", 88, group="ui", actions={
                     "clients": McpAction("遥控页面 clients()"), "layout": McpAction("layout()"),
                     "open": McpAction("open*(app)"), "goto": McpAction("goto*(paper,para)"),
                     "workspace": McpAction("workspace*(n) 可绑定"),
                     "close-workspace": McpAction("close-workspace*(n) 关闭全部窗口并解绑"),
                     "focus": McpAction("focus*(window)"), "close": McpAction("close*(window)"),
                     "view": McpAction("view*(window,view)"),
                     "briefs": McpAction("briefs*() 打开简报")}),
                 CliCommand("brief", add_brief, None, "", 89, group="brief", actions={
                     "list": McpAction("简报 list([session,state])"),
                     "get": McpAction("get(id) 读全文与版本号"),
                     "set": McpAction("set*(id,session,file|data[,if_version])",
                                      "新建简报不传 if_version；覆盖已有简报须传当前 version 且 session 匹配。file 传文件路径，或用 data 传 JSON 字符串。",
                                      {"id": "demo-brief", "session": "agent-1", "data": '{"title":"进展","state":"running"}'}),
                     "update": McpAction("update*(id,session,if_version,file|data)",
                                         "只合并给出的字段，值为 null 删除对应字段，未给 updated 自动填当前 UTC 时间。",
                                         {"id": "demo-brief", "session": "agent-1", "if_version": 1, "data": '{"state":"waiting"}'}),
                     "delete": McpAction("delete*(id,session,if_version) 限本会话"),
                     "add-image": McpAction("add-image*(path) 图片入 assets 并返回引用"),
                     "inbox": McpAction("inbox(session) 待处理批注索引，再用 note.show(paper=_briefs,id) 读全文"),
                     "link": McpAction("link(paper|brief[,doc,para|note|round]) ",
                                       "生成站内 Markdown 链接，可直接粘贴进简报 detail 的 marglot: 站内 Markdown 链接。",
                                       {"paper": "demo", "para": "intro-01"})}),
                 CliCommand("links", add_links, None, "", 89, group="links", actions={
                     "list": McpAction("list() 目录", "发现当前启用插件的链接目录。"),
                     "describe": McpAction("describe([kind]) 参数", "查看目标路径、查询参数和片段。"),
                     "make": McpAction("make(kind,data|file|field) 生成链接", "只读生成短链接、网页地址与 Markdown。"),
                     "check": McpAction("check(raw[,base]) 校验链接", "只读校验并规范化已有链接。")}),
                 CliCommand("list", add_list, None, "", 90, group="paper", actions={"list": McpAction("选论文与文档 list()")}),
                 CliCommand("tasks", tasks.parser, None, "", 90, group="system", actions={
                     "tasks": McpAction("tasks*(paper,data)", "省略 data 列任务。JSON 字符串内 action 为 show/claim/progress/block/pause/resume/submit。"
                                        "写入需 id、revision、assignee，提交用 text 或 artifacts，用户在界面验收。",
                                        fields=("paper", "data"))}),
                 CliCommand("doctor", add_doctor, None, "", 91, group="system", actions={"doctor": McpAction("doctor()")}),
                 CliCommand("init-config", add_init_config, None, "", 91, group="system", actions={
                     "init-config": McpAction("init-config() write* 新建配置，已有拒写")}),
                 CliCommand("plugins", add_plugins, None, "", 92, group="system", actions={"plugins": McpAction("plugins() 插件", fields=("id",))}),
                 CliCommand("migrate-langs", add_migrate_langs, None, "", 92, group="system", mcp=False),
                 CliCommand("upgrade", add_upgrade, None, "", 93, mcp=False),
                 CliCommand("mcp", add_mcp, None, "", 95, mcp=False))


def preparse(argv: list[str] | None) -> argparse.Namespace:
    """在构造完整解析器之前先读出 --config / --repo（子命令前后都可以写，也接受 --config=…）。"""
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--config", type=Path, default=None)
    pre.add_argument("--repo", type=Path, default=None)
    known, _ = pre.parse_known_args(sys.argv[1:] if argv is None else argv)
    return known


def plugin_table(argv: list[str] | None) -> dict:
    """主配置的 [plugins] 叠加用户开关，决定命令行上有哪些插件子命令。

    显式给了 --config 而读不到时报错（PluginError），不悄悄退回默认集合——否则那份配置点名的第三方插件的
    子命令会变成“无效的选择”；没给 --config 时默认配置读不到则为空表，即内置默认集合。"""
    known = preparse(argv)
    try:
        return plugin_settings.table_for(configmod.load(known.config, known.repo))
    except (OSError, ValueError, KeyError) as exc:
        if known.config is not None:
            raise PluginError(f"读取配置 {known.config} 失败：{exc}") from None
        return {}


class _VersionAction(argparse.Action):
    def __init__(self, option_strings, dest=argparse.SUPPRESS, default=argparse.SUPPRESS, help="显示当前版本并退出"):
        super().__init__(option_strings=option_strings, dest=dest, default=default, nargs=0, help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        print(f"{branding.PACKAGE} {update_check.version_label()}")
        parser.exit()


def build_parser(table: dict | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=branding.PACKAGE, description=f"{branding.APP_NAME}：{branding.APP_TAGLINE}",
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    parser.add_argument("-V", "--version", action=_VersionAction)
    # 子命令之前的 --config / --repo（帮助里不列出，与子命令上的同名参数等价）。
    parser.add_argument("--config", dest="global_config", type=Path, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--repo", dest="global_repo", type=Path, default=None, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    # 插件提供的子命令与 serve 参数（解析时登记全部内置插件与 --config 点名的第三方插件；
    # 是否启用在 main 里按同一份配置的 [plugins] 判断）。
    parse_host = parser_host(table)
    serve = None
    for cmd in sorted([*CORE_COMMANDS, *parse_host.commands().values()], key=lambda c: c.order):
        made = cmd.add_parser(sub, add_common)
        if cmd.name == "serve":
            serve = made
    for add in parse_host.serve_args():
        add(serve)
    return parser


def parser_host(table: dict | None = None) -> PluginHost:
    """全部内置插件（加上 [plugins] enable 点名的第三方插件）都启用的宿主，只用于构造命令行解析器。"""
    plugins = available_plugins(builtin_plugins(), table)
    return PluginHost(plugins, {"enable": [p.name for p in plugins if not p.default]})


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        table = plugin_table(argv)
        parse_host = parser_host(table)
    except PluginError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    args = build_parser(table).parse_args(argv)
    if args.command == "upgrade":
        return run_upgrade(args)
    args.config = getattr(args, "config", None) or args.global_config
    args.repo = getattr(args, "repo", None) or args.global_repo
    code = _run_command(args, parse_host, raw_argv=raw_argv)
    update_check.maybe_notify_cli(args.command, is_json=bool(getattr(args, "json", False)))
    return code


def _run_command(args, parse_host: PluginHost, *, raw_argv: list[str] | None = None) -> int:
    try:
        cfg = configmod.load(args.config, args.repo)
        path = plugin_settings.settings_path(cfg)
        values = plugin_settings.read(path)
        table = plugin_settings.overlay(cfg.extra.get("plugins", {}), values)
        host = PluginHost(available_plugins(builtin_plugins(), table), table)
        storemod.CLI_OPENER = host.hook("store.open")
        plugin_cmd = parse_host.commands().get(args.command)
        if plugin_cmd is not None and plugin_cmd.plugin not in host.enabled:
            raise PluginError(f"命令 {args.command} 属于插件 {plugin_cmd.plugin}，它在 config.toml 的 [plugins] 中未启用")
        if args.command == "mcp":
            from .mcp import serve_stdio

            return serve_stdio(args)
        if args.command == "plugins":
            if args.operation == "list":
                if args.plugin_name or args.yes:
                    raise ValueError("查询单个插件请用 plugins --id NAME")
                return list_plugins(host, args)
            if args.id or not args.plugin_name:
                raise ValueError("用法：plugins enable|disable NAME [--yes]")
            change = plugin_settings.plan(host, args.plugin_name, args.operation == "enable")
            if change["confirm"] and not args.yes:
                raise ValueError(change["message"] + "\n确认以上变更后加 --yes 重试。")
            if change["changes"]:
                from .server import create_app

                # 与网页一样，先预检宿主和全部路由。登记失败不能留下使下次启动失败的配置。
                try:
                    candidate = create_app(cfg, state_root=args.state_dir, plugin_overrides={**values, **change["changes"]})
                except Exception as exc:
                    raise PluginError(f"插件设置未更新：{exc}") from exc
                host = candidate.state.plugins
                plugin_settings.save(path, values, change["changes"])
            print(compact({"changes": change["changes"], "enabled": host.enabled, "settings": str(path)}))
            return 0
        if args.command == "doctor":
            compiler = parse_host.hook_owners("doc.compile")[0]
            return run_doctor(args, cfg, compiler, host)
        if args.command == "init-config":
            return run_init_config(cfg, args)
        if args.command == "list":
            if args.json:
                out = []
                for paper in cfg.papers:
                    docs, info = paper.docs()
                    out.append({"id": paper.id, "dir": paper.name, "name": paper.display_name, "source": paper.source,
                                "declared": info["declared"], "errors": info["errors"],
                                "docs": [d.as_dict(cfg.repo) for d in docs]})
                print(json.dumps({"papers": out}, ensure_ascii=False, indent=2))
                return 0
            for paper in cfg.papers:
                docs, info = paper.docs()
                print(f"{paper.id}\t{paper.name}\t{paper.source}\t"
                      f"{'声明' if info['declared'] else '自动猜测'}：" + "，".join(
                          f"{d.id}({'/'.join(d.langs())})" for d in docs))
                for error in info["errors"]:
                    print(f"  警告：{error}")
            return 0
        if args.command == "rebuild" and args.compile and host.hook("doc.compile") is None:
            owner = "、".join(parse_host.hook_owners("doc.compile")) or "提供钩子 doc.compile 的插件"
            raise PluginError(f"--compile 需要插件 {owner}（钩子 doc.compile），它在 config.toml 的 [plugins] 中未启用")
        if args.command == "ui":
            return run_ui(cfg, args)
        if args.command == "tasks":
            return tasks.run(cfg, args, host)
        if args.command == "links":
            return run_links(cfg, args, host)
        if args.command == "brief":
            return run_brief(cfg, args, host)
        if args.command == "rebuild" and args.all_papers:
            return rebuild_all(cfg, args, host)
        if args.command in ("serve",) and not args.paper:
            if not cfg.papers:
                raise KeyError(f"在 {cfg.repo} 下没有可用的论文（可用 --repo 指定论文仓库，或在论文仓库目录里运行）")
            paper = cfg.papers[0]
        elif not args.paper:
            raise KeyError("需要 --paper")
        elif args.paper == briefsmod.BRIEFS_PAPER_ID and args.command in ("note", "reply"):
            paper = briefsmod.briefs_paper(cfg)
        else:
            paper = cfg.paper(args.paper)
        if args.command == "migrate-langs":
            return run_migrate(cfg, paper, args)
        if args.command == "serve":
            return serve(cfg, paper, args, raw_argv=raw_argv)
        if args.command == "rebuild":
            return rebuild(cfg, paper, args, host)
        if args.command == "sync-reader":
            result = call(server_url(cfg, args.state_dir, paper=paper), f"papers/{paper.id}/sync", {})
            message = "已通知阅读页同步" if result["changed"] else "这批稿件已通知阅读页同步"
            return emit(f"{paper.id}：{message}")
        args.mcp_instructions = host.mcp_instructions
        args.receipt = host.receipt
        if args.command == "note":
            return run_note(cfg, paper, args)
        if args.command == "round":
            return run_round(cfg, paper, args, host)
        if args.command == "reads":
            return run_reads(cfg, paper, args)
        if plugin_cmd is not None:
            return host.commands()[args.command].run(cfg, paper, args)
    except (KeyError, ValueError, StoreError, FileNotFoundError, OSError) as exc:
        message = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
        print(f"错误：{message}", file=sys.stderr)
        return 2
    return 0


def port_free(host: str, port: int) -> bool:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def wait_port_free(host: str, port: int, timeout: float = 5.0) -> bool:
    """等待旧监听端口释放（SO_REUSEADDR），避免原地 execv 后新进程绑定失败。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_free(host, port):
            return True
        time.sleep(0.05)
    return port_free(host, port)


def restart_command(raw_argv: list[str], actual_port: int, requested_port: int, *,
                    python: str | None = None, prog: str | None = None) -> tuple[str, list[str]]:
    """构造原地重启（os.execv）的解释器与参数；原参数全部保留，--next-free 顺延过端口时锁定原实际端口。"""
    exe = python or upgrade.installed_python()
    args = list(raw_argv)
    if actual_port != requested_port:
        cleaned = []
        skip_next = False
        for item in args:
            if skip_next:
                skip_next = False
                continue
            if item == "--port":
                skip_next = True
                continue
            if item.startswith("--port="):
                continue
            cleaned.append(item)
        args = [*cleaned, "--port", str(actual_port)]
    script = Path(sys.argv[0] if prog is None else prog)
    if script.name == "review" and script.is_file():
        return exe, [exe, str(script.resolve()), *args]
    return exe, [exe, "-m", branding.PACKAGE, *args]


def serve(cfg, paper, args, *, raw_argv: list[str] | None = None) -> int:
    import uvicorn

    from .server import check_host, create_app, server_config, write_server_file

    host = check_host(args.host or cfg.host)
    requested_port = args.port or cfg.port
    port = requested_port
    if not port_free(host, port):
        if not args.next_free:
            print(f"错误：端口 {port} 已被占用（可加 --next-free 自动顺延）", file=sys.stderr)
            return 2
        for candidate in range(port + 1, port + 21):
            if port_free(host, candidate):
                port = candidate
                break
        else:
            print("错误：找不到空闲端口", file=sys.stderr)
            return 2
    # 插件登记的 serve 参数原样作为宿主运行参数交给插件（ctx.options）。
    core = {"command", "config", "repo", "state_dir", "paper", "port", "host", "next_free", "global_config", "global_repo"}
    options = {k: v for k, v in vars(args).items() if k not in core}
    app = create_app(cfg, paper.id, args.state_dir, **options)
    server = uvicorn.Server(server_config(app, host, port))
    restart_requested = threading.Event()

    def request_restart(_version: str) -> None:
        restart_requested.set()
        # 留出短暂窗口让 SSE 把“正在重启”事件刷给浏览器，再主动结束 SSE 并退出 uvicorn 释放端口。
        time.sleep(0.2)
        app.close_sse_clients()
        server.should_exit = True

    app.upgrader.set_restart_handler(request_restart)
    server_files = [p.state_dir(args.state_dir) / "server.json" for p in cfg.papers]
    for path in server_files:
        write_server_file(path, host, port)
    shown = f"[{host}]" if ":" in host else host
    print(f"{branding.APP_NAME_ZH}服务：http://{shown}:{port}/  （默认论文 {paper.name}）", flush=True)
    print(f"远程查看：ssh -L {port}:127.0.0.1:{port} <本机主机名>，再在浏览器打开 http://127.0.0.1:{port}/", flush=True)
    try:
        server.run()
    finally:
        for path in server_files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("port") == port:
                    path.unlink()
            except (OSError, ValueError):
                pass
    if restart_requested.is_set():
        wait_port_free(host, port, timeout=5.0)
        exe, exec_argv = restart_command(list(sys.argv[1:] if raw_argv is None else raw_argv), port, requested_port)
        print(f"正在重启{branding.APP_NAME_ZH}服务…", flush=True)
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(exe, exec_argv)
    return 0


def build_doc(cfg, paper, state_dir: Path | None, base: str | None = None, supp: bool = False,
              doc: str | None = None):
    """旧入口（实现已移到核心 marglot.document.build_doc，插件请直接用那里的）。"""
    from .document import build_doc as impl

    return impl(cfg, paper, state_dir, base, supp, doc)


def list_plugins(host, args) -> int:
    plugins = host.describe()
    active = {p["name"] for p in plugins}
    plugins.extend({**item, "commands": []} for item in plugin_settings.catalog(host) if item["name"] not in active)
    plugins.sort(key=plugin_settings.sort_key)
    if args.id is not None:
        plugin = next((p for p in plugins if p["name"] == args.id), None)
        if not plugin:
            raise ValueError(f"没有插件 {args.id}")
        out = {**plugin, "tools": tools.declared().get(args.id, [])}
        return emit(compact(out) + "\n", hint="用 --id NAME 查看单插件。")
    if args.json or os.environ.get("MARGLOT_CALLER") == "mcp":
        out = {
            "enabled": host.enabled,
            "plugins": [
                {k: p[k] for k in ("name", "display_name", "enabled", "source", "tier", "category", "commands")}
                for p in plugins
            ],
        }
        out["nextSteps"] = [read_step(args, "system", "plugins", id=plugins[0]["name"])]
        return emit(compact(out) + "\n", hint="用 --id NAME 查看单插件。")
    sections = [
        ("官方 · 基础", [p for p in plugins if p["source"] == "official" and p["tier"] == "base"]),
        ("官方 · 扩展", [p for p in plugins if p["source"] == "official" and p["tier"] == "extension"]),
        ("第三方", [p for p in plugins if p["source"] == "third-party"]),
    ]
    lines: list[str] = []
    for title, items in sections:
        if lines:
            lines.append("")
        if not items:
            lines.append(f"{title}（无已安装）")
            continue
        lines.append(f"{title}（{sum(1 for p in items if p['enabled'])}/{len(items)} 已启用）")
        seen_cats = list(dict.fromkeys(p["category"] for p in items))
        for cat in seen_cats:
            lines.append(f"  [{cat}]")
            for p in items:
                if p["category"] != cat:
                    continue
                mark = "x" if p["enabled"] else " "
                label = f" {p['display_name']}" if p.get("display_name") and p["display_name"] != p["name"] else ""
                lines.append(f"    [{mark}] {p['name']}{label} — {p['summary']}")
    return emit("\n".join(lines) + "\n", hint="用 --id NAME 查看单插件，--json 输出结构化数据。")


def rebuild(cfg, paper, args, host: PluginHost) -> int:
    targets = [d.id for d in paper.docs()[0]] if args.all else [paper.doc(args.doc).id]
    return rebuild_batch(cfg, [(paper, did) for did in targets], args, host)


def rebuild_all(cfg, args, host: PluginHost) -> int:
    targets = [(p, doc.id) for p in cfg.papers for doc in p.docs()[0]]
    return rebuild_batch(cfg, targets, args, host)


def rebuild_batch(cfg, targets, args, host) -> int:
    lines, completed, steps = [], [], []
    for paper, did in targets:
        if rebuild_one(cfg, paper, did, args, host, lines, steps) == 0:
            completed.append(f"{paper.id}/{did} {paper.state_dir(args.state_dir) / 'cache'}")
    hint = (f"已重建 {len(completed)} 份（{', '.join(completed)}），请读取所列缓存目录下的统计和文档。"
            "单份可用 --paper 和 --doc 定位，勿自动重试。")
    text = navigated("".join(line + "\n" for line in lines), steps, args)
    return emit(text, code=int(len(completed) != len(targets)), hint=hint)


def compile_summary(compiled):
    if not compiled or compiled.get("skipped"):
        return compiled
    return {"ok": compiled["ok"], "seconds": compiled["seconds"],
            "langs": {lang: {k: info[k] for k in ("ok", "exit", "log")}
                      for lang, info in compiled["langs"].items()}}


def render_counts(stats):
    return {"unknown_macros": stats["unknown_macros"], "unknown_envs": sum(stats["unknown_envs"].values()),
            **{k: len(stats[k]) for k in ("unresolved_refs", "unresolved_cites", "refs_from_source", "ref_mismatch")},
            "table_fallbacks": stats["table_fallbacks"]}


def rebuild_one(cfg, paper, did: str, args, host: PluginHost, lines: list[str], steps: list[dict]) -> int:
    from .server import summary

    state_dir = paper.state_dir(args.state_dir)
    compiled = None
    if args.compile:
        compiled = host.hook("doc.compile")(paper, paper.doc(did), state_dir)
        if compiled.get("skipped"):
            print(f"{paper.name}/{did}：未编译（{compiled['reason']}）", file=sys.stderr)
        elif not compiled["ok"]:
            for lang, info in compiled["langs"].items():
                if not info["ok"]:
                    print(f"{paper.name}/{did} [{lang}] 编译失败（退出码 {info['exit']}），日志 {info['log']}",
                          file=sys.stderr)
    supp = bool(args.supp) and did == "main"
    try:
        state, built = build_doc(cfg, paper, args.state_dir, args.base, supp, did)
    except Exception as exc:  # noqa: BLE001
        print(f"错误：{paper.name}/{did} 解析失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        if args.json:
            lines.append(compact({"paper": paper.id, "doc": did, "error": str(exc), "compile": compile_summary(compiled)}))
        return 1
    # 插件字段写入缓存，文字说明只用于非 JSON 输出。
    reports = [report(state, built, args) for report in state.plugins.hooks("doc.rebuilt")]
    extra_fields = {k: v for r in reports for k, v in (r.get("fields") or {}).items()}
    extra_lines = [line for r in reports for line in (r.get("lines") or [])]
    cache = state_dir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    suffix = "" if did == "main" else f"-{did}"
    document_path = cache / f"document{suffix}.json"
    stats_path = cache / f"stats{suffix}.json"
    document_path.write_text(json.dumps(built.doc, ensure_ascii=False), encoding="utf-8")
    stats = built.stats
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    base = built.doc["header"]["base"]
    report_path = cache / f"report{suffix}.json"
    report = {**extra_fields, "compile": compiled, "base": base}
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    notified = notify_server(state_dir, paper.id, args.base, supp, did)
    sync = stats["sync_check"]
    receipt = host.receipt("rebuild", paper, args)
    if args.json:
        result = {"paper": paper.id, "doc": did, "summary": summary(stats)}
        lines.append(compact({**result, "base": {"short": base["short"]}, "notified": notified,
                              "compile": compile_summary(compiled),
                              "sync": {"ok": sync["ok"], "warnings": sum(sync["warnings"].values())},
                              "render": {lang: render_counts(stats["render"][lang]) for lang in stats["render"]},
                              "cache": {"stats": str(stats_path), "document": str(document_path),
                                        "report": str(report_path)}, **receipt}))
        return 0
    steps.extend(step for step in receipt.get("nextSteps", []) if step not in steps)
    label = paper.name if did == "main" else f"{paper.name}/{did}"
    per_lang = "，".join(f"{lang} {n} 段" for lang, n in stats["blocks"].items())
    lacking = "，".join(f"{lang} 缺 {len(ids)}" for lang, ids in stats["missing"].items() if ids)
    lines.append(f"{label}：{per_lang}，对齐 {stats['aligned']}" + (f"，{lacking}" if lacking else ""))
    for lang in stats["render"]:
        r = stats["render"][lang]
        lines.append(f"  [{lang}] 未识别宏 {r['unknown_macros']} {r['unknown_macro_names'] or ''}；未识别环境 {r['unknown_envs'] or 0}；未解析引用 {len(r['unresolved_refs'])}；"
                     f"未解析引文 {len(r['unresolved_cites'])}；按源码推算的标签 {len(r['refs_from_source'])}；"
              f"编号与源码不一致 {len(r['ref_mismatch'])}；表格降级为源码 {r['table_fallbacks']}")
    lines.append(f"  对比基准 {base['ref']}（{base['short']}）：本轮修改 {stats['changed']} 处，删除 {stats['deleted']} 段"
                 + (f"；{base['note']}" if base.get("note") else ""))
    if sync.get("error") == "本文档未参与同步检查":
        lines.append("  同步检查：本文档未参与")
    else:
        lines.append(f"  同步检查：{'可用' if sync['ok'] else '不可用'}，退出码 {sync['exit']}，告警 {dict(sync['warnings'])}")
    lines.extend(extra_lines)
    if compiled and not compiled.get("skipped"):
        lines.append(f"  编译：{'成功' if compiled['ok'] else '失败'}，{compiled['seconds']} s")
    lines.append(f"  快照：{cache / f'document{suffix}.json'}；" + ("已通知运行中的服务" if notified else "未发现运行中的服务"))
    return 0


def notify_server(state_dir: Path, pid: str, base: str | None, supp: bool, doc: str | None = None) -> bool:
    path = state_dir / "server.json"
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    host = info.get("host", "127.0.0.1")
    host = f"[{host}]" if ":" in host else host
    query = []
    if base:
        query.append("base=" + urllib.request.quote(base, safe=""))
    if supp:
        query.append("supp=1")
    if doc and doc != "main":
        query.append("doc=" + urllib.request.quote(doc, safe=""))
    url = f"http://{host}:{info.get('port')}/api/papers/{pid}/rebuild" + ("?" + "&".join(query) if query else "")
    request = urllib.request.Request(url, method="POST", data=b"{}",
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False
