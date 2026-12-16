"""真实 CLI 经已启用插件目录生成与校验链接，仅使用隔离 demo 数据。"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from marglot import cli, mcp
from marglot.briefs import BriefsStore, briefs_dir
from marglot.plugins import Plugin
from marglot.store import open_store

TOOL = Path(__file__).resolve().parents[1]


def run(capsys, cfg, *args, state=None):
    common = ["--config", str(cfg.path)]
    if state is not None:
        common += ["--state-dir", str(state)]
    code = cli.main(["links", *args, *common])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def snapshot(root):
    return {str(p.relative_to(root)): (p.is_dir(), p.stat().st_mtime_ns,
            None if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*")}


def test_discover_real_plugin_declarations(demo_cfg, tmp_path, capsys, monkeypatch):
    """注册真实插件和解析器，CLI 不持有测试替身目录或固定类型分支。"""
    def setup(ctx):
        def resolve(registry, link):
            assert registry.cfg.repo == demo_cfg.repo
            if link["token"] != "S1":
                raise ValueError("没有该标本")
            return link
        ctx.add_link("specimen", path=("token",), query=("mode",), title="标本", resolve=resolve)

    plugin = Plugin(name="specimen-links", version="1", summary="测试目标注册", setup=setup, default=False)
    builtin = cli.builtin_plugins()
    monkeypatch.setattr(cli, "builtin_plugins", lambda: (*builtin, plugin))
    code, text, err = run(capsys, demo_cfg, "list", "--json")
    assert code == 0, err
    assert "specimen" not in {x["kind"] for x in json.loads(text)["types"]}
    with demo_cfg.path.open("a") as stream:
        stream.write('\n[plugins]\nenable=["specimen-links"]\n')
    code, text, err = run(capsys, demo_cfg, "describe", "specimen", "--json")
    assert code == 0, err
    assert json.loads(text) == {"kind": "specimen", "title": "标本", "path": ["token"],
                                "query": ["mode"], "fragment": None, "plugin": "specimen-links"}
    code, text, err = run(capsys, demo_cfg, "make", "specimen", "--field", "token=S1",
                          "--field", "mode=compact", "--json")
    assert code == 0, err
    result = json.loads(text)
    assert result["short"] == "marglot:specimen/S1?mode=compact"
    assert result["web"] == "?to=specimen/S1&mode=compact"
    assert result["markdown"] == "[标本](marglot:specimen/S1?mode=compact)"
    code, text, err = run(capsys, demo_cfg, "check", result["web"], "--json")
    assert code == 0 and json.loads(text)["link"] == result["link"], err
    code, text, err = run(capsys, demo_cfg, "make", "specimen", "--data", '{"token":"absent"}', "--json")
    assert code == 2 and json.loads(text) == {"ok": False, "reason": "没有该标本"}


@pytest.mark.parametrize("use_state", [False, True])
def test_make_check_aliases_and_no_writes(demo_cfg, tmp_path, capsys, use_state):
    state = tmp_path / "isolated-state" if use_state else None
    before = snapshot(tmp_path)
    raw = '{"kind":"paper","paper":"2026-demo-paper","doc":"main","para":"p-intro-01"}'
    code, text, err = run(capsys, demo_cfg, "make", "--data", raw, "--base", "https://review.example/app/",
                          "--label", "见[引言]", "--json", state=state)
    assert code == 0, err
    result = json.loads(text)
    assert result["short"] == "marglot:paper/demo/main#intro-01"
    assert result["web"] == "https://review.example/app/?to=paper/demo/main#intro-01"
    assert result["markdown"] == r"[见\[引言\]](marglot:paper/demo/main#intro-01)"
    for raw in (result["short"], result["web"], "?paper=2026-demo-paper&doc=main#p-intro-01"):
        code, text, err = run(capsys, demo_cfg, "check", raw, "--base", "https://review.example/app/",
                              "--json", state=state)
        assert code == 0 and json.loads(text)["link"] == result["link"], err
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("use_state", [False, True])
def test_note_round_missing_and_existing_read_only(demo_cfg, tmp_path, capsys, use_state):
    state = tmp_path / "isolated-state" if use_state else None
    before = snapshot(tmp_path)
    for kind in ("note", "round"):
        code, text, err = run(capsys, demo_cfg, "make", kind, "--data",
                              json.dumps({"paper": "demo", kind: 1}), "--json", state=state)
        assert code == 2 and not json.loads(text)["ok"]
    assert snapshot(tmp_path) == before
    store = open_store(demo_cfg.paper("demo"), state)
    note = store.create(doc="main", para_id="intro-01", text="示例批注")
    before = snapshot(tmp_path)
    for kind, number in (("note", note["id"]), ("round", 1)):
        code, text, err = run(capsys, demo_cfg, "make", kind, "--data",
                              json.dumps({"paper": "demo", kind: number}), "--json", state=state)
        assert code == 0 and json.loads(text)["short"] == f"marglot:{kind}/demo/{number}", err
    assert snapshot(tmp_path) == before


def test_input_failures_file_stdin_and_plain_markdown(demo_cfg, tmp_path, capsys, monkeypatch):
    payload = {"kind": "paper", "paper": "demo", "doc": "main"}
    file = tmp_path / "link.json"
    file.write_text(json.dumps(payload))
    code, text, err = run(capsys, demo_cfg, "make", "--file", str(file), "--label", "正文")
    assert code == 0 and text.strip() == "[正文](marglot:paper/demo/main)", err
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    code, text, err = run(capsys, demo_cfg, "make", "--file", "-", "--json")
    assert code == 0 and json.loads(text)["ok"], err
    for arguments in (("describe", "missing"), ("make", "--data", "[]"),
                      ("make", "--data", "{"), ("make", "paper", "--field", "paper"),
                      ("make", "paper", "--field", "paper=demo", "--field", "paper=demo"),
                      ("make", "paper", "--data", '{"kind":"brief"}'),
                      ("check", "https://other.example/?to=paper/demo/main")):
        code, text, err = run(capsys, demo_cfg, *arguments, "--json")
        assert code == 2 and not json.loads(text)["ok"] and "错误" in err


def test_reference_and_disabled_provider(demo_cfg, tmp_path, capsys):
    from test_pdf_view import tiny_pdf

    folder = demo_cfg.paper("demo").dir / "materials/references"
    folder.mkdir(parents=True)
    (folder / "example.pdf").write_bytes(tiny_pdf(2))
    (folder / "manifest.json").write_text(json.dumps({"entries": [
        {"key": "alpha", "local_file": "example.pdf"}]}))
    code, text, err = run(capsys, demo_cfg, "describe", "ref", "--json")
    assert code == 0 and json.loads(text)["plugin"] == "pdf-view", err
    before = snapshot(tmp_path)
    code, text, err = run(capsys, demo_cfg, "make", "ref", "--data",
                          '{"paper":"demo","doc":"main","bib":"alpha"}', "--json")
    assert code == 0 and json.loads(text)["short"] == "marglot:ref/demo/main/alpha", err
    assert snapshot(tmp_path) == before
    with demo_cfg.path.open("a") as f:
        f.write('\n[plugins]\ndisable=["pdf-view"]\n')
    code, text, err = run(capsys, demo_cfg, "describe", "ref", "--json")
    assert code == 2 and not json.loads(text)["ok"]


def test_legacy_brief_link_and_mcp(demo_cfg, tmp_path, capsys):
    store = BriefsStore(briefs_dir(demo_cfg))
    store.set("demo-brief", {"title": "示例进展", "state": "running", "detail": "示例正文。"}, session="cli")
    args = ["brief", "link", "--brief", "demo-brief", "--config", str(demo_cfg.path), "--json"]
    assert cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["url"] == result["short"] == "marglot:brief/demo-brief"
    assert result["markdown"] == "[示例进展](marglot:brief/demo-brief)"
    box = mcp.Toolbox(demo_cfg.path, None, tmp_path / "state")
    reply = box.call("links", {"action": "make", "kind": "paper", "data": '{"paper":"demo","doc":"main"}'})
    assert not reply["isError"], reply
    assert json.loads(reply["content"][0]["text"])["short"] == "marglot:paper/demo/main"


def test_python_module_entrypoint(demo_cfg, tmp_path):
    args = [sys.executable, "-m", "marglot", "links", "make", "paper", "--config", str(demo_cfg.path),
            "--data", '{"paper":"demo","doc":"main"}', "--json"]
    before = snapshot(tmp_path)
    result = subprocess.run(args, cwd=TOOL, env={**os.environ, "MARGLOT_NO_UPDATE_CHECK": "1"},
                            capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["short"] == "marglot:paper/demo/main"
    assert snapshot(tmp_path) == before


def test_video_discovery_and_registered_fields(demo_cfg, tmp_path, capsys):
    """版本和批注从真实视频CLI取得，通用CLI不包含视频类型特判。"""
    from fastapi.testclient import TestClient

    from marglot.server import create_app
    from test_video import DATA

    folder = demo_cfg.paper("demo").dir / "video/out"
    folder.mkdir(parents=True)
    (folder / "synthetic.mp4").write_bytes(DATA)
    with demo_cfg.path.open("a") as f:
        f.write('\n[plugins]\nenable=["video-review"]\n')
    state = tmp_path / "state"
    common = ["--config", str(demo_cfg.path), "--state-dir", str(state), "--paper", "demo"]
    assert cli.main(["video", "list", *common]) == 0
    version = json.loads(capsys.readouterr().out)["versions"][0]["id"]
    assert len(version) == 64
    with TestClient(create_app(demo_cfg, "demo", state, plugin_table={"enable": ["video-review"]}),
                    base_url="http://127.0.0.1") as client:
        result = client.post(f"/api/papers/demo/video/{version}/notes", headers={"X-Paper-Review": "1"},
                             json={"start": 1.5, "text": "临时示例视频批注"})
        assert result.status_code == 201
    assert cli.main(["video", "list", "--version", version, *common]) == 0
    note = json.loads(capsys.readouterr().out)["notes"][0]["id"]
    before = snapshot(tmp_path)
    code, text, err = run(capsys, demo_cfg, "describe", "video", "--json", state=state)
    assert code == 0 and json.loads(text)["path"] == ["paper", "version"], err
    payload = json.dumps({"paper": "demo", "version": version, "t": "21.5", "note": note})
    code, text, err = run(capsys, demo_cfg, "make", "video", "--data", payload, "--label", "视频批注",
                          "--base", "http://review.example/", "--json", state=state)
    assert code == 0, err
    target = json.loads(text)
    assert target["link"]["note"] == note and target["link"]["version"] == version
    assert target["short"].startswith(f"marglot:video/demo/{version}?")
    assert target["web"].startswith(f"http://review.example/?to=video/demo/{version}&")
    assert target["markdown"] == f"[视频批注]({target['short']})"
    for raw in (target["short"], target["web"]):
        code, text, err = run(capsys, demo_cfg, "check", raw, "--base", "http://review.example/",
                              "--json", state=state)
        assert code == 0 and json.loads(text)["link"] == target["link"], err
    assert snapshot(tmp_path) == before
