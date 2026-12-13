# SPDX-License-Identifier: MPL-2.0

"""把第三方插件副本安装到临时目录，通过 stdio 发现、调用与回放。"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from marglot import cli, mcp
from marglot.plugins import McpAction, Plugin, PluginError


def test_installed_plugin_stdio(demo_cfg, tmp_path):
    source = tmp_path / "plugin"
    site = tmp_path / "site"
    shutil.copytree(Path(__file__).resolve().parents[1] / "examples/marglot-hello", source)
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", "--no-build-isolation",
                    "--target", site, source], capture_output=True, check=True)
    config = tmp_path / "config.toml"
    env = dict(os.environ, PYTHONPATH=str(site), XDG_CONFIG_HOME=str(tmp_path))
    cmd = [sys.executable, "-m", "marglot", "mcp", "--config", config, "--state-dir", tmp_path / "state"]

    def session(proc):
        def send(method, **params):
            proc.stdin.write(json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())
        return send

    help_args = {"name": "hello", "arguments": {"action": "help", "topic": "greet"}}
    greet = {"name": "hello", "arguments": {"action": "greet", "paper": "demo"}}
    with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        send = session(proc)
        assert "hello" not in send("initialize")["result"]["instructions"]
        assert "hello" not in str(send("tools/list"))
        for args in (help_args, greet):
            assert send("tools/call", **args)["error"]["code"] == -32602
    config.write_text(config.read_text() + '\n[plugins]\nenable=["hello"]\n')
    with subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        send = session(proc)
        assert "hello.greet" in send("initialize")["result"]["instructions"]
        listing = send("tools/list")["result"]["tools"]
        spec = next(t for t in listing if t["name"] == "hello")
        assert spec["inputSchema"]["properties"]["action"]["enum"] == ["greet", "help"]
        info = send("tools/call", **help_args)["result"]
        assert "greeting" in info["content"][0]["text"]
        response = send("tools/call", **greet)["result"]
        assert not response["isError"]
        result = json.loads(response["content"][0]["text"])
        assert "hello，2026-demo-paper" in result["text"]
        assert send("tools/call", **result["nextSteps"][0])["result"] == info
    # 安装、握手与计量都在临时环境，不把示例模块留在 pytest 进程。
    measure = """
import sys
from pathlib import Path
from marglot.mcp import Toolbox
from scripts.mcp_initial_cost import breakdown
print(breakdown(Toolbox(Path(sys.argv[1])))["hello"][2])
"""
    cost = subprocess.check_output([sys.executable, "-c", measure, config], env=env)
    assert 0 < int(cost) <= 1024


def test_shared_group_and_conflicts(demo_cfg, tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    before = mcp.Toolbox(config)
    builtin = cli.builtin_plugins()

    def setup(ctx):
        def parser(sub, add_common):
            p = sub.add_parser("extra")
            add_common(p)
            p.add_argument("--paper", type=kind)

        ctx.add_command("extra", parser, None, group="paper", actions={action: McpAction("greet(paper)")})
        ctx.add_mcp_instructions("中" * 85)
        ctx.add_mcp_instructions(fragment)

    monkeypatch.setattr(cli, "builtin_plugins", lambda: (*builtin, Plugin("extra", "1", "", setup)))
    action, kind, fragment = "greet", str, ""
    box = mcp.Toolbox(config)
    assert box.help("paper", "greet")["provider"] == "extra"
    assert box.help("paper", "list") == before.help("paper", "list")
    assert box.argv("paper", {"action": "greet", "paper": "demo"})[0] == "extra"
    for action, kind, fragment, error in [("list", str, "", "覆盖"), ("help", str, "", "覆盖"),
                                          ("greet", int, "", "类型冲突"), ("greet", str, "!", "extra.*256")]:
        with pytest.raises(PluginError, match=error):
            mcp.Toolbox(config)
    action, kind, fragment = "greet", str, ""
    config.write_text(config.read_text() + '\n[plugins]\ndisable=["extra"]\n')
    assert mcp.Toolbox(config).list() == before.list()


def test_evidence_data_actions_and_replay(demo_cfg, tmp_path, monkeypatch):
    from test_evidence_data import bind_cell, sample

    _, _, _, call = sample(demo_cfg, tmp_path, monkeypatch)
    bind_cell(call)
    box = mcp.Toolbox(tmp_path/"config.toml", state_dir=tmp_path/"state")
    for action in ("data-list", "data-show", "data-check", "data-put", "data-bind"):
        assert box.argv(**box.help("evidence", action)["example"])[:2] == ["evidence", action]
    page = box.call("evidence", dict(action="data-list", paper="demo", para="intro-03", limit=1))
    assert not page["isError"]
    steps = json.loads(page["content"][0]["text"])["nextSteps"]
    assert [s["arguments"]["action"] for s in steps] == ["data-list", "data-show"]
    for step in steps:
        assert "write" not in step["arguments"]
        assert not box.call(**step)["isError"]
    with pytest.raises(ValueError):
        box.argv("evidence", {"action":"data-show", "paper":"demo", "id":"winsA", "write":True})
