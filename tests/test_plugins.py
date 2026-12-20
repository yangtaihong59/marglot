"""插件核心：声明校验、启用与依赖解析、事件、路由与命令行登记；内置插件 evidence / evidence-ui / round-events 关闭后的行为。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from marglot import cli
from marglot.builtin import BUILTIN
from marglot.plugins import Plugin, PluginError, PluginHost, enabled_names, resolve_order
from marglot.server import create_app
from conftest import page_plugins, tbl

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
    assert data["enabled"] == ["access-loopback", "store-sqlite", "source-latex", "render-latex", "lang-profiles", "katex", "figures", "floats", "lang-sync", "diff-rounds",
                               "builds", "pages", "pdf-view", "export-md", "init-docs", "evidence", "evidence-ui", "round-events",
                               "diff-view", "sync-badges", "reading-progress", "word-count", "toc", "rail", "drafts", "skeleton", "block-edit", "style-memory", "search", "crossrefs"]
    html = client.get("/").text
    # 插件样式在正文样式之后、壳样式之前，插件清单写进 meta；占位符不残留
    assert html.index("static/content.css") < html.index('href="static/evidence.css"') < html.index("static/shell.css")
    assert "evidence-ui" in page_plugins(html)
    assert "{{" not in html


def test_disable_evidence(cfg, tmp_path):
    app = create_app(cfg, "example", tmp_path, plugin_table=tbl(["evidence", "evidence-ui"]))
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.get("/api/papers/example/evidence").status_code == 404
    html = client.get("/").text
    assert "evidence.css" not in html and "evidence-ui" not in page_plugins(html)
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


@pytest.mark.parametrize("bilingual", [False, True])
def test_fresh_paper_without_plugins_section(tmp_path, monkeypatch, bilingual):
    from marglot import config, tools
    from marglot.builtin import PRESETS

    monkeypatch.setattr(config, "DEFAULT_CONFIG", tmp_path / "absent.toml")
    repo = tmp_path / "repo"
    ms = repo / "sample" / "manuscript"
    ms.mkdir(parents=True)
    source = "\\documentclass{article}\n\\begin{document}\n%%¶ intro-01\nHello.\n\\end{document}\n"
    (ms / "main.tex").write_text(source)
    if bilingual:
        (ms / "zh").mkdir()
        (ms / "zh/main.tex").write_text(source.replace("Hello.", "你好。"))
    # 覆盖没有配置文件和已有配置但没有 [plugins] 的情况。
    if bilingual:
        (repo / "marglot.toml").write_text('repo = "."\n')
    cfg = config.load(repo=repo)
    expected = ("builds", "skeleton", "lang-sync", "sync-badges", "evidence", "evidence-ui", "round-events", "block-edit", "style-memory", "search", "crossrefs")
    assert PRESETS["default"] == expected
    original = tools.run

    calls = []

    def run(owner, *args, **kwargs):
        calls.append(owner)
        return original(owner, *args, **kwargs)

    monkeypatch.setattr(tools, "run", run)
    state = tmp_path / "state"
    with TestClient(create_app(cfg, "sample", state), base_url="http://127.0.0.1") as client:
        assert set(expected) <= set(page_plugins(client.get("/").text))
        catalog = client.get("/api/plugins").json()
        assert not catalog["errors"]
        assert set(expected) <= set(catalog["enabled"])
        assert set(expected) <= {item["name"] for item in catalog["plugins"] if item["default"]}
        url = "/api/papers/sample/"
        doc = client.get(url + "document").json()
        assert doc["stats"]["aligned"] == int(bilingual)
        if bilingual:
            assert doc["header"]["sync"]["check_ok"] and any("sync" in row for row in doc["rows"])
        else:
            assert "sync" not in doc["header"] and all("sync" not in row for row in doc["rows"])
        entry = client.get(url + "docs").json()["docs"][0]
        assert entry["sync"] is bilingual and not entry["status"]["can_compile"]
        assert client.post(url + "rebuild?compile=1", headers=H).json()["compile"]["skipped"]
        assert not (state / "sample/builds").exists()
        assert not client.get(url + "evidence").json()["has_store"]
        assert all(not layer["items"] for layer in client.get(url + "style").json().values())
        assert not (state / "sample/events").exists()
        preview = client.get(url + "docs/declaration").json()["toml"]
        assert "默认启用 builds 和 block-edit" in preview and "写回 .tex" in preview
    assert "builds" not in calls and ("lang-sync" in calls) is bilingual
    assert (ms / "main.tex").read_text() == source
    assert not (ms.parent / "paper-session").exists()


def test_declared_sync_default_and_opt_out(demo_cfg):
    paper = demo_cfg.paper("demo")
    declaration = paper.dir / "paper-review.toml"
    docs = '[[docs]]\nid = "main"\nzh = "zh/main.tex"\nen = "main.tex"\n'
    declaration.write_text(docs)
    assert paper.doc("main").sync
    declaration.write_text(docs + "sync = false\n")
    assert not paper.doc("main").sync
    declaration.write_text(docs.replace('zh = "zh/main.tex"\n', '') + "sync = true\n")
    assert not paper.doc("main").sync


def test_bundled_default_preset_does_not_drift():
    """随包默认清单必须同步组合根，minimal与显式禁用仍优先。"""
    import tomllib
    from pathlib import Path
    from marglot.builtin import PRESETS
    from marglot.init_config import render

    bundled = tomllib.loads((Path(__file__).resolve().parents[1]/'config.toml').read_text())['plugins']
    assert bundled['enable'] == list(PRESETS['default'])
    assert 'search' in PluginHost(BUILTIN, bundled).enabled
    minimal = tomllib.loads(render('minimal'))['plugins']
    assert minimal['enable'] == [] and 'search' not in PluginHost(BUILTIN, minimal).enabled
    from marglot.plugin_settings import overlay
    assert 'search' not in PluginHost(BUILTIN, overlay(bundled, {'search':False})).enabled


def test_search_personal_override_is_preserved(demo_cfg, tmp_path):
    """真实设置读取及HTTP加载不重写个人覆盖，显式停用search生效。"""
    from marglot import plugin_settings
    from marglot.builtin import PRESETS

    demo_cfg.extra['plugins'] = {'enable':list(PRESETS['default'])}
    path = plugin_settings.settings_path(demo_cfg)
    path.parent.mkdir(parents=True,exist_ok=True)
    original = b'{"drafts":true,"search":false}\n'
    path.write_bytes(original)
    with TestClient(create_app(demo_cfg,'demo',tmp_path/'state'),base_url='http://127.0.0.1') as c:
        enabled = c.get('/api/plugins').json()['enabled']
        assert 'drafts' in enabled and 'search' not in enabled
        assert c.get('/api/papers/demo/search').status_code == 404
    assert path.read_bytes() == original
    assert plugin_settings.read(path) == {'drafts':True,'search':False}
