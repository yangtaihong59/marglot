# SPDX-License-Identifier: MPL-2.0

"""真实握手预算、动作到原 CLI 的映射及动态指引。"""

import json

import pytest

from marglot import cli, mcp
from marglot.init_config import render
from marglot.plugins import Plugin
from scripts.mcp_initial_cost import breakdown, measure


@pytest.mark.parametrize("preset,groups,cap", [("minimal", 8, 11264), ("default", 11, 13312)])
def test_initial_cost(preset, groups, cap, demo_cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = demo_cfg.repo / "marglot.toml"
    path.write_text(render(preset))
    box = mcp.Toolbox(path)
    n, i, size, total = measure("--config", str(path))
    assert n == groups and i <= 1536 and i + size == total <= cap
    print(f"{preset}: groups={n} instructions={i} tools={size} total={total} cap={cap}")
    legacy = {"paper", "note", "round", "reads", "ui", "brief", "system"}
    if preset == "default":
        legacy |= {"evidence", "style", "skeleton"}
    assert set(box.groups) == legacy | {"links"}
    assert set(box.groups["links"]) == {"list", "describe", "make", "check"}
    rows = breakdown(box)
    assert set(rows) == {"core", "personal", *box.host.enabled}
    assert tuple(map(sum, zip(*rows.values()))) == (i, size, total)
    assert sum(map(len, box.groups.values())) == (88 if preset == "default" else 44)
    monkeypatch.setattr(mcp.tools, "run", lambda *a, **k: pytest.fail("help 启动了子进程"))
    parser = cli.build_parser(box.cfg.extra["plugins"])
    for spec in box.specs:
        name = spec["name"]
        schema = spec["inputSchema"]
        assert schema["required"] == ["action"]
        assert not schema["additionalProperties"]
        assert schema["properties"]["action"]["enum"] == [*box.groups[name], "help"]
        assert not any("description" in p for p in schema["properties"].values())
        for topic in box.groups[name]:
            help_text = box.call(name, {"action": "help", "topic": topic})["content"][0]["text"]
            info = json.loads(help_text)
            assert info["parameters"]["type"] == "object" and info["provider"]
            argv = box.argv(**info["example"])
            parsed = parser.parse_args(argv)
            assert parsed.command == box.groups[name][topic].path[0]
            if hasattr(parsed, "action"):
                assert parsed.action == topic
    assert "round" in box.groups["note"]["list"].schema["properties"]
    assert "default" not in box.specs[1]["inputSchema"]["properties"]["round"]
    assert "delete*确认" in str(box.specs) and "submit*确认" in str(box.specs)
    assert "apply+yes*确认" in str(box.specs) and "declined" in box.help("note", "reply")["help"]
    assert ["sentence", "quote"] in box.help("ui", "goto")["mutuallyExclusive"]


def test_dynamic_instructions(demo_cfg, tmp_path, monkeypatch):
    def setup(ctx):
        ctx.add_hook("mcp.instructions", lambda cfg, paper: f"论文 {paper.id}\n" + "p" * 2000 if paper else global_text)

    builtin = cli.builtin_plugins()
    monkeypatch.setattr(cli, "builtin_plugins", lambda: (*builtin, Plugin("rules", "1", "", setup)))
    path = tmp_path / "config.toml"
    path.write_text('discover=false\n' + path.read_text() + '\n[plugins]\nenable=["evidence"]\n')
    box = mcp.Toolbox(path)
    header = "作者规则 2026-12-12\n"
    global_text = header + "g" * (4096 - len((header + "\n论文 demo\n\n").encode()) - 2000)
    rows = breakdown(box)
    assert rows["personal"] == (4096, 0, 4096)
    assert sum(row[2] for row in rows.values()) <= 16384
    assert box.instructions().endswith(global_text + "\n论文 demo\n" + "p" * 2000)
    assert "作者规则优先于 Agent 记忆" in box.instructions()
    global_text = "新" * 5000
    assert global_text in box.instructions()
    path.write_text(path.read_text() + '\n[[papers]]\nid="other"\ndir="2026-other"\n')
    box = mcp.Toolbox(path)
    assert box.instructions().endswith(global_text)
    assert "论文 demo" not in box.instructions()


def test_switch_papers(demo_cfg, tmp_path, monkeypatch, capsys):
    def setup(ctx):
        ctx.add_hook("mcp.instructions", lambda cfg, paper: paper.id if paper else "全局")

    builtin = cli.builtin_plugins()
    monkeypatch.setattr(cli, "builtin_plugins", lambda: (*builtin, Plugin("rules", "1", "", setup)))
    path = tmp_path / "config.toml"
    assert mcp.Toolbox(path).instructions().endswith("全局")
    for paper in demo_cfg.papers:
        args = ["--config", str(path), "--paper", paper.id, "--state-dir", str(tmp_path / "state")]
        assert cli.main(["note", "list", *args]) == 0
        assert json.loads(capsys.readouterr().out)["instructions"] == paper.id
        assert cli.main(["export", "--no-locations", *args]) == 0
        receipt = json.loads(capsys.readouterr().out)
        assert receipt["instructions"] == paper.id
        assert receipt["nextSteps"][0]["arguments"]["round"] == "1"


@pytest.mark.parametrize("char", ["文", "🌊"])
def test_style_sample(char, demo_cfg, tmp_path, monkeypatch):
    from marglot.ext.style_memory import memory

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    cfg = demo_cfg.repo / "marglot.toml"
    cfg.write_text(render("default") + '\n[[papers]]\nid="demo"\ndir="2026-demo-paper"\n')
    paper = demo_cfg.paper("demo")
    root = tmp_path / "state"
    for scope, path in memory.paths(paper, root).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        refs = [1] if scope == "paper" else [{"paper": str(paper.dir), "id": 1}]
        items = [dict(id=i, text=scope[0] + str(i) + char * 58, sources=refs, by="M", locked=True) for i in range(1, 5)]
        memory.save(path, scope, 4, items, False)
    box = mcp.Toolbox(cfg, state_dir=root, paper="demo")
    rows = breakdown(box)
    assert rows["style-memory"][2] <= 1536
    assert rows["personal"][2] <= 2400
    assert box.instructions().count(char * 58) == 8
    n, i, size, total = measure("--config", str(cfg), "--paper", "demo", "--state-dir", str(root))
    assert n == 11 and i + size == total == sum(row[2] for row in rows.values()) <= 16384


def test_links_help_and_original_calls(demo_cfg, tmp_path):
    """按需帮助保留完整说明；真实子进程回放新旧只读入口。"""
    box = mcp.Toolbox(demo_cfg.path, state_dir=tmp_path / "state")
    phrases = {"list": "发现当前启用插件的链接目录", "describe": "查看目标路径、查询参数和片段",
               "make": "只读生成短链接、网页地址与 Markdown", "check": "只读校验并规范化已有链接"}
    for action, phrase in phrases.items():
        reply = box.call("links", {"action": "help", "topic": action})
        assert not reply["isError"]
        assert phrase in json.loads(reply["content"][0]["text"])["help"]
    calls = [
        ("links", {"action": "list"}),
        ("links", {"action": "describe", "kind": "paper"}),
        ("links", {"action": "make", "kind": "paper", "data": '{"paper":"demo","doc":"main"}'}),
        ("links", {"action": "check", "raw": "marglot:paper/demo/main"}),
        ("brief", {"action": "link", "paper": "demo", "doc": "main"}),
        ("paper", {"action": "list"}),
    ]
    for name, arguments in calls:
        reply = box.call(name, arguments)
        assert not reply["isError"], reply
        if name == "paper":
            assert "demo\t2026-demo-paper\t" in reply["content"][0]["text"]
            continue
        result = json.loads(reply["content"][0]["text"])
        if name == "links" and arguments["action"] in {"make", "check"}:
            assert result["short"] == "marglot:paper/demo/main"
        if name == "brief":
            assert result["url"] == "marglot:paper/demo/main"
