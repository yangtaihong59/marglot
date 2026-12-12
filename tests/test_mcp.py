"""MCP 入口：argparse → inputSchema 的转换、工具调用 → 命令行参数，以及 stdio 上的 initialize / tools/list / tools/call。

只用 tests/fixtures/demo-repo 的虚构稿件与临时批注库。"""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

import pytest

from marglot import cli, mcp


def test_arg_schema_covers_argparse_kinds():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("list", "show"))
    parser.add_argument("--paper", required=True, help="论文")
    parser.add_argument("--id", type=int)
    parser.add_argument("--ratio", type=float, default=0.5)
    parser.add_argument("--out", type=Path, default=Path("exports"))
    parser.add_argument("--print", dest="print_format", choices=("md", "json", "none"), default="none")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--tag", dest="tags", action="append", choices=("a", "b"))
    parser.add_argument("--files", nargs="+")
    parser.add_argument("--hidden", help=argparse.SUPPRESS)
    schema = mcp.parser_schema(parser)
    props = schema["properties"]
    assert schema["required"] == ["action", "paper"]
    assert schema["additionalProperties"] is False
    assert props["action"] == {"type": "string", "enum": ["list", "show"]}
    assert props["paper"] == {"type": "string", "description": "论文"}
    assert props["id"] == {"type": "integer"}
    assert props["ratio"] == {"type": "number", "default": 0.5}
    assert props["out"] == {"type": "string", "default": "exports"}
    assert props["print_format"] == {"type": "string", "enum": ["md", "json", "none"], "default": "none"}
    assert props["json"] == {"type": "boolean", "default": False}
    assert props["tags"] == {"type": "array", "items": {"type": "string", "enum": ["a", "b"]}}
    assert props["files"] == {"type": "array", "items": {"type": "string"}}
    assert "hidden" not in props and "help" not in props


@pytest.fixture
def demo_config(demo_cfg, tmp_path) -> Path:
    return tmp_path / "config.toml"  # demo_cfg 写好的、只登记 demo 一篇的配置


def test_tools_follow_command_registry(demo_config, tmp_path):
    box = mcp.Toolbox(demo_config, None, tmp_path / "state")
    names = [t["name"] for t in box.list()]
    # 核心与插件命令都在，嵌套子命令各成一个工具；长驻命令（serve、mcp）不在
    for name in ("list", "rebuild", "export", "reply", "dedupe", "init_docs", "note_list", "note_add", "note_show",
                 "note_edit", "note_delete", "note_accept", "note_followup", "round_list", "round_submit", "plugins", "ui_workspace", "ui_close_workspace"):
        assert name in names
    assert "serve" not in names and "mcp" not in names
    # 默认关闭的插件命令不暴露；配置启用后自动出现，插件不用写任何 MCP 代码
    assert "evidence" not in names
    demo_config.write_text(demo_config.read_text(encoding="utf-8").replace(
        "[[papers]]", '[plugins]\nenable = ["evidence"]\n\n[[papers]]', 1), encoding="utf-8")
    evidence = {t["name"]: t for t in mcp.Toolbox(demo_config).list()}["evidence"]
    assert evidence["inputSchema"]["properties"]["action"]["enum"][:3] == ["list", "show", "para"]
    assert set(evidence["inputSchema"]["required"]) == {"action", "paper"}
    export = next(t for t in box.list() if t["name"] == "export")
    assert export["inputSchema"]["properties"]["print_format"]["enum"] == ["md", "json", "none"]
    assert export["inputSchema"]["properties"]["include_ai_notes"]["type"] == "boolean"
    note_add = next(t for t in box.list() if t["name"] == "note_add")
    assert note_add["inputSchema"]["properties"]["by"]["type"] == "string"
    assert export["description"].startswith("导出批注")


def test_arguments_to_argv(demo_config, tmp_path):
    box = mcp.Toolbox(demo_config, None, tmp_path / "state")
    argv = box.argv("note_add", {"paper": "demo", "para": "intro-01", "text": "t", "tags": ["措辞", "逻辑"]})
    assert argv[:2] == ["note", "add"]
    assert argv[argv.index("--config") + 1] == str(demo_config)
    assert argv[argv.index("--state-dir") + 1] == str(tmp_path / "state")
    assert argv.count("--tag") == 2
    argv = box.argv("export", {"paper": "demo", "print_format": "json", "no_locations": True, "state_dir": "/x"})
    assert argv[argv.index("--print") + 1] == "json" and "--no-locations" in argv
    assert argv[argv.index("--state-dir") + 1] == "/x"  # 调用时给的优先于服务启动时的默认
    assert "--no-locations" not in box.argv("export", {"paper": "demo", "no_locations": False})
    with pytest.raises(ValueError, match="没有参数"):
        box.argv("export", {"paper": "demo", "bogus": 1})
    with pytest.raises(KeyError):
        box.argv("serve", {})


def rpc(box, mid, method, **params):
    return mcp.handle(box, {"jsonrpc": "2.0", "id": mid, "method": method, "params": params})


def call(box, name, **arguments):
    result = rpc(box, 1, "tools/call", name=name, arguments=arguments)["result"]
    return result, (json.loads(result["content"][0]["text"]) if not result["isError"] else None)


