"""MCP stdio 服务。领域清单、动作帮助与 CLI 转发共用启用命令的注册表。"""

from __future__ import annotations

import argparse
import json
import os
import sys
import shlex
from dataclasses import dataclass
from pathlib import Path

from . import branding, plugin_settings, tools
from . import config as configmod
from .output import compact
from .plugins import McpAction, PluginError, PluginHost, available_plugins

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
        if type(action) is argparse._StoreConstAction:
            prop = props.setdefault(action.dest, {"type": "string", "enum": []})
            prop["enum"].append(action.const)
        else:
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


@dataclass
class Route:
    path: tuple[str, ...]
    parser: argparse.ArgumentParser
    owner: str
    text: str
    meta: McpAction
    schema: dict


def routes(command, parser, text):
    """优先用注册项。普通叶子、嵌套命令与位置 action 均可零配置加入。"""
    leaves = {path: (leaf, help_text) for path, leaf, help_text in walk(parser, (), text)}
    declared = command.actions
    if not declared:
        declared = {}
        for path, (leaf, _) in leaves.items():
            choices = next((a.choices for a in _arguments(leaf) if a.dest == "action"), None)
            for choice in choices or ("",):
                name = "-".join((*path, choice) if choice else path) or "run"
                declared[name] = McpAction(path=path, choice=choice)
    for name, meta in declared.items():
        path = meta.path or (() if () in leaves else (name,))
        leaf, help_text = leaves[path]
        schema = parser_schema(leaf)
        props = schema["properties"]
        choice = props.pop("action", None)
        cli_path = (command.name, *path)
        if choice:
            cli_path += (meta.choice or name,)
        if meta.fields is not None:
            props = {k: props[k] for k in (*COMMON, *meta.fields) if k in props}
            schema["properties"] = props
        required = [k for k in schema.pop("required", []) if k in props]
        if required or meta.required:
            schema["required"] = [*required, *meta.required]
        yield name, Route(cli_path, leaf, command.plugin or "core", help_text, meta, schema)


def merge_property(key, props):
    types = {p["type"] for p in props}
    if len(types) != 1:
        raise PluginError(f"同组参数 {key} 类型冲突")
    result = {"type": props[0]["type"]}
    if "items" in props[0]:
        result["items"] = merge_property(key, [p["items"] for p in props])
    if all("enum" in p for p in props):
        result["enum"] = list(dict.fromkeys(v for p in props for v in p["enum"]))
    if "default" in props[0] and all(p.get("default") == props[0]["default"] for p in props):
        result["default"] = props[0]["default"]
    return result


def descriptor(group, actions):
    fields = {}
    signatures = []
    for name, route in actions.items():
        for key, prop in route.schema["properties"].items():
            fields.setdefault(key, []).append(prop)
        if route.meta.signature:
            signatures.append(route.meta.signature)
        elif route.text not in signatures:
            signatures.append(route.text or name)
    props = {"action": {"type": "string", "enum": [*actions, "help"]}, "topic": {"type": "string"}}
    props.update({k: merge_property(k, values) for k, values in fields.items()})
    return {"name": group, "description": " ".join(signatures),
            "inputSchema": {"type": "object", "properties": props, "required": ["action"],
                            "additionalProperties": False}}


def sample(key, prop):
    if "enum" in prop:
        return prop["enum"][0]
    if prop["type"] == "array":
        return [sample(key, prop["items"])]
    if prop["type"] in ("integer", "number"):
        return 1
    return {"paper": "demo", "para": "intro-01", "paras": "intro-01", "app": "doc",
            "window": "w1", "text": "请核对"}.get(key, key)


