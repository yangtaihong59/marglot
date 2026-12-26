"""MCP 入口：argparse → inputSchema 的转换、工具调用 → 命令行参数，以及 stdio 上的 initialize / tools/list / tools/call。

只用 tests/fixtures/demo-repo 的虚构稿件与临时批注库。"""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

import pytest

from marglot import cli, mcp
from marglot.store import Store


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
    base = {"note", "round", "ui", "reads", "paper", "system", "brief", "links"}
    assert set(names) == base | {"skeleton", "evidence", "style"}
    skeleton = next(t for t in box.list() if t["name"] == "skeleton")
    assert {"flow", "blind-step"} <= set(skeleton["inputSchema"]["properties"]["action"]["enum"])
    demo_config.write_text(demo_config.read_text() + '\n[plugins]\nenable = []\n')
    assert {t["name"] for t in mcp.Toolbox(demo_config).list()} == base
    evidence = {t["name"]: t for t in box.list()}["evidence"]
    assert evidence["inputSchema"]["properties"]["action"]["enum"][:3] == ["list", "show", "para"]
    assert set(evidence["inputSchema"]["required"]) == {"action"}
    export = next(t for t in box.list() if t["name"] == "note")
    assert export["inputSchema"]["properties"]["print_format"]["enum"] == ["md", "json", "none"]
    assert export["inputSchema"]["properties"]["include_ai_notes"]["type"] == "boolean"
    note_add = next(t for t in box.list() if t["name"] == "note")
    assert note_add["inputSchema"]["properties"]["by"]["type"] == "string"
    assert "export*" in export["description"]


def test_arguments_to_argv(demo_config, tmp_path):
    box = mcp.Toolbox(demo_config, None, tmp_path / "state")
    argv = box.argv("note", {"action": "add", "paper": "demo", "para": "intro-01", "text": "t", "tags": ["措辞", "逻辑"]})
    assert argv[:2] == ["note", "add"]
    assert argv[argv.index("--config") + 1] == str(demo_config)
    assert argv[argv.index("--state-dir") + 1] == str(tmp_path / "state")
    assert argv.count("--tag") == 2
    argv = box.argv("note", {"action": "export", "paper": "demo", "print_format": "json", "no_locations": True, "state_dir": "/x"})
    assert argv[argv.index("--print") + 1] == "json" and "--no-locations" in argv
    assert argv[argv.index("--state-dir") + 1] == "/x"  # 调用时给的优先于服务启动时的默认
    assert "--no-locations" not in box.argv("note", {"action": "export", "paper": "demo", "no_locations": False})
    with pytest.raises(ValueError, match="没有参数"):
        box.argv("note", {"action": "export", "paper": "demo", "bogus": 1})
    with pytest.raises(KeyError):
        box.argv("serve", {})


def rpc(box, mid, method, **params):
    return mcp.handle(box, {"jsonrpc": "2.0", "id": mid, "method": method, "params": params})


def call(box, name, **arguments):
    result = rpc(box, 1, "tools/call", name=name, arguments=arguments)["result"]
    return result, (json.loads(result["content"][0]["text"]) if not result["isError"] else None)


