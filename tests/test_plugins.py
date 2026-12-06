"""插件核心：声明校验、启用与依赖解析、事件、路由与命令行登记；内置插件 evidence / evidence-ui / round-events 关闭后的行为。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from marglot import cli
from marglot.builtin import BUILTIN
from marglot.plugins import Plugin, PluginError, PluginHost, enabled_names, resolve_order
from marglot.server import create_app
from conftest import tbl

H = {"X-Paper-Review": "1"}


def noop(ctx):
    return None


def mk(name, requires=(), default=True, setup=noop):
    return Plugin(name=name, version="1", summary=name, setup=setup, requires=tuple(requires), default=default)


def test_declaration_and_resolution():
    with pytest.raises(PluginError):
        mk("Bad_Name")
    a, b, c = mk("a"), mk("b", ["a"]), mk("c", ["b"], default=False)
    assert enabled_names([a, b, c], {}) == ["a", "b"]
    assert enabled_names([a, b, c], {"enable": ["c"]}) == ["a", "b", "c"]
    assert [p.name for p in resolve_order([c, b, a], ["c", "b", "a"])] == ["a", "b", "c"]
    with pytest.raises(PluginError, match="未启用"):  # 关掉被依赖的插件而不关依赖它的：报错，不隐式拉起
        PluginHost([a, b], {"disable": ["a"]})
    with pytest.raises(PluginError, match="不存在"):
        enabled_names([a], {"disable": ["zzz"]})
    with pytest.raises(PluginError, match="循环"):
        resolve_order([mk("x", ["y"]), mk("y", ["x"])], ["x", "y"])
    with pytest.raises(PluginError, match="重名"):
        resolve_order([mk("a"), mk("a")], ["a"])
    with pytest.raises(PluginError, match="资源路径"):
        PluginHost([mk("a", setup=lambda ctx: ctx.add_script("../secret.js"))])


def test_services_require_declared_dependency():
    seen = {}
    provider = mk("prov", setup=lambda ctx: ctx.provide("answer", 42))

    def use(ctx):
        seen["v"] = ctx.service("prov", "answer")

    PluginHost([provider, mk("user", ["prov"], setup=use)])
    assert seen["v"] == 42
    with pytest.raises(PluginError, match="未声明依赖"):
        PluginHost([provider, mk("sneaky", setup=lambda ctx: ctx.service("prov", "answer"))])


def test_event_handler_failure_is_isolated():
    calls = []

    def setup(ctx):
        ctx.on("round.submitted", lambda **kw: 1 / 0)
        ctx.on("round.submitted", lambda **kw: calls.append(kw["round"]))

    host = PluginHost([mk("flaky", setup=setup)])
    host.emit("round.submitted", round=3)
    assert calls == [3] and host.errors[0]["plugin"] == "flaky" and "ZeroDivisionError" in host.errors[0]["error"]
    with pytest.raises(PluginError, match="未知事件"):
        PluginHost([mk("bad", setup=lambda ctx: ctx.on("nope.event", print))])


def test_builtin_default_set_and_listing(cfg, tmp_path):
    client = TestClient(create_app(cfg, "example", tmp_path), base_url="http://127.0.0.1")
    data = client.get("/api/plugins").json()
    assert data["enabled"] == ["access-loopback", "store-sqlite", "source-latex", "render-latex", "katex", "figures", "floats", "zh-en-sync", "diff-rounds",
                               "builds", "pages", "pdf-view", "export-md", "init-docs", "evidence", "evidence-ui", "round-events",
                               "diff-view", "sync-badges", "reading-progress", "toc", "rail", "drafts", "mobile-dock",
                               "shortcuts-help"]
    html = client.get("/").text
    # 插件资源在 plugins.js 之后、app.js 之前；占位符不残留
    assert html.index("static/plugins.js") < html.index("static/evidence.js") < html.index("static/app.js")
    assert 'href="static/evidence.css"' in html and "{{PLUGIN" not in html


def test_disable_evidence(cfg, tmp_path):
    app = create_app(cfg, "example", tmp_path, plugin_table=tbl(["evidence", "evidence-ui"]))
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.get("/api/papers/example/evidence").status_code == 404
    html = client.get("/").text
    assert "evidence.js" not in html and "evidence.css" not in html and "static/plugins.js" in html
    with pytest.raises(PluginError, match="evidence"):  # 只关后端、保留前端：依赖不满足，启动即报错
        create_app(cfg, "example", tmp_path, plugin_table=tbl(["evidence"]))


def test_round_events_plugin(cfg, tmp_path):
    pid = cfg.papers[0].id
    for disabled, expect in (([], 1), (["round-events"], 0)):
        state = tmp_path / ("off" if disabled else "on")
        client = TestClient(create_app(cfg, pid, state, plugin_table=tbl(disabled)), base_url="http://127.0.0.1")
        client.post(f"/api/papers/{pid}/annotations", json={"para_id": "p1", "text": "x"}, headers=H)
        assert client.post(f"/api/papers/{pid}/rounds/submit", json={}, headers=H).status_code == 200
        assert len(list((state / pid / "events").glob("round-1-*.json"))) == expect
        # 页数记录属于插件 pages，与 round-events 无关
        assert client.app.state.registry.store(pid).get_meta("pages_r1") is not None


def test_third_party_plugin_contract(cfg, tmp_path):
    """第三方插件经 create_app(plugins=...) 显式传入：加路由、订阅事件、经声明的依赖取服务。"""
    seen = []

    def setup(ctx):
        def routes(app, services):
            @app.get("/api/x-hello")
            def hello() -> dict:
                return {"papers": len(services["cfg"].papers), "greeting": ctx.config.get("greeting")}
        ctx.add_routes(routes)
        ctx.on("round.submitted", lambda submitted, **kw: seen.append(submitted["round"]))

    extra = mk("x-hello", setup=setup)
    app = create_app(cfg, "example", tmp_path, plugins=(*BUILTIN, extra), plugin_table=tbl(**{"x-hello": {"greeting": "hi"}}))
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.get("/api/x-hello").json()["greeting"] == "hi"
    client.post("/api/papers/example/annotations", json={"para_id": "p1", "text": "x"}, headers=H)
    client.post("/api/papers/example/rounds/submit", json={}, headers=H)
    assert seen == [1]


def test_cli_plugin_command_respects_config(cfg, tmp_path, monkeypatch, capsys):
    from marglot import config as configmod

    real = configmod.load

    def load(path=None, repo=None):
        loaded = real(path, repo)
        loaded.extra = {**loaded.extra, "plugins": tbl(["evidence", "evidence-ui"])}
        return loaded

    monkeypatch.setattr(configmod, "load", load)
    assert cli.main(["evidence", "list", "--paper", "example", "--evidence-repo", str(tmp_path)]) == 2
    assert "未启用" in capsys.readouterr().err


def test_event_payload_shape_unchanged(cfg, tmp_path):
    pid = cfg.papers[0].id
    client = TestClient(create_app(cfg, pid, tmp_path), base_url="http://127.0.0.1")
    client.post(f"/api/papers/{pid}/annotations", json={"para_id": "p1", "text": "x"}, headers=H)
    client.post(f"/api/papers/{pid}/rounds/submit", json={"note": "n"}, headers=H)
    event = json.loads(next((tmp_path / pid / "events").glob("round-1-*.json")).read_text(encoding="utf-8"))
    assert set(event) == {"event", "paper", "paper_dir", "round", "count", "docs", "doc_totals", "submitted_at",
                          "commit", "sync_tag", "note", "written_at"}