def test_tools_call_runs_the_cli(demo_config, tmp_path):
    box = mcp.Toolbox(demo_config, None, tmp_path / "state")
    _, note = call(box, "note_add", paper="demo", para="intro-01", text="这句再精简", quote="示例", tags=["措辞"])
    assert note["id"] == 1 and note["tags"] == ["措辞"] and note["round"] == 1
    _, listed = call(box, "note_list", paper="demo", status="open")
    assert [n["id"] for n in listed["annotations"]] == [1]
    _, submitted = call(box, "round_submit", paper="demo", note="第一轮")
    assert submitted["submitted"]["round"] == 1 and submitted["current"]["round"] == 2
    _, exported = call(box, "export", paper="demo", print_format="json", no_locations=True)
    assert exported["count"] == 1 and exported["round"] == 1
    _, replied = call(box, "reply", paper="demo", id=1, status="replied", reply="已改", by="tester")
    assert replied == {"id": 1, "status": "replied", "reply": "已改", "reply_by": "tester", "declined": False}
    _, followed = call(box, "note_followup", paper="demo", id=1, text="还要再短")
    assert [n["status"] for n in followed["thread"]] == ["open", "open"]
    _, accepted = call(box, "note_accept", paper="demo", id=1)
    assert {n["status"] for n in accepted["thread"]} == {"closed"}
    result, _ = call(box, "note_edit", paper="demo", id=1, text="改")  # 第 1 轮已提交，不能改
    assert result["isError"] and "已提交" in result["content"][-1]["text"]
    result, _ = call(box, "note_show", paper="demo", id=99)
    assert result["isError"] and "不存在" in result["content"][-1]["text"]
    assert rpc(box, 2, "tools/call", name="serve", arguments={})["error"]["code"] == -32602


def test_note_edit_delete_cli(demo_cfg, tmp_path, capsys):
    common = ["--config", str(tmp_path / "config.toml"), "--state-dir", str(tmp_path / "state"), "--paper", "demo"]
    assert cli.main(["note", "add", *common, "--para", "intro-02", "--text", "原文"]) == 0
    nid = json.loads(capsys.readouterr().out)["id"]
    assert cli.main(["note", "edit", *common, "--id", str(nid), "--text", "改后", "--category", "措辞"]) == 0
    edited = json.loads(capsys.readouterr().out)
    assert (edited["text"], edited["category"]) == ("改后", "措辞")
    assert cli.main(["note", "delete", *common, "--id", str(nid)]) == 0
    assert json.loads(capsys.readouterr().out) == {"deleted": nid}
    assert cli.main(["note", "list", *common, "--round", "current"]) == 0
    assert json.loads(capsys.readouterr().out)["annotations"] == []
    assert cli.main(["round", "list", *common]) == 0
    assert json.loads(capsys.readouterr().out)["current"]["round"] == 1
    assert cli.main(["plugins", "--config", str(tmp_path / "config.toml")]) == 0
    plugins = json.loads(capsys.readouterr().out)
    assert "export-md" in plugins["enabled"] and "evidence" not in plugins["enabled"]
    assert cli.main(["list", "--json", "--config", str(tmp_path / "config.toml")]) == 0
    assert [p["id"] for p in json.loads(capsys.readouterr().out)["papers"]][0] == "demo"


def test_ai_notes_cli(demo_config, tmp_path, capsys):
    common = ["--config", str(demo_config), "--state-dir", str(tmp_path / "state"), "--paper", "demo"]

    def run(*command, options=()):
        assert cli.main([*command, *common, *options]) == 0
        return json.loads(capsys.readouterr().out)

    add = ("--para", "intro-01", "--text", "请确认新增实验的对照组")
    ai = run("note", "add", options=(*add, "--by", "Model A"))
    human = run("note", "add", options=add)
    assert ai["author"] == "Model A" and human["author"] == "user"
    assert ai["id"] != human["id"] and not human["deduplicated"]
    listed = run("note", "list", options=("--status", "open"))
    assert [n["awaiting_human"] for n in listed["annotations"]] == [True, False]
    by_id = ("--id", str(ai["id"]))
    assert run("note", "show", options=by_id)["thread"][0]["awaiting_human"] is True

    export_args = ("--round", "all", "--status", "open", "--no-locations")
    for opts, ids in [((), [human["id"]]), (("--include-ai-notes",), [ai["id"], human["id"]])]:
        summary = run("export", options=(*export_args, *opts))
        payload = json.loads(Path(summary["json"]).read_text(encoding="utf-8"))
        md = Path(summary["markdown"]).read_text(encoding="utf-8")
        assert [n["id"] for n in payload["annotations"]] == ids
        assert {t["root"] for t in payload["threads"]} == set(ids)
        assert (f'**#{ai["id"]}**' in md) is bool(opts)

    followed = run("note", "followup", options=(*by_id, "--text", "换成等样本量的对照组"))
    assert followed["followup"]["author"] == "user"
    assert run("note", "show", options=by_id)["thread"][0]["awaiting_human"] is False
    assert run("export", options=export_args)["count"] == 3


def test_stdio_session(demo_config, tmp_path):
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list", "arguments": {"json": True}}},
        {"jsonrpc": "2.0", "id": 4, "method": "resources/list"},
    ]
    stdin = io.StringIO("\n".join(json.dumps(m) for m in lines) + "\n{not json\n")
    stdout = io.StringIO()
    args = argparse.Namespace(config=demo_config, repo=None, state_dir=tmp_path / "state")
    assert mcp.serve_stdio(args, stdin, stdout) == 0
    replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4, None]  # 通知不回复
    init = replies[0]["result"]
    assert init["protocolVersion"] == "2025-03-26" and init["capabilities"] == {"tools": {"listChanged": False}}
    assert init["serverInfo"]["name"] == "marglot"
    assert any(t["name"] == "note_add" for t in replies[1]["result"]["tools"])
    papers = json.loads(replies[2]["result"]["content"][0]["text"])["papers"]
    assert papers[0]["id"] == "demo" and papers[0]["docs"][0]["id"] == "main"
    assert replies[3]["error"]["code"] == -32601
    assert replies[4]["error"]["code"] == -32700