def test_init_config_uses_mcp_working_directory(demo_config, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    box = mcp.Toolbox(demo_config.rename(tmp_path / "demo.toml").relative_to(tmp_path))
    result = box.call("system", {"action": "init-config", "write": True})
    assert not result["isError"]
    assert (tmp_path / "demo-repo" / "marglot.toml").is_file()


def test_reads_mark_all(demo_config, tmp_path):
    box = mcp.Toolbox(demo_config, None, tmp_path / "state")
    assert ["paras", "all"] in box.help("reads", "mark")["mutuallyExclusive"]
    _, marked = call(box, "reads", action="mark", paper="demo", all=True)
    assert marked["marked"] == marked["count"] > 0


def test_note_with_missing_anchor_is_still_actionable(demo_config, tmp_path):
    box = mcp.Toolbox(demo_config, None, tmp_path / "state")

    def note(action, **kwargs):
        return call(box, "note", action=action, paper="demo", **kwargs)[1]

    aid = note("add", para="h:subsubsection:exp-58", text="合并小节")["id"]
    note("reply", id=aid, status="replied", reply="已合并")
    assert note("list", round="current", status="replied")["annotations"][0]["id"] == aid
    assert note("show", id=aid)["thread"][0]["reply"] == "已合并"
    assert note("export", print_format="json")["annotations"][0]["orphaned"]
    assert note("accept", id=aid)["thread"][0]["status"] == "closed"


def test_tools_call_runs_the_cli(demo_config, tmp_path):
    box = mcp.Toolbox(demo_config, None, tmp_path / "state")
    _, note = call(box, "note", action="add", paper="demo", para="intro-01", text="这句再精简", quote="示例", tags=["措辞"])
    assert note["id"] == 1 and note["tags"] == ["措辞"] and note["round"] == 1
    _, listed = call(box, "note", action="list", paper="demo", round="current", status="open")
    assert [n["id"] for n in listed["annotations"]] == [1]
    _, submitted = call(box, "round", action="submit", paper="demo", note="第一轮")
    assert submitted["submitted"]["round"] == 1 and submitted["current"]["round"] == 2
    _, exported = call(box, "note", action="export", paper="demo", print_format="json", no_locations=True)
    assert exported["count"] == 1 and exported["round"] == 1
    _, replied = call(box, "note", action="reply", paper="demo", id=1, status="replied", reply="已改", by="tester")
    assert replied == {"id": 1, "status": "replied", "reply": "已改", "reply_by": "tester", "declined": False}
    _, followed = call(box, "note", action="followup", paper="demo", id=1, text="还要再短")
    assert [n["status"] for n in followed["thread"]] == ["open", "open"]
    _, accepted = call(box, "note", action="accept", paper="demo", id=1)
    assert {n["status"] for n in accepted["thread"]} == {"closed"}
    result, _ = call(box, "note", action="edit", paper="demo", id=1, text="改")  # 第 1 轮已提交，不能改
    assert result["isError"] and "已提交" in result["content"][-1]["text"]
    result, _ = call(box, "note", action="show", paper="demo", id=99)
    assert result["isError"] and "不存在" in result["content"][-1]["text"]
    assert rpc(box, 2, "tools/call", name="serve", arguments={})["error"]["code"] == -32602

    store = Store(tmp_path / "state/demo/annotations.sqlite", "2026-demo-paper")
    for i in range(20):
        store.create(para_id="intro-02", text=f"{i}" + "文" * 700)
    result, index = call(box, "note", action="list", paper="demo")
    assert set(index) == {"current", "doc_counts", "rounds", "nextSteps"} and index["current"] == {"round": 2}
    assert len(result["content"]) == 1 and index["nextSteps"][0]["arguments"]["round"] == "1"

    def replay(step):
        result = box.call(**step)
        assert not result["isError"]
        return json.loads(result["content"][0]["text"])

    latest = replay(index["nextSteps"][0])
    assert replay(latest["nextSteps"][0])["thread"][0]["id"] == 1
    _, rounds = call(box, "round", action="list", paper="demo")
    assert rounds["rounds"] == index["rounds"]
    history_one = replay(rounds["nextSteps"][0])
    assert len(history_one["rounds"]) == 1 and replay(history_one["nextSteps"][0]) == latest
    assert history_one["rounds"][0]["note"] == "第一轮"
    _, first = call(box, "note", action="list", paper="demo", doc="main", round="current")
    second = replay(first["nextSteps"][1])
    assert len(second["nextSteps"]) == 1
    assert first["matched"] == second["matched"] == 21 and second["offset"] == 20
    assert [n["id"] for n in first["annotations"] + second["annotations"]] == list(range(2, 23))
    args = dict(paper="demo", round="all", print_format="json", no_locations=True)
    refused, _ = call(box, "note", action="export", **args)
    assert refused["isError"] and refused["content"][0]["text"] == ""
    assert all(s in refused["content"][1]["text"] for s in ("已导出", "count=22", "32768", "普通文件"))
    (saved,) = (tmp_path / "state/demo/exports").glob("annotations-all-*.json")
    assert str(saved) in refused["content"][1]["text"]
    complete = json.loads(saved.read_text())
    assert complete["round"] == "all" and complete["count"] == 22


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
    assert cli.main(["plugins", "--json", "--config", str(tmp_path / "config.toml")]) == 0
    plugins = json.loads(capsys.readouterr().out)
    assert "export-md" in plugins["enabled"] and "evidence" in plugins["enabled"]
    assert cli.main(["list", "--json", "--config", str(tmp_path / "config.toml")]) == 0
    assert [p["id"] for p in json.loads(capsys.readouterr().out)["papers"]][0] == "demo"


def test_ai_notes_cli(demo_config, tmp_path, capsys):
    common = ["--config", str(demo_config), "--state-dir", str(tmp_path / "state"), "--paper", "demo"]

    def run(*command, options=()):
        assert cli.main([*command, *common, *options]) == 0
        return json.loads(capsys.readouterr().out)

    index = run("note", "list")
    assert index.pop("nextSteps")[0]["arguments"]["round"] == "1"
    assert index == {"current": {"round": 1}, "doc_counts": {},
                     "rounds": [{"round": 1, "submitted_at": None, "count": 0, "open_count": 0}]}
    empty = run("note", "list", options=("--round", "current"))
    assert empty.pop("nextSteps")[0]["arguments"]["action"] == "list"
    assert empty == {"annotations": [], "current": {"round": 1}, "doc_counts": {}, "matched": 0, "offset": 0}
    text = "请确认新增实验的对照组" * 6
    add = ("--para", "intro-01", "--text", text)
    ai = run("note", "add", options=(*add, "--by", "Model A"))
    human = run("note", "add", options=add)
    assert ai["author"] == "Model A" and human["author"] == "user"
    assert ai["id"] != human["id"] and not human["deduplicated"]
    listed = run("note", "list", options=("--status", "open", "--round", "1"))
    assert [n["awaiting_human"] for n in listed["annotations"]] == [True, False]
    assert "rounds" not in listed and listed["doc_counts"]["main"]["open"] == 2
    assert listed["annotations"][0] == {"id": ai["id"], "round": 1, "doc": "main", "author": "Model A",
                                        "para_id": "intro-01", "parent_id": None, "status": "open",
                                        "text": text[:60] + "…", "awaiting_human": True}
    row = run("note", "list", options=("--round", "1", "--offset", "1", "--limit", "1"))
    assert row["annotations"][0]["id"] == human["id"]
    assert run("note", "show", options=("--id", str(human["id"])))["thread"][0]["text"] == text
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
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "paper", "arguments": {"action": "list", "json": True}}},
        {"jsonrpc": "2.0", "id": 4, "method": "resources/list"},
    ]
    stdin = io.StringIO("\n".join(json.dumps(m) for m in lines) + "\n{not json\n")
    stdout = io.StringIO()
    args = argparse.Namespace(config=demo_config, repo=None, state_dir=tmp_path / "state", paper=None)
    assert mcp.serve_stdio(args, stdin, stdout) == 0
    replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4, None]  # 通知不回复
    init = replies[0]["result"]
    assert init["protocolVersion"] == "2025-03-26" and init["capabilities"] == {"tools": {"listChanged": False}}
    assert init["serverInfo"]["name"] == "marglot"
    assert any(t["name"] == "note" for t in replies[1]["result"]["tools"])
    papers = json.loads(replies[2]["result"]["content"][0]["text"])["papers"]
    assert papers[0]["id"] == "demo" and papers[0]["docs"][0]["id"] == "main"
    assert replies[3]["error"]["code"] == -32601
    assert replies[4]["error"]["code"] == -32700


