# SPDX-License-Identifier: MPL-2.0

"""重建只改展示，缓存、钩子、通知和失败语义保持不变。"""

import json
from pathlib import Path

import pytest

from marglot import cli, mcp, output, tools
from marglot.plugins import PluginHost
from test_multiwork import mini_paper


@pytest.fixture
def project(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    mini_paper(repo, "2030-a")
    mini_paper(repo, "2030-b", letter=False)
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'repo="{repo}"\n[plugins]\nenable=["builds"]\n')
    notified = []
    monkeypatch.setattr(cli, "notify_server", lambda state, p, base, supp, d: notified.append((p, d)) is None)
    return cfg, tmp_path / "state", notified


def test_batch_and_cache(project, capsys):
    cfg, state, calls = project
    common = ["rebuild", "--config", str(cfg), "--state-dir", str(state), "--json"]
    expected = [("2030-a", "main"), ("2030-a", "cover_letter"), ("2030-b", "main")]
    for flags, targets in [(["--paper", "2030-a", "--all"], expected[:2]), (["--all-papers"], expected)]:
        calls.clear()
        assert cli.main([*common, *flags]) == 0
        rows = [json.loads(row) for row in capsys.readouterr().out.splitlines()]
        assert [(r["paper"], r["doc"]) for r in rows] == calls == targets
        for row in rows:
            assert row["notified"] and "stats" not in row and "figures" not in row
            suffix = "" if row["doc"] == "main" else "-" + row["doc"]
            for key in ("stats", "document", "report"):
                path = Path(row["cache"][key])
                assert path.is_file() and path.name == f"{key}{suffix}.json"
            stats = json.loads(Path(row["cache"]["stats"]).read_text())
            assert row["summary"]["aligned"] == stats["aligned"]
            assert row["sync"]["warnings"] == sum(stats["sync_check"]["warnings"].values())
            for lang, counts in row["render"].items():
                assert counts == cli.render_counts(stats["render"][lang])
            report = json.loads(Path(row["cache"]["report"]).read_text())
            assert "figures" in report and "ref" in report["base"]
            assert "missing" in stats


def test_failures_and_single_emit(project, capsys, monkeypatch):
    cfg, state, calls = project
    args = ["rebuild", "--config", str(cfg), "--state-dir", str(state), "--json", "--paper", "2030-a"]
    original = cli.build_doc
    compiled = []
    result = {"ok": False, "seconds": 1,
              "langs": {"en": {"ok": False, "exit": 4, "log": "err.log", "tail": "details"}}}

    def build(*args):
        if args[-1] == "main":
            raise ValueError("坏文档")
        return original(*args)

    def compile_doc(*args):
        compiled.append(args[1].id)
        return result

    orig = PluginHost.hook
    monkeypatch.setattr(PluginHost, "hook", lambda self, name: compile_doc if name == "doc.compile" else orig(self, name))
    assert cli.main([*args, "--compile"]) == 0  # 原 CLI 编译失败仍继续解析，以解析结果定退出码
    captured = capsys.readouterr()
    assert "err.log" in captured.err and "details" not in captured.out
    assert json.loads(captured.out)["compile"]["langs"]["en"]["exit"] == 4
    report = Path(json.loads(captured.out)["cache"]["report"])
    assert json.loads(report.read_text())["compile"] == result
    monkeypatch.setattr(cli, "build_doc", build)
    calls.clear()
    assert cli.main([*args, "--all", "--compile"]) == 1
    rows = capsys.readouterr().out.splitlines()
    assert json.loads(rows[0])["error"] == "坏文档" and json.loads(rows[1])["notified"]
    assert calls == [("2030-a", "cover_letter")] and compiled == ["main"] * 2 + ["cover_letter"]
    monkeypatch.setattr(output, "OUTPUT_LIMIT", len(rows[1].encode()) + 1)
    assert cli.main([*args, "--all", "--compile"]) == 1
    refused = capsys.readouterr()
    assert not refused.out and "已重建 1 份" in refused.err and "2030-a/cover_letter" in refused.err
    monkeypatch.setattr(cli, "build_doc", original)
    assert cli.main([*args, "--all"]) == 3
    refused = capsys.readouterr()
    assert not refused.out and "已重建 2 份" in refused.err


def test_plugin_catalog(project, capsys):
    cfg, state, _ = project
    box = mcp.Toolbox(cfg, state_dir=state)
    assert cli.main(["plugins", "--json", "--config", str(cfg)]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert catalog["enabled"] == box.host.enabled
    assert all(set(p) == {"name", "display_name", "enabled", "source", "tier", "category", "commands"} for p in catalog["plugins"])
    item = json.loads(box.call(**catalog["nextSteps"][0])["content"][0]["text"])
    expected = next(p for p in box.host.describe() if p["name"] == item["name"])
    assert item == {**expected, "tools": tools.declared().get(item["name"], [])}
    assert cli.main(["plugins", "--config", str(cfg), "--id", "missing"]) == 2
