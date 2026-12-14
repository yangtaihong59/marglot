"""全局插件选择跨 Web、CLI、重启共享，主配置只读。"""

import json

import pytest
from fastapi.testclient import TestClient

from conftest import serve
from marglot import cli, config, plugin_settings
from marglot.builtin import BUILTIN
from marglot.plugins import PluginError
from marglot.server import create_app

URL = "http://127.0.0.1:42137"
API = "/api/plugins/settings"
HEADERS = {"Origin": URL, "X-Paper-Review": "1"}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


def test_dependencies_reload_and_config_priority(demo_cfg, tmp_path):
    path = demo_cfg.path
    raw = path.read_bytes() + b'\n# handmade\n[plugins]\nenable  = [ ] # keep\n[plugins.builds]\ntools = ["make"]\n'
    path.write_bytes(raw)
    app = create_app(config.load(path), "demo", tmp_path / "state")
    route = "/api/papers/demo/evidence"
    with TestClient(app, base_url=URL, headers=HEADERS) as client:
        assert client.get(route).status_code == 404
        listing = client.post(API, json={}).json()
        titles = {item["name"]: item["display_name"] for item in listing["plugins"]}
        for plugin in BUILTIN:
            assert titles[plugin.name] == plugin.display_name
            assert any("一" <= char <= "龥" for char in plugin.display_name)
        revision = listing["revision"]
        body = {"name": "evidence-ui", "enabled": True, "revision": revision}
        msg = client.post(API, json=body).json()["confirmation"]
        assert "一并开启 evidence" in msg and "写入" in msg
        assert not plugin_settings.settings_path(demo_cfg).exists()
        assert "enabled" not in client.post(API, json={**body, "confirmation": True}).json()
        result = client.post(API, json={**body, "confirmation": msg}).json()
        assert {"evidence-ui", "evidence"} <= set(result["enabled"])
        assert client.get(route).status_code == 200
        assert "evidence.css" in client.get("/").text
        assert client.post(API, json=body).status_code == 409
        body = {"name": "evidence", "enabled": False, "revision": result["revision"]}
        msg = client.post(API, json=body).json()["confirmation"]
        assert "一并关闭 evidence-ui" in msg
        assert client.get(route).status_code == 200
        assert client.post(API, json={**body, "confirmation": msg}).is_success
        assert client.get(route).status_code == 404
        assert "evidence.css" not in client.get("/").text
    assert path.read_bytes() == raw
    assert plugin_settings.table_for(config.load(path))["builds"] == {"tools": ["make"]}
    path.write_bytes(raw.replace(b"[ ]", b'["evidence", "evidence-ui", "builds"]'))
    host = create_app(config.load(path), "demo", tmp_path / "new-state").state.plugins
    assert "builds" in host.enabled and "evidence" not in host.enabled and "evidence-ui" not in host.enabled


def test_loopback_origin_and_guards(demo_cfg, tmp_path):
    with TestClient(create_app(demo_cfg, "demo", tmp_path), base_url=URL) as client:
        for headers in ({}, {"Origin": URL}, {"X-Paper-Review": "1"}, {**HEADERS, "Origin": "http://localhost:42137"},
                        {**HEADERS, "Sec-Fetch-Site": "cross-site"}, {**HEADERS, "Host": "example.com"}):
            assert client.post(API, json={}, headers=headers).status_code == 403
        listing = client.post(API, json={}, headers=HEADERS).json()
        fixed = [p["name"] for p in listing["plugins"] if p["fixed"]]
        assert {"access-loopback", "store-sqlite"} <= set(fixed)
        for name, enabled in [("not-installed", True), ("../pkg", True), ("builds", "yes"), *((n, False) for n in fixed)]:
            assert client.post(API, headers=HEADERS, json={"name": name, "enabled": enabled,
                                                          "revision": listing["revision"]}).status_code == 422
    assert not plugin_settings.settings_path(demo_cfg).exists()


def test_cli_and_live_service(demo_cfg, tmp_path, capsys):
    path = demo_cfg.path
    path.write_text(path.read_text() + '\n[plugins]\ndisable = ["builds"]\n')
    args = ["--config", str(path), "plugins"]
    with TestClient(create_app(config.load(path), "demo", tmp_path), base_url=URL) as client:
        assert cli.main([*args, "disable", "block-edit"]) == 0
        assert "builds" not in client.get("/api/plugins").json()["enabled"]
        for name, effect in (("block-edit", ".tex"), ("builds", "paper-review.toml")):
            assert cli.main([*args, "enable", name]) == 2
            assert effect in capsys.readouterr().err
            assert name not in client.get("/api/plugins").json()["enabled"]
            assert cli.main([*args, "enable", name, "--yes"]) == 0
            assert name in client.get("/api/plugins").json()["enabled"]
    capsys.readouterr()
    assert cli.main([*args, "list"]) == 0
    enabled = json.loads(capsys.readouterr().out)["enabled"]
    assert {"builds", "block-edit"} <= set(enabled)
    assert create_app(config.load(path), "demo", tmp_path).state.plugins.enabled == enabled
    with pytest.raises(PluginError, match="已变化"):
        plugin_settings.save(plugin_settings.settings_path(demo_cfg), {}, {"builds": False})