class Toolbox:
    def __init__(self, config: Path | None = None, repo: Path | None = None, state_dir: Path | None = None,
                 paper: str | None = None):
        from . import cli

        self.defaults = {"config": config, "repo": repo, "state_dir": state_dir}
        self.cfg = configmod.load(config, repo)
        table = plugin_settings.table_for(self.cfg)
        self.paper = self.cfg.paper(paper) if paper else None
        self.host = PluginHost(available_plugins(cli.builtin_plugins(), table), table,
                               {"state_root": state_dir, "mcp_paper": self.paper})
        root = cli.build_parser(table)
        helps = _helps(root)
        parsers = _subparsers(root)
        self.groups: dict[str, dict[str, Route]] = {}
        for cmd in (*cli.CORE_COMMANDS, *self.host.commands().values()):
            if not cmd.mcp:
                continue
            group = cmd.group or cmd.name
            actions = self.groups.setdefault(group, {})
            for name, route in routes(cmd, parsers[cmd.name], helps.get(cmd.name, "")):
                if name == "help" or name in actions:
                    raise PluginError(f"{route.owner} 不能覆盖 {group}.{name}")
                actions[name] = route
        self.specs = self.list()

    def list(self, owners=None) -> list[dict]:
        result = []
        for group, routes in self.groups.items():
            actions = {a: r for a, r in routes.items() if owners is None or r.owner in owners}
            if actions:
                result.append(descriptor(group, actions))
        return result

    def instructions(self, owners=None) -> str:
        parts = [
            "先用 paper.list 确认论文与文档，多篇时请用户指定目标。note 查批注，round 查轮次，reads 查已读，"
            "brief 读写简报与查本会话批注(inbox，回复批注用 note(paper='_briefs'))，ui 遥控页面，system 查环境与插件。其他领域见清单。",
            "先查索引再按号读，已知目标可直达。nextSteps 各项可直接作 tools/call 参数。"
            "局部、摘要和首屏不能证明不存在。陌生动作先用 action=help，topic 指定动作。清单是并集，按动作传参。",
            "* 表示写入或界面变更，*确认 先征得用户明确同意。写前核对目标和权限，写后只读复查。"
            "看 isError 和 stderr，超限可能已写入，勿自动重试。",
            "当前用户要求优先于一般规则，作者规则优先于 Agent 记忆，论文倾向优先于全局。"
            "遵守权限与确认要求，未经同意不更新，作者锁定项不可改，提议写回须有来源批注。"]
        parts.extend(text for owner, text in self.host.mcp_fragments().items()
                     if text and (owners is None or owner in owners))
        if owners is None:
            parts.append(self.host.mcp_instructions(self.cfg))
            if self.paper:
                parts.append(f"当前论文 {self.paper.id}，论文指引仅用于该稿。")
                parts.append(self.host.mcp_instructions(self.cfg, self.paper))
            elif len(self.cfg.papers) == 1:
                parts.append(self.host.mcp_instructions(self.cfg, self.cfg.papers[0]))
        return "\n".join(filter(None, parts))

    def route(self, name, action):
        if name not in self.groups:
            raise KeyError(f"没有工具 {name}")
        if action not in self.groups[name]:
            raise ValueError(f"{name} 没有动作 {action}")
        return self.groups[name][action]

    def help(self, name, topic=None):
        if topic is None:
            return {"actions": {a: r.owner for a, r in self.groups[name].items()}}
        route = self.route(name, topic)
        schema = route.schema
        example = {k: sample(k, schema["properties"][k]) for k in schema.get("required", [])}
        example.update(route.meta.example)
        args = {"action": topic, **example}
        exclusive = [list(dict.fromkeys(a.dest for a in g._group_actions if a.dest in schema["properties"]))
                     for g in route.parser._mutually_exclusive_groups]
        return {"provider": route.owner, "signature": route.meta.signature,
                "help": " ".join(filter(None, (route.text, route.meta.help))),
                "parameters": schema, "mutuallyExclusive": [keys for keys in exclusive if len(keys) > 1],
                "example": {"name": name, "arguments": args},
                "cli": shlex.join(["python", "-m", branding.PACKAGE, *self.argv(name, args, defaults=False)])}

    def cli_hint(self, name, arguments):
        if arguments["action"] == "help":
            return [*self.route(name, arguments["topic"]).path, "--help"]
        return self.argv(name, arguments, defaults=False)

    def argv(self, name: str, arguments: dict, *, defaults=True) -> list[str]:
        arguments = dict(arguments or {})
        route = self.route(name, arguments.pop("action", None))
        actions = {a.dest: a for a in _arguments(route.parser) if a.dest in route.schema["properties"]}
        if defaults:
            for key, value in self.defaults.items():
                if key in actions and arguments.get(key) is None and value is not None:
                    arguments[key] = str(value)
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
            elif type(action) is argparse._StoreConstAction:
                flags = {a.const: a.option_strings[-1] for a in _arguments(route.parser) if a.dest == dest}
                options.append(flags[value])
            elif isinstance(action, argparse._AppendAction) or action.nargs in ("*", "+") or isinstance(action.nargs, int):
                values = value if isinstance(value, list) else [value]
                if isinstance(action, argparse._AppendAction):
                    for v in values:
                        options += [action.option_strings[-1], str(v)]
                elif values:
                    options += [action.option_strings[-1], *map(str, values)]
            else:
                options += [action.option_strings[-1], str(value)]
        return [*route.path, *positional, *options]

    def call(self, name: str, arguments: dict) -> dict:
        """运行对应的命令行命令（子进程，避免命令本身或外部工具的输出混进协议流）。"""
        if arguments.get("action") == "help":
            if set(arguments) - {"action", "topic"}:
                raise ValueError("help 只接受 topic")
            return {"content": [{"type": "text", "text": compact(self.help(name, arguments.get("topic")))}],
                    "isError": False}
        argv = self.argv(name, arguments)
        env = dict(os.environ, MARGLOT_CALLER="mcp")
        # 沿用启动目录查找 marglot.toml，同时让 -m 从包目录加载 Marglot。
        env["PYTHONSAFEPATH"] = "1"
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(PACKAGE_ROOT), env.get("PYTHONPATH", "")) if p)
        proc = tools.run("core", [sys.executable, "-m", branding.PACKAGE, *argv], env=env,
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

        try:
            instructions = box.instructions()
        except (ValueError, OSError) as exc:
            return err(-32603, str(exc))
        return ok({"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": branding.PACKAGE, "title": branding.APP_NAME, "version": __version__},
                   "instructions": instructions})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": box.specs})
    if method == "tools/call":
        try:
            return ok(box.call(params.get("name"), params.get("arguments") or {}))
        except (KeyError, ValueError) as exc:
            return err(-32602, exc.args[0] if exc.args else str(exc))
    return err(-32601, f"不支持的方法：{method}")


def serve_stdio(args, stdin=None, stdout=None) -> int:
    box = Toolbox(args.config, args.repo, args.state_dir, args.paper)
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
            stdout.write(compact(reply) + "\n")
            stdout.flush()
    return 0
