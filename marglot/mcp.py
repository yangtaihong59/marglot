"""MCP 服务（stdio）：命令行注册表里的每个命令自动成为一个 MCP 工具。

工具清单不逐个手写：遍历核心命令与已启用插件命令的 argparse 定义，把参数转成 JSON Schema
（位置参数与 required 选项为必填；choices → enum；store_true → boolean；append → 数组；默认值照抄），
嵌套子命令（如 ``note add``）各成一个工具（``note_add``）。调用工具等价于运行对应的命令行
``python -m marglot <命令> …``（子进程），返回其标准输出；退出码非零时 ``isError`` 为真并附上标准错误。
``CliCommand.mcp`` 为 False 的长驻命令（serve、mcp 本身）不暴露。

协议只用到 MCP 的一小部分（initialize、ping、tools/list、tools/call），按 JSON-RPC 2.0 每行一条消息
在 stdin / stdout 上收发，不依赖 MCP SDK。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import branding, tools
from . import config as configmod
from .plugins import PluginHost, available_plugins

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")  # 支持的协议版本，新的在前
COMMON = ("config", "repo", "state_dir")  # add_common 的参数：未给时取 mcp 服务启动时的值
PACKAGE_ROOT = Path(__file__).resolve().parents[1]
CALL_TIMEOUT = 3600  # 秒；rebuild --compile 等较慢的命令也在此内


def _subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _helps(parser: argparse.ArgumentParser) -> dict[str, str]:
    """子命令名 → add_parser 时给的 help。"""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return {a.dest: a.help or "" for a in action._choices_actions}
    return {}


def _json_default(value):
    return str(value) if isinstance(value, Path) else value


def _schema_type(action: argparse.Action) -> dict:
    if action.type is int:
        return {"type": "integer"}
    if action.type is float:
        return {"type": "number"}
    return {"type": "string"}


def arg_schema(action: argparse.Action) -> dict:
    """一个 argparse 参数 → JSON Schema 属性。"""
    if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
        prop = {"type": "boolean", "default": bool(action.default)}
    elif isinstance(action, argparse._AppendAction) or action.nargs in ("*", "+") or isinstance(action.nargs, int):
        item = _schema_type(action)
        if action.choices:
            item["enum"] = list(action.choices)
        prop = {"type": "array", "items": item}
    else:
        prop = _schema_type(action)
        if action.choices:
            prop["enum"] = [_json_default(c) for c in action.choices]
        if action.default not in (None, argparse.SUPPRESS):
            prop["default"] = _json_default(action.default)
    if action.help:
        prop["description"] = action.help
    return prop


def _arguments(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    return [a for a in parser._actions
            if not isinstance(a, (argparse._HelpAction, argparse._SubParsersAction)) and a.help != argparse.SUPPRESS]


def parser_schema(parser: argparse.ArgumentParser) -> dict:
    """一个（叶子）子命令解析器 → MCP 工具的 inputSchema。属性名取 argparse 的 dest。"""
    props, required = {}, []
    for action in _arguments(parser):
        props[action.dest] = arg_schema(action)
        if not action.option_strings or action.required:
            required.append(action.dest)
    schema = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def walk(parser: argparse.ArgumentParser, path: tuple[str, ...], help_text: str):
    """展开嵌套子命令：产出 (命令路径, 叶子解析器, 说明)。"""
    children = _subparsers(parser)
    if not children:
        yield path, parser, help_text
        return
    helps = _helps(parser)
    for name, child in children.items():
        yield from walk(child, (*path, name), helps.get(name, ""))


class Toolbox:
    """按 config.toml 的 [plugins] 生成工具清单，并把工具调用转成命令行参数。"""

    def __init__(self, config: Path | None = None, repo: Path | None = None, state_dir: Path | None = None):
        from . import cli

        self.defaults = {"config": config, "repo": repo, "state_dir": state_dir}
        table = configmod.load(config, repo).extra.get("plugins", {})
        enabled = PluginHost(available_plugins(cli.builtin_plugins(), table), table).commands().values()
        exposed = {c.name for c in (*cli.CORE_COMMANDS, *enabled) if c.mcp}
        root = cli.build_parser(table)
        helps = _helps(root)
        self.tools: dict[str, dict] = {}
        for name, sub in _subparsers(root).items():
            if name not in exposed:
                continue
            for path, leaf, text in walk(sub, (name,), helps.get(name, "")):
                tool = "_".join(path).replace("-", "_")
                self.tools[tool] = {"path": path, "parser": leaf,
                                    "spec": {"name": tool, "title": f"{branding.PACKAGE} {' '.join(path)}",
                                             "description": text or " ".join(path),
                                             "inputSchema": parser_schema(leaf)}}

    def list(self) -> list[dict]:
        return [t["spec"] for t in self.tools.values()]

    def argv(self, name: str, arguments: dict) -> list[str]:
        """工具调用 → 命令行参数（位置参数按定义顺序在前，选项在后）。"""
        tool = self.tools.get(name)
        if tool is None:
            raise KeyError(f"没有工具 {name}")
        arguments = dict(arguments or {})
        for key in COMMON:
            if arguments.get(key) is None and self.defaults[key] is not None:
                arguments[key] = str(self.defaults[key])
        actions = {a.dest: a for a in _arguments(tool["parser"])}
        unknown = sorted(set(arguments) - set(actions))
        if unknown:
            raise ValueError(f"工具 {name} 没有参数：{', '.join(unknown)}")
        positional, options = [], []
        for dest, action in actions.items():
            value = arguments.get(dest)
            if value is None:
                continue
            if not action.option_strings:
                positional.append(str(value))
            elif isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
                if bool(value) != bool(action.default):
                    options.append(action.option_strings[-1])
            elif isinstance(action, argparse._AppendAction) or action.nargs in ("*", "+") or isinstance(action.nargs, int):
                values = value if isinstance(value, list) else [value]
                if isinstance(action, argparse._AppendAction):
                    for v in values:
                        options += [action.option_strings[-1], str(v)]
                elif values:
                    options += [action.option_strings[-1], *map(str, values)]
            else:
                options += [action.option_strings[-1], str(value)]
        return [*tool["path"], *positional, *options]

    def call(self, name: str, arguments: dict) -> dict:
        """运行对应的命令行命令（子进程，避免命令本身或外部工具的输出混进协议流）。"""
        argv = self.argv(name, arguments)
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(PACKAGE_ROOT), env.get("PYTHONPATH", "")) if p)
        proc = tools.run("core", [sys.executable, "-m", branding.PACKAGE, *argv], cwd=PACKAGE_ROOT, env=env,
                         timeout=CALL_TIMEOUT)
        content = [{"type": "text", "text": proc.stdout}]
        if proc.stderr.strip():
            content.append({"type": "text", "text": "stderr:\n" + proc.stderr})
        return {"content": content, "isError": proc.returncode != 0}


def handle(box: Toolbox, message: dict) -> dict | None:
    """处理一条 JSON-RPC 消息；通知（无 id）不回复。"""
    mid = message.get("id")
    method = message.get("method")
    params = message.get("params") or {}

    def ok(result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code: int, text: str) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if mid is None:
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        from . import __version__

        return ok({"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": branding.PACKAGE, "title": branding.APP_NAME, "version": __version__},
                   "instructions": f"{branding.APP_NAME}：每个工具对应一条命令行命令 python -m {branding.PACKAGE} …，"
                                   "返回它的标准输出。"})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": box.list()})
    if method == "tools/call":
        try:
            return ok(box.call(params.get("name"), params.get("arguments") or {}))
        except (KeyError, ValueError) as exc:
            return err(-32602, exc.args[0] if exc.args else str(exc))
    return err(-32601, f"不支持的方法：{method}")


def serve_stdio(args, stdin=None, stdout=None) -> int:
    box = Toolbox(args.config, args.repo, args.state_dir)
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON 无法解析"}}
        else:
            if isinstance(message, dict):
                reply = handle(box, message)
            else:
                reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "请求必须是 JSON 对象"}}
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False, default=_json_default) + "\n")
            stdout.flush()
    return 0