def test_action_scope(demo_config, tmp_path):
    box = mcp.Toolbox(demo_config, state_dir=tmp_path / "state")
    for key, value in (("operation", "enable"), ("plugin_name", "builds"), ("yes", True)):
        with pytest.raises(ValueError, match="没有参数"):
            box.argv("system", {"action": "plugins", key: value})
    assert box.argv("system", {"action": "doctor"}, defaults=False) == ["doctor"]
    # doctor 还要检查文档清单，须使用 MCP 服务选定的配置。
    assert box.argv("system", {"action": "doctor"}) == [
        "doctor", "--config", str(demo_config), "--state-dir", str(tmp_path / "state")]
    assert box.argv("ui", {"action": "close-workspace", "n": 2})[:3] == ["ui", "close-workspace", "2"]
    assert box.argv("ui", {"action": "briefs", "workspace": 3}, defaults=False) == ["ui", "briefs", "--workspace", "3"]
    with pytest.raises(ValueError):
        box.argv("ui", {"action": "morning"})
    argv = box.argv("skeleton", {"action": "blind-compare", "paper": "demo", "reader": ["a", "b"]})
    assert argv.count("blind-compare") == 1 and argv.count("--reader") == 2
    with pytest.raises(ValueError, match="没有参数"):
        box.argv("note", {"action": "show", "batch": "x"})
    with pytest.raises(KeyError):
        box.argv("note_list", {"paper": "demo"})
    demo_config.write_text(demo_config.read_text() + '\n[plugins]\ndisable=["export-md"]\n')
    box = mcp.Toolbox(demo_config)
    note = next(tool for tool in box.list() if tool["name"] == "note")
    assert "export" not in note["inputSchema"]["properties"]["action"]["enum"]
    assert "batch" not in note["inputSchema"]["properties"]
    assert "reply" not in box.help("note")["actions"]
    with pytest.raises(ValueError):
        box.call("note", {"action": "help", "topic": "reply"})


