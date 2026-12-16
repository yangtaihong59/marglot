"""从当前启用插件的真实目标目录发现、生成和检查只读链接。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from .output import compact, emit

if TYPE_CHECKING:
    from .config import Config
    from .links import LinkCatalog
    from .plugins import PluginHost


def add_links(sub: argparse._SubParsersAction, add_common) -> None:
    """登记通用命令；目标字段由目录声明，不在解析器里列举类型。"""
    parser = sub.add_parser("links", help="发现、生成和检查当前插件注册的站内链接（只读）")
    actions = parser.add_subparsers(dest="action", required=True)
    for name, help_text in (("list", "列出当前可用目标类型"), ("describe", "查看目标参数声明"),
                            ("make", "按目录声明生成链接"), ("check", "检查短链接或本站网页地址")):
        item = actions.add_parser(name, help=help_text)
        add_common(item)
        item.add_argument("--json", action="store_true", help="结构化输出（MCP 默认使用）")
        if name == "describe":
            item.add_argument("kind", nargs="?", help="目录中的类型名；省略时查看全部")
        if name == "make":
            item.add_argument("kind", nargs="?", help="目录中的类型名；也可由 JSON 的 kind 提供")
            source = item.add_mutually_exclusive_group()
            source.add_argument("--data", help="目标 JSON 对象，字段按 describe 声明")
            source.add_argument("--file", help="读取目标 JSON 文件，- 表示标准输入")
            item.add_argument("--field", action="append", default=[], metavar="KEY=VALUE",
                              help="逐项提供插件声明的字段，可重复；同名字段不可重复")
        if name == "check":
            item.add_argument("raw", help="marglot: 短链接、?to=… 或本站完整网页地址")
        if name in ("make", "check"):
            item.add_argument("--base", default="", help="部署的 HTTP(S) 基址，用于生成和校验完整网页地址")
            item.add_argument("--label", help="可复制 Markdown 的显示文字")


def make_catalog(cfg: Config, args: argparse.Namespace, host: PluginHost) -> LinkCatalog:
    """复用已经按配置和用户开关构造的宿主。"""
    from .links import LinkCatalog
    from .server import Registry

    return LinkCatalog(Registry(cfg, args.state_dir, host))


def markdown_link(label: str, short: str) -> str:
    """转义 Markdown 显示文字；目标地址由目录负责规范编码。"""
    safe = label.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
    safe = " ".join(safe.splitlines())
    return f"[{safe}]({short})"


def _want_json(args: argparse.Namespace) -> bool:
    return args.json or os.environ.get("MARGLOT_CALLER") == "mcp"


def _target(args: argparse.Namespace) -> dict:
    if args.data is not None:
        raw = args.data
    elif args.file is not None:
        raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    else:
        raw = "{}"
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"目标 JSON 无法解析：{exc}") from None
    if not isinstance(data, dict):
        raise ValueError("目标必须是 JSON 对象")
    data = dict(data)
    for entry in args.field:
        key, sep, value = entry.partition("=")
        if not sep or not key:
            raise ValueError("--field 必须使用 KEY=VALUE 格式")
        if key in data:
            raise ValueError(f"目标字段重复：{key}")
        data[key] = value
    if args.kind:
        if "kind" in data and data["kind"] != args.kind:
            raise ValueError("类型名与 JSON 的 kind 不一致")
        data["kind"] = args.kind
    return data


def _failed(args: argparse.Namespace, reason: str) -> int:
    if _want_json(args):
        code = emit(compact({"ok": False, "reason": reason}) + "\n", code=2)
    else:
        code = 2
    print(f"错误：{reason}", file=sys.stderr)
    return code


def run_links(cfg: Config, args: argparse.Namespace, host: PluginHost) -> int:
    """只解析目标，不打开页面、执行命令或更改目标状态。"""
    catalog = make_catalog(cfg, args, host)
    types = catalog.describe()
    if args.action in ("list", "describe"):
        if args.action == "describe" and args.kind:
            selected = [item for item in types if item["kind"] == args.kind]
            if not selected:
                return _failed(args, "不支持的链接类型或插件未启用")
            payload = selected[0]
        else:
            selected, payload = types, {"types": types}
        if _want_json(args):
            return emit(compact(payload) + "\n")
        for item in selected:
            fields = "/".join("{" + field + "}" for field in item["path"])
            query = ", ".join(item["query"]) or "无"
            fragment = item.get("fragment") or "无"
            print(f"{item['kind']}\t{item['title']}\t{item['plugin']}\n"
                  f"  {item['kind']}/{fields}；可选查询：{query}；片段：{fragment}")
        return 0
    try:
        result = catalog.make(_target(args), args.base) if args.action == "make" else catalog.check(args.raw, args.base)
    except (ValueError, OSError) as exc:
        return _failed(args, str(exc))
    if not result.get("ok"):
        return _failed(args, result.get("reason") or "链接目标不可用")
    spec = next(item for item in types if item["kind"] == result["link"]["kind"])
    label = args.label or spec["title"]
    result = {**result, "label": label, "markdown": markdown_link(label, result["short"])}
    return emit(compact(result) + "\n" if _want_json(args) else result["markdown"] + "\n")
