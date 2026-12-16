"""P6：第三方插件经 entry points 加载（只加载 [plugins] enable 点名的）；默认预设。"""

from __future__ import annotations

import json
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
    """复制示例配置，使用绝对仓库路径，并把 hello 加入已有的插件列表。"""
    text = (TOOL / "config.toml").read_text(encoding="utf-8").replace('repo = "."', f'repo = "{TOOL}"')
    return text.replace("\nenable = [", '\nenable = ["hello", ', 1)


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


def test_default_preset_only_applies_to_builtins(installed):
    plugins = available_plugins(BUILTIN, {})
    # 视频审阅按需启用。其余内置插件继续全部启用，未点名的第三方插件不得出现。
    assert set(enabled_names(plugins, {})) == {p.name for p in BUILTIN} - {"video-review", "image-review"}
    assert set(enabled_names(plugins, {"enable": []})) == {p.name for p in BUILTIN if p.default}
    assert not installed  # 默认预设不触发第三方插件发现


def test_local_config_matches_default_preset():
    from marglot import config
    from marglot.builtin import PRESETS

    cfg = config.load(TOOL / "config.toml")
    assert cfg.extra["plugins"]["enable"] == list(PRESETS["default"])


def test_installed_plugins_in_settings(demo_cfg, tmp_path, installed, monkeypatch):
    from marglot.plugins import Plugin

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    url = "http://localhost:40211"
    api = "/api/plugins/settings"
    app = create_app(demo_cfg, "demo", tmp_path)
    with TestClient(app, base_url=url, headers={**H, "Origin": url}) as client:
        listing = client.post(api, json={}).json()
        hello = next(p for p in listing["plugins"] if p["name"] == "hello")
        assert hello["display_name"] == "hello"
        assert hello["source"] == "third-party" and hello["tier"] == "extension" and hello["category"] == "其他"
        assert hello["summary"] and not hello["enabled"]
        assert "marglot_hello" not in sys.modules
        body = {"name": "hello", "enabled": True, "revision": listing["revision"]}
        assert client.post(api, json={**body, "name": "broken"}).status_code == 422
        # 无写目录/执行权限的第三方插件直接生效，不弹确认。
        result = client.post(api, json=body).json()
        assert "confirmation" not in result
        assert client.get("/api/x-hello").status_code == 200
        active = client.post(api, json={}).json()["plugins"]
        active_hello = next(p for p in active if p["name"] == "hello")
        assert active_hello["display_name"] == "hello" and active_hello["source"] == "third-party"
        off = client.post(api, json={"name": "hello", "enabled": False, "revision": result["revision"]}).json()
        assert client.get("/api/x-hello").status_code == 404

        # 带写入/执行权限的第三方插件必须经服务端 confirmation 校验。
        import importlib.metadata

        priv = Plugin("hello-priv", "1", "带权限第三方", lambda ctx: None, default=False,
                      capabilities=("write:/tmp/hello-out", "exec:echo"))
        monkeypatch.setattr(importlib.metadata, "entry_points", lambda group=None: [EntryPoint("hello-priv", "fake:priv", ENTRY_GROUP)])
        monkeypatch.setattr(EntryPoint, "load", lambda ep: priv)
        body2 = {"changes": {"hello-priv": True}, "revision": off["revision"]}
        msg = client.post(api, json=body2).json()["confirmation"]
        assert "第三方" in msg and "写入 /tmp/hello-out" in msg and "执行命令 echo" in msg
        assert "enabled" not in client.post(api, json={**body2, "confirmation": True}).json()
        ok = client.post(api, json={**body2, "confirmation": msg}).json()
        assert "hello-priv" in ok["enabled"]


def test_cli_validates_third_party_routes_before_saving(demo_cfg, tmp_path, installed, monkeypatch, capsys):
    from marglot.plugin_settings import settings_path
    from marglot.plugins import Plugin

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    args = ["plugins", "--config", str(demo_cfg.path), "--state-dir", str(tmp_path / "s")]
    assert cli.main([*args, "list", "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)["plugins"]
    assert any(p["name"] == "hello" and not p["enabled"] and p["source"] == "third-party" and p["category"] == "其他" for p in entries)
    assert "marglot_hello" not in sys.modules

    def bad_routes(app, services):
        raise RuntimeError("invalid routes")

    monkeypatch.setattr(EntryPoint, "load", lambda ep: Plugin("hello", "1", "test", lambda ctx: ctx.add_routes(bad_routes)))
    assert cli.main([*args, "enable", "hello", "--yes"]) == 2
    assert "invalid routes" in capsys.readouterr().err
    assert not settings_path(demo_cfg).exists()