def test_evidence_replay_and_help(demo_config, demo_cfg, tmp_path):
    from marglot.ext.evidence.evidence import EvidenceStore
    from test_evidence import claim

    demo_config.write_text(demo_config.read_text() + '\n[plugins]\nenable=["evidence"]\n')
    repo = tmp_path / "alternate evidence"
    store = EvidenceStore(repo / demo_cfg.paper("demo").name)
    cid, = store.save_claims([claim()])
    box = mcp.Toolbox(demo_config, state_dir=tmp_path / "state")
    info = box.help("evidence", "crop")
    assert "paper-session/evidence/" in info["help"] and "左上" in info["help"]
    assert info["parameters"]["required"] == ["paper", "pdf", "page", "out"]
    with pytest.raises(ValueError):
        box.argv("evidence", {"action": "list", "paper": "demo", "write": True})
    result, data = call(box, "evidence", action="list", paper="demo", blind=True, evidence_repo=str(repo))
    assert len(result["content"]) == 2 and data["text"] == "rel-02\t1\n"
    for action in ("list", "show"):
        step = data["nextSteps"][0]
        args = step["arguments"]
        assert args["blind"] and args["action"] == action and args["doc"] == "main"
        assert args["evidence_repo"] == str(repo) and not {"write", "out", "pdf_search"}.intersection(args)
        response = box.call(**step)
        assert not response["isError"]
        data = json.loads(response["content"][0]["text"])
    assert data["id"] == cid and data["check"]["status"] == "blind" and "nextSteps" not in data


def test_skeleton_help_and_views(demo_config):
    box = mcp.Toolbox(demo_config)
    spec = next(t for t in box.specs if t["name"] == "skeleton")
    show = box.help("skeleton", "show")
    props = show["parameters"]["properties"]
    assert props["view"] == spec["inputSchema"]["properties"]["view"] == {"type": "string", "enum": ["question", "claims"]}
    assert not show["mutuallyExclusive"] and "reader" not in props
    assert ["init", "ack"] in box.help("skeleton", "story")["mutuallyExclusive"]
    compare = box.help("skeleton", "blind-compare")["parameters"]
    assert compare["required"] == ["paper"] and compare["properties"]["reader"]["type"] == "array"
    assert set(box.help("skeleton", "dismiss")["parameters"]["required"]) == {"paper", "para", "reason"}
    for view, flag in (("question", "--by-question"), ("claims", "--claims")):
        argv = box.argv("skeleton", dict(action="show", paper="demo", view=view))
        assert flag in argv and view not in argv and cli.build_parser().parse_args(argv).view == view


def test_no_output_override(demo_config, tmp_path):
    demo_config.write_text(demo_config.read_text() + '\n[plugins]\nenable=["evidence", "style-memory"]\n')
    box = mcp.Toolbox(demo_config, state_dir=tmp_path / "state")
    assert "full" not in box.instructions()
    assert "full" not in json.dumps(box.list())
    for group, routes in box.groups.items():
        for action, route in routes.items():
            assert "full" not in json.dumps(box.help(group, action))
            assert "--full" not in route.parser._option_string_actions
            response = rpc(box, 1, "tools/call", name=group, arguments={"action": action, "full": True})
            assert response["error"]["code"] == -32602 and "full" in response["error"]["message"]


def test_oversize_thread_requires_regular_file(demo_config, tmp_path, capsys):
    from contextlib import redirect_stdout

    state = tmp_path / "state"
    store = Store(state / "demo/annotations.sqlite", "2026-demo-paper")
    note = store.create(para_id="intro-01", text="长" * 12000)
    box = mcp.Toolbox(demo_config, state_dir=state)
    query = dict(action="show", paper="demo", id=note["id"])
    response = box.call("note", query)
    assert response["isError"] and response["content"][0]["text"] == ""
    assert "普通文件" in response["content"][1]["text"] and "full" not in response["content"][1]["text"]
    args = box.argv("note", query)
    assert cli.main(args) == 3 and not capsys.readouterr().out
    dest = tmp_path / "thread.json"
    with dest.open("w") as stream, redirect_stdout(stream):
        assert cli.main(args) == 0
    assert json.loads(dest.read_text())["thread"] == store.thread(note["id"])
