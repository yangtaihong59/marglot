"""P6：第三方插件经 entry points 加载（只加载 [plugins] enable 点名的）；公开版默认集合。"""

from __future__ import annotations

import sys
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marglot import cli
from marglot.builtin import BUILTIN
from marglot.plugins import ENTRY_GROUP, PluginError, available_plugins, enabled_names
from marglot.server import create_app

TOOL = Path(__file__).resolve().parents[1]
EXAMPLE = TOOL / "examples" / "marglot-hello"
H = {"X-Paper-Review": "1"}


def public_config_with_hello() -> str:
    """仓库自带的 config.toml（公开版，无 [plugins]）复制到别处，repo 改成绝对路径，再点名 hello。"""
    text = (TOOL / "config.toml").read_text(encoding="utf-8").replace('repo = "."', f'repo = "{TOOL}"')
    return text + '\n[plugins]\nenable = ["hello"]\n'


@pytest.fixture
def installed(monkeypatch):
    """模拟 pip install examples/marglot-hello：把包放进 sys.path，并让 entry points 列出它（另加一个坏的）。"""
    monkeypatch.syspath_prepend(str(EXAMPLE))
    loaded = []

    def fake(group=None):
        assert group == ENTRY_GROUP
        loaded.append(group)
        return [EntryPoint("hello", "marglot_hello:PLUGIN", ENTRY_GROUP),
                EntryPoint("broken", "marglot_hello_missing:PLUGIN", ENTRY_GROUP),
                EntryPoint("wrong", "marglot_hello:_setup", ENTRY_GROUP)]

    import importlib.metadata

    monkeypatch.setattr(importlib.metadata, "entry_points", fake)
    yield loaded
    sys.modules.pop("marglot_hello", None)


def test_only_named_entry_points_are_loaded(installed):
    assert available_plugins(BUILTIN, {}) == BUILTIN  # 没点名：一个都不加载（连 entry points 都不查）
    assert installed == []
    assert "marglot_hello" not in sys.modules
    plugins = available_plugins(BUILTIN, {"enable": ["hello"]})
    assert plugins[-1].name == "hello" and "marglot_hello" in sys.modules
    assert "broken" not in [p.name for p in plugins]  # 已安装但没点名：不 import
    with pytest.raises(PluginError, match="没有找到"):
        available_plugins(BUILTIN, {"enable": ["nope"]})
    with pytest.raises(PluginError, match="必须指向"):
        available_plugins(BUILTIN, {"enable": ["wrong"]})


def test_example_plugin_works_without_core_changes(cfg, tmp_path, installed):
    table = {**cfg.extra.get("plugins", {}), "hello": {"greeting": "你好"}}
    table["enable"] = [*table.get("enable", []), "hello"]
    client = TestClient(create_app(cfg, "example", tmp_path, plugin_table=table), base_url="http://127.0.0.1")
    assert client.get("/api/x-hello").json()["greeting"] == "你好"
    client.post("/api/papers/example/annotations", json={"para_id": "p1", "text": "x"}, headers=H)
    client.post("/api/papers/example/rounds/submit", json={}, headers=H)
    assert client.get("/api/x-hello").json()["rounds"] == [1]
    assert "hello" in client.get("/api/plugins").json()["enabled"]


def test_example_plugin_cli_command(tmp_path, installed, capsys):
    config = tmp_path / "config.toml"
    config.write_text(public_config_with_hello(), encoding="utf-8")
    assert cli.main(["hello", "--config", str(config), "--paper", "example"]) == 0
    assert "hello，" in capsys.readouterr().out



def test_config_decides_plugin_commands(tmp_path, installed, capsys):
    """--config 指定的配置决定解析器里有哪些插件子命令：先读 --config，再构造解析器（子命令前后、--config=… 都行）。"""
    config = tmp_path / "config.toml"
    config.write_text(public_config_with_hello(), encoding="utf-8")
    with pytest.raises(SystemExit):  # 默认配置没有点名 hello：不是可用的子命令
        cli.main(["hello", "--paper", "example"])
    capsys.readouterr()
    assert cli.main(["--config", str(config), "hello", "--paper", "example"]) == 0
    assert cli.main([f"--config={config}", "hello", "--paper", "example"]) == 0
    assert cli.main(["hello", f"--config={config}", "--paper", "example"]) == 0
    assert capsys.readouterr().out.count("hello，") == 3
    with pytest.raises(SystemExit):
        cli.main(["--config", str(config), "--help"])
    assert "示例插件：打印问候" in capsys.readouterr().out
    # 显式给的配置读不到：报错，而不是悄悄退回默认集合
    assert cli.main(["--config", str(tmp_path / "missing.toml"), "list"]) == 2
    assert "读取配置" in capsys.readouterr().err


def test_public_default_set():
    names = enabled_names(BUILTIN, {})
    for off in ("builds", "zh-en-sync", "sync-badges", "evidence", "evidence-ui", "round-events"):
        assert off not in names
    for on in ("access-loopback", "store-sqlite", "source-latex", "render-latex", "katex", "diff-rounds", "floats",
               "export-md", "reading-progress", "toc", "rail", "drafts", "mobile-dock", "diff-view", "shortcuts-help"):
        assert on in names


def test_private_config_enables_everything(cfg):
    assert set(enabled_names(BUILTIN, cfg.extra.get("plugins", {}))) == {p.name for p in BUILTIN}
