"""每个内置插件单独关闭：后端对应接口与命令整体消失、其余照常；浏览器端页面无报错、对应界面消失。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from marglot import cli
from marglot.builtin import BUILTIN
from marglot.server import create_app
from conftest import page_plugins, tbl

H = {"X-Paper-Review": "1"}


def closure(name: str) -> list[str]:
    """name 及所有（传递）依赖它的插件：关掉 name 时必须一起关。"""
    out = {name}
    changed = True
    while changed:
        changed = False
        for p in BUILTIN:
            if p.name not in out and out & set(p.requires):
                out.add(p.name)
                changed = True
    return sorted(out)


def client_without(cfg, tmp_path, *names):
    disabled = sorted({n for name in names for n in closure(name)})
    return TestClient(create_app(cfg, "example", tmp_path, plugin_table=tbl(disabled)), base_url="http://127.0.0.1")


@pytest.fixture
def plugins_off(monkeypatch):
    """命令行：让 config.toml 的 [plugins] 关掉给定插件。"""
    from marglot import config as configmod

    real = configmod.load

    def apply(*names):
        disabled = sorted({n for name in names for n in closure(name)})

        def load(path=None, repo=None):
            loaded = real(path, repo)
            loaded.extra = {**loaded.extra, "plugins": tbl(disabled)}
            return loaded

        monkeypatch.setattr(configmod, "load", load)

    return apply


REQUIRED = {"access-loopback", "store-sqlite"}  # 必须启用：关闭时拒绝启动（见 test_access_store.py）


def test_every_builtin_can_be_disabled_alone(cfg, tmp_path):
    for plugin in [p for p in BUILTIN if p.name not in REQUIRED]:
        client = client_without(cfg, tmp_path / plugin.name, plugin.name)
        assert client.get("/").status_code == 200
        assert client.get("/api/papers/example/docs").status_code == 200
        # 关掉文档源或渲染时正文无法解析（422，说明缺哪个插件）；其余插件关闭时正文照常
        expect = 422 if plugin.name in ("source-latex", "render-latex") else 200
        assert client.get("/api/papers/example/document").status_code == expect, plugin.name
        enabled = client.get("/api/plugins").json()["enabled"]
        assert plugin.name not in enabled and len(enabled) == len(BUILTIN) - len(closure(plugin.name))


def test_builds_off(cfg, tmp_path, plugins_off, capsys):
    on = TestClient(create_app(cfg, "example", tmp_path / "on"), base_url="http://127.0.0.1")
    assert all("status" in d for d in on.get("/api/papers/example/docs").json()["docs"])
    off = client_without(cfg, tmp_path / "off", "builds")
    assert all("status" not in d for d in off.get("/api/papers/example/docs").json()["docs"])
    assert off.post("/api/papers/example/rebuild?compile=1", headers=H).status_code == 404
    assert off.post("/api/rebuild-all?compile=1", headers=H).status_code == 404
    assert off.post("/api/papers/example/rebuild", headers=H).json()["ok"]  # 重新解析是核心功能
    assert "builds" not in page_plugins(off.get("/").text) and "builds" in page_plugins(on.get("/").text)
    plugins_off("builds")
    assert cli.main(["rebuild", "--paper", "example", "--compile", "--state-dir", str(tmp_path)]) == 2
    assert "builds" in capsys.readouterr().err


def test_pages_off(cfg, tmp_path):
    on = TestClient(create_app(cfg, "example", tmp_path / "on"), base_url="http://127.0.0.1")
    assert "pages" in on.get("/api/papers/example/document").json()
    off = client_without(cfg, tmp_path / "off", "pages")
    assert "pages" not in off.get("/api/papers/example/document").json()
    off.post("/api/papers/example/annotations", json={"para_id": "p1", "text": "x"}, headers=H)
    assert off.post("/api/papers/example/rounds/submit", json={}, headers=H).status_code == 200
    assert off.app.state.registry.store("example").get_meta("pages_r1") is None
    assert list((tmp_path / "off" / "example" / "events").glob("round-1-*.json"))  # 其余插件照常


@pytest.mark.parametrize("name,argv", [("export-md", ["export", "--paper", "example", "--no-locations"]),
                                       ("export-md", ["reply", "--paper", "example", "--id", "1", "--status", "replied"]),
                                       ("export-md", ["dedupe", "--paper", "example"]),
                                       ("init-docs", ["init-docs", "--paper", "example"])])
def test_cli_plugin_commands_off(tmp_path, plugins_off, capsys, name, argv):
    plugins_off(name)
    assert cli.main([*argv, "--state-dir", str(tmp_path)]) == 2
    assert "未启用" in capsys.readouterr().err


def test_cli_export_on(tmp_path, capsys):
    assert cli.main(["export", "--paper", "example", "--no-locations", "--state-dir", str(tmp_path)]) == 0
    assert '"count": 0' in capsys.readouterr().out


def test_init_docs_off(cfg, tmp_path):
    on = TestClient(create_app(cfg, "example", tmp_path / "on"), base_url="http://127.0.0.1")
    assert "toml" in on.get("/api/papers/example/docs/declaration").json()
    off = client_without(cfg, tmp_path / "off", "init-docs")
    assert off.get("/api/papers/example/docs/declaration").status_code == 404
    assert off.get("/api/papers/example/docs").json()["declaration"]  # 清单本身是核心功能


def test_help_text_independent_of_plugins(plugins_off, capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    full = capsys.readouterr().out
    assert "{serve,export,reply,rebuild,sync-reader,dedupe,init-docs,image-review,sync,pdf-evidence,evidence,skeleton,style,video,xref,note,round,reads,ui,brief,links,list,tasks,doctor,init-config,plugins,migrate-langs,upgrade,mcp}" in full