def test_settings_browser(browser, demo_cfg, tmp_path):
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state"))
    page = browser.new_page(viewport={"width": 1600, "height": 900}, reduced_motion="reduce")
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    measure = """sel => {
      const el = document.querySelector(sel);
      const body = el.closest('.win-body');
      const er = el.getBoundingClientRect();
      const br = body.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return {
        width: er.width,
        left: er.left - br.left,
        right: br.left + body.clientWidth - er.right,
        pad: [cs.paddingLeft, cs.paddingRight],
      };
    }"""
    try:
        page.goto(url)
        page.click("#settings-btn")
        assert page.get_by_role("heading", name="文档显示", exact=True).is_visible()
        general_box = page.evaluate(measure, ".settings-pane")
        page.click("[data-section=plugins]")
        toggle = page.locator("input[data-plugin-id=evidence]")
        assert toggle.is_checked()
        plugin_box = page.evaluate(measure, ".plugin-pane")
        for box in (general_box, plugin_box):
            assert box["left"] > 0 and box["left"] == pytest.approx(box["right"], abs=1), box
        assert general_box["width"] == pytest.approx(plugin_box["width"], abs=1)
        assert general_box["pad"] == plugin_box["pad"]
        for name, title in (("zh-en-sync", "中英同步"), ("builds", "编译"), ("evidence", "证据"),
                            ("evidence-ui", "证据界面"), ("round-events", "轮次事件"), ("sync-badges", "同步徽标"),
                            ("block-edit", "按块编辑"), ("style-memory", "写作倾向"),
                            ("rail", "批注列表"), ("figures", "文档图片"), ("render-latex", "文档渲染")):
            row = page.locator(f'.plugin-row:has([data-plugin-id="{name}"])')
            assert row.locator("strong").inner_text() == title
            assert row.locator("small").inner_text().split(" · ")[0] == name
            assert title in row.get_by_role("switch").get_attribute("aria-label")
        assert page.locator("input[data-plugin-id=access-loopback]").is_disabled()
        messages = []

        def dismiss(dialog):
            messages.append(dialog.message)
            dialog.dismiss()

        page.once("dialog", dismiss)
        toggle.click()
        page.locator(".plugin-pane:not([aria-busy])").wait_for()
        assert "evidence-ui" in messages[0] and toggle.is_checked()
        page.once("dialog", lambda dialog: dialog.accept())
        with page.expect_navigation():
            toggle.click()
        assert not toggle.is_checked()
        assert not page.locator("input[data-plugin-id=evidence-ui]").is_checked()
        assert "evidence-ui" not in page.locator('meta[name="marglot-plugins"]').get_attribute("content")
        # 模拟另一个窗口中尚未保存的编辑。主动操作要拦住，来自 CLI 的变化要延迟刷新。
        page.evaluate("""() => {
          const area = document.createElement('textarea');
          area.id = 'draft';
          area.value = '编辑中';
          document.body.append(area);
        }""")
        builds = page.locator("input[data-plugin-id=builds]")
        builds.click()
        assert "请先保存" in page.locator("#toast").inner_text() and builds.is_checked()
        assert cli.main(["plugins", "disable", "builds", "--config", str(demo_cfg.path)]) == 0
        page.locator("#toast", has_text="插件已变更").wait_for()
        assert page.locator("#draft").input_value() == "编辑中"
        with page.expect_navigation():
            page.locator("#draft").evaluate("el => el.remove()")
        assert not builds.is_checked()
        page.once("dialog", dismiss)
        builds.click()
        page.locator(".plugin-pane:not([aria-busy])").wait_for()
        assert "paper-review.toml" in messages[-1] and not builds.is_checked()
        assert not errors
    finally:
        page.close()
        server.should_exit = True
        thread.join(5)


def test_failed_build_keeps_active_routes_and_settings(demo_cfg, monkeypatch, tmp_path):
    app = create_app(demo_cfg, "demo", tmp_path)

    def broken(values):
        raise PluginError("路由登记失败")

    monkeypatch.setattr(app, "build", broken)
    with TestClient(app, base_url=URL, headers=HEADERS) as client:
        rev = client.post(API, json={}).json()["revision"]
        res = client.post(API, json={"name": "evidence-ui", "enabled": False, "revision": rev})
        assert res.status_code == 422 and "路由登记失败" in res.json()["detail"]
        assert "evidence.css" in client.get("/").text
        assert not plugin_settings.settings_path(demo_cfg).exists()
        assert client.post(API, json={}).json()["revision"] == rev
