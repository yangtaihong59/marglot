# SPDX-License-Identifier: MPL-2.0

"""命令行列表分页与整份输出的字节上限。"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import stat
import sys

OUTPUT_LIMIT = 32 * 1024
PAGE_SIZE = 20


def add_page_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--limit", type=int, help=f"列表最多返回 N 条（默认 {PAGE_SIZE}，--full 默认不限）")
    parser.add_argument("--offset", type=int, default=0, help="列表跳过前 M 条")


def page(items: list, args: argparse.Namespace) -> list:
    """调用者先筛选，保留 len(items) 作为匹配数。"""
    if args.offset < 0:
        raise ValueError("--offset 不能为负数")
    limit = args.limit
    if limit is None:
        if args.full:
            return items[args.offset:]
        limit = PAGE_SIZE
    if limit <= 0:
        raise ValueError("--limit 必须为正整数")
    return items[args.offset:args.offset + limit]


def stdout_is_file() -> bool:
    try:
        return stat.S_ISREG(os.fstat(sys.stdout.fileno()).st_mode)
    except (AttributeError, OSError):  # 捕获输出的流可能没有文件描述符
        return False


def emit(text: str, *, full: bool = False, code: int = 0, hint: str = "") -> int:
    """一次交付含末尾换行的完整结果。超限时保留原有失败码。"""
    size = len(text.encode("utf-8"))
    if size > OUTPUT_LIMIT and not full and not stdout_is_file():
        print(f"输出 {size} 字节，超过上限 {OUTPUT_LIMIT} 字节。{hint}"
              "取全可预先加 --full（MCP 用 full=true）或在 shell 直接重定向到普通文件。", file=sys.stderr)
        return code or 3
    sys.stdout.write(text)
    return code


def compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def next_step(name: str, **arguments) -> dict:
    """可直接作为 tools/call 的 params。"""
    return {"name": name, "arguments": arguments}


def read_step(args, name: str, action: str, **selectors) -> dict:
    """只继承定位仓库的参数。各命令显式传入只读目标允许的选择器。"""
    scope = {key: str(value) for key in ("config", "repo", "state_dir", "paper")
             if (value := getattr(args, key, None)) is not None}
    return next_step(name, action=action, **scope, **{k: v for k, v in selectors.items() if v is not None})


def navigated(text: str, steps: list[dict], args: argparse.Namespace) -> str:
    """保留管道原文。交互终端用 MCP 同一份动作映射打印可复制的 CLI。"""
    if not steps:
        return text
    if os.environ.get("MARGLOT_CALLER") == "mcp":
        return compact({"text": text, "nextSteps": steps}) + "\n"
    if sys.stdout.isatty():
        from .mcp import Toolbox

        box = Toolbox(args.config, args.repo, args.state_dir)
        for step in steps:
            argv = box.cli_hint(**step)
            text += "下一步 " + shlex.join(["python", "-m", "marglot", *argv]) + "\n"
    return text


def continuation(args, name, items, total, **selectors) -> list[dict]:
    offset = args.offset + len(items)
    if not items or offset >= total:
        return []
    return [read_step(args, name, "list", **selectors, limit=args.limit or PAGE_SIZE, offset=offset)]


def paper_instructions(cfg, paper, args) -> dict:
    if os.environ.get("MARGLOT_CALLER") == "mcp" and len(cfg.papers) == 1:
        return {}
    text = args.mcp_instructions(cfg, paper)
    return {"instructions": text} if text else {}
