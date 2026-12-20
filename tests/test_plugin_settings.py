"""全局插件选择跨 Web、CLI、重启共享，主配置只读；官方插件分层分类与设置页交互。"""

from dataclasses import replace
from importlib.metadata import EntryPoint
import json

import pytest
from fastapi.testclient import TestClient

from conftest import serve
from marglot import cli, config, mcp, plugin_settings
from marglot.builtin import BUILTIN
from marglot.plugins import (
    CATEGORIES,
    DEFAULT_CATEGORY,
    ENTRY_GROUP,
    Plugin,
    PluginError,
    plugin_category,
    plugin_source,
    plugin_tier,
)
from marglot.server import create_app

URL = "http://127.0.0.1:42137"
API = "/api/plugins/settings"
HEADERS = {"Origin": URL, "X-Paper-Review": "1"}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


def test_builtin_categories_and_official_source_rules():
    assert 5 <= len(CATEGORIES) <= 7
    for plugin in BUILTIN:
        assert plugin.category in CATEGORIES, f"{plugin.name} 分类不在允许列表中：{plugin.category!r}"
        assert plugin_source(plugin) == "official"
        expected_tier = "base" if (plugin.default or plugin.essential) else "extension"
        assert plugin_tier(plugin) == expected_tier
    # 第三方插件无法自称官方：Plugin 没有 source 字段，且即便同名或复制 BUILTIN 实例也只能是 third-party。
    with pytest.raises(TypeError):
        Plugin("fake", "1", "x", lambda ctx: None, source="official")  # type: ignore[call-arg]
    clone = replace(BUILTIN[0], category="存储与访问")
    assert plugin_source(clone) == "third-party"
    assert plugin_tier(clone) == "extension"
    no_cat = Plugin("custom-ext", "1", "第三方扩展", lambda ctx: None, default=True)
    assert plugin_source(no_cat) == "third-party"
    assert plugin_tier(no_cat) == "extension"
    assert plugin_category(no_cat) == DEFAULT_CATEGORY


def test_dependencies_batch_preview_reload_and_config_priority(demo_cfg, tmp_path):
    path = demo_cfg.path
    raw = path.read_bytes() + b'\n# handmade\n[plugins]\nenable  = [ ] # keep\n[plugins.builds]\ntools = ["make"]\n'
    path.write_bytes(raw)
    app = create_app(config.load(path), "demo", tmp_path / "state")
    route = "/api/papers/demo/evidence"
    with TestClient(app, base_url=URL, headers=HEADERS) as client:
        assert client.get(route).status_code == 404
        listing = client.post(API, json={}).json()
        assert listing["categories"] == list(CATEGORIES)
        by_name = {item["name"]: item for item in listing["plugins"]}
        for plugin in BUILTIN:
            item = by_name[plugin.name]
            assert item["display_name"] == plugin.display_name
            assert any("一" <= char <= "龥" for char in plugin.display_name)
            assert item["source"] == "official"
            assert item["tier"] == ("base" if (plugin.default or plugin.essential) else "extension")
            assert item["category"] == plugin.category
        revision = listing["revision"]
        # 预检批量改动：开启 evidence-ui 自动联动 evidence，但不落盘也不激活路由。
        preview = client.post(API, json={
            "changes": {"evidence-ui": True, "builds": True},
            "revision": revision,
            "preview": True,
        }).json()
        assert preview["changes"] == {"evidence-ui": True, "evidence": True, "builds": True}
        assert preview["linked"] == {"evidence": {"enabled": True, "by": ["evidence-ui"]}}
        assert preview["confirmation"] == ""
        assert not plugin_settings.settings_path(demo_cfg).exists()
        assert client.get(route).status_code == 404

        # 官方插件批量提交直接生效，不要求确认。
        result = client.post(API, json={
            "changes": {"evidence-ui": True, "builds": True},
            "revision": revision,
        }).json()
        assert {"evidence-ui", "evidence", "builds"} <= set(result["enabled"])
        assert client.get(route).status_code == 200
        assert "evidence.css" in client.get("/").text
        # 旧 revision 并发提交被拒（409）。
        assert client.post(API, json={"changes": {"builds": False}, "revision": revision}).status_code == 409

        # 关闭 evidence 自动联动关闭 evidence-ui。
        preview_off = client.post(API, json={
            "changes": {"evidence": False},
            "revision": result["revision"],
            "preview": True,
        }).json()
        assert preview_off["changes"] == {"evidence": False, "evidence-ui": False}
        assert preview_off["linked"] == {"evidence-ui": {"enabled": False, "by": ["evidence"]}}
        off_res = client.post(API, json={"changes": {"evidence": False}, "revision": result["revision"]}).json()
        assert "evidence" not in off_res["enabled"] and "evidence-ui" not in off_res["enabled"]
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


def test_cli_grouped_json_and_mcp_sync(demo_cfg, tmp_path, capsys):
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
    # 默认文本输出按 来源 → 层级 → 分类 分组。
    assert cli.main([*args, "list"]) == 0
    text = capsys.readouterr().out
    assert "官方 · 基础" in text and "官方 · 扩展" in text and "第三方" in text
    assert "[稿件解析与渲染]" in text and "[存储与访问]" in text
    assert text.index("官方 · 基础") < text.index("官方 · 扩展") < text.index("第三方")
    # --json 带 source / tier / category。
    assert cli.main([*args, "list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    enabled = payload["enabled"]
    assert {"builds", "block-edit"} <= set(enabled)
    assert all({"source", "tier", "category"} <= set(item) for item in payload["plugins"])
    assert create_app(config.load(path), "demo", tmp_path).state.plugins.enabled == enabled
    # MCP system.plugins 同步返回 source / tier / category。
    box = mcp.Toolbox(path, state_dir=tmp_path)
    mcp_res = box.call("system", {"action": "plugins"})
    assert not mcp_res["isError"]
    mcp_data = json.loads(mcp_res["content"][0]["text"])
    assert mcp_data["plugins"] == payload["plugins"]
    with pytest.raises(PluginError, match="已变化"):
        plugin_settings.save(plugin_settings.settings_path(demo_cfg), {}, {"builds": False})


def test_settings_browser(browser, demo_cfg, tmp_path):
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state"))
    page = browser.new_page(viewport={"width": 1600, "height": 900}, reduced_motion="reduce")
    page.set_default_timeout(8000)
    errors = []
    dialogs = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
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
        page.locator('.ws[data-ws="1"] .row').first.wait_for()
        # 切到工作区 2 并打开示例论文正文，滚到后面的段落，验证刷新后工作区、窗口与阅读位置都保留。
        page.evaluate("window.Tiling.showWorkspace(2, 'demo', true)")
        page.locator('.ws[data-ws="2"] .doc-root .row').first.wait_for()
        page.evaluate("""() => {
          const body = document.querySelector('.ws[data-ws="2"] .win:has(.doc-root) .win-body');
          body.scrollTop = 240;
          body.dispatchEvent(new Event('scroll'));
        }""")
        page.wait_for_timeout(200)
        page.click("#settings-btn")
        assert page.get_by_role("heading", name="文档显示", exact=True).is_visible()
        general_box = page.evaluate(measure, ".settings-pane")
        page.click("[data-section=plugins]")
        page.locator(".plugin-tier[data-tier=base]").wait_for()

        # 三个分区与分类小组正确，容器宽度居中与常规页一致。
        assert page.locator('.plugin-tier[data-source="official"][data-tier="base"] h3').inner_text() == "官方 · 基础"
        assert page.locator('.plugin-tier[data-source="official"][data-tier="extension"] h3').inner_text() == "官方 · 扩展"
        assert page.locator('.plugin-tier.is-third-party[data-source="third-party"]').is_visible()
        assert "只选择可信插件" in page.locator(".plugin-trust-note").inner_text()
        assert page.locator('.plugin-tier[data-tier="base"] .plugin-cat[data-category="稿件解析与渲染"]').is_visible()
        assert page.locator('.plugin-tier[data-tier="extension"] .plugin-cat[data-category="多语言同步"]').is_visible()
        plugin_box = page.evaluate(measure, ".plugin-pane")
        for box in (general_box, plugin_box):
            assert box["left"] > 0 and box["left"] == pytest.approx(box["right"], abs=1), box
        assert general_box["width"] == pytest.approx(plugin_box["width"], abs=1)
        assert general_box["pad"] == plugin_box["pad"]
        assert page.locator("input[data-plugin-id=access-loopback]").is_disabled()

        # 搜索框按名称和简介筛选。
        search = page.locator(".plugin-search-input")
        search.fill("KaTeX")
        assert page.locator('.plugin-row[data-row-id="katex"]').is_visible()
        assert page.locator('.plugin-row[data-row-id="builds"]').count() == 0
        search.fill("")
        assert page.locator('.plugin-row[data-row-id="evidence"]').is_visible()

        # 开关即时进入草稿：不弹确认、不刷新；联动项即时标出，顶部显示待应用状态栏。
        toggle = page.locator("input[data-plugin-id=evidence]")
        assert toggle.is_checked()
        toggle.click()
        bar = page.locator(".plugin-bar.has-pending")
        bar.wait_for()
        assert "2 项改动，离开设置时自动应用" in bar.inner_text()
        assert not toggle.is_checked()
        assert not page.locator("input[data-plugin-id=evidence-ui]").is_checked()
        assert "将随 证据 一起关闭" in page.locator('.plugin-row[data-row-id="evidence-ui"] .plugin-pending').inner_text()
        assert not dialogs

        # 撤销按钮清空待应用改动，不刷新。
        page.click(".plugin-undo")
        assert toggle.is_checked()
        assert page.locator("input[data-plugin-id=evidence-ui]").is_checked()
        assert page.locator(".plugin-bar.has-pending").count() == 0

        # 再次关闭 evidence，切出插件标签自动一次性提交并刷新；刷新后工作区 2、文档窗口与阅读位置仍在。
        toggle.click()
        page.locator(".plugin-bar.has-pending").wait_for()
        with page.expect_navigation():
            page.click("[data-section=general]")
        page.locator('#ws-list [data-ws="2"].current').wait_for()
        page.locator('.ws[data-ws="2"] .doc-root .row').first.wait_for()
        assert "evidence-ui" not in page.locator('meta[name="marglot-plugins"]').get_attribute("content")
        assert page.evaluate("window.Tiling.state.active") == 2
        assert page.evaluate("document.querySelector('.ws[data-ws=\"2\"] .win:has(.doc-root) .win-body').scrollTop") > 0
        assert not dialogs

        # 失焦（点击别的窗口）也会触发自动应用并刷新。
        page.click("[data-section=plugins]")
        page.locator("input[data-plugin-id=evidence-ui]").wait_for()
        page.locator("input[data-plugin-id=evidence-ui]").click()
        page.locator(".plugin-bar.has-pending", has_text="2 项改动").wait_for()
        assert "将随 证据界面 一起开启" in page.locator('.plugin-row[data-row-id="evidence"] .plugin-pending').inner_text()
        with page.expect_navigation():
            page.locator('.ws[data-ws="2"] .win:has(.doc-root) .win-head').click(position={"x": 10, "y": 10})
        page.locator('#ws-list [data-ws="2"].current').wait_for()
        assert "evidence-ui" in page.locator('meta[name="marglot-plugins"]').get_attribute("content")
        assert not dialogs

        # 模拟未保存的编辑：切换插件进入草稿不阻断，但应用时先提示，不丢编辑。
        page.click("#settings-btn")
        page.click("[data-section=plugins]")
        page.locator("input[data-plugin-id=builds]").wait_for()
        page.evaluate("""() => {
          const area = document.createElement('textarea');
          area.id = 'draft';
          area.value = '编辑中';
          document.body.append(area);
        }""")
        builds = page.locator("input[data-plugin-id=builds]")
        builds.click()
        page.locator(".plugin-bar.has-pending").wait_for()
        page.click(".plugin-apply")
        assert "请先保存" in page.locator("#toast").inner_text()
        assert page.locator("#draft").input_value() == "编辑中"
        page.click(".plugin-undo")
        # 来自 CLI 的变化要延迟刷新直到编辑结束。
        assert cli.main(["plugins", "disable", "builds", "--config", str(demo_cfg.path)]) == 0
        page.locator("#toast", has_text="插件已变更").wait_for()
        assert page.locator("#draft").input_value() == "编辑中"
        with page.expect_navigation():
            page.locator("#draft").evaluate("el => el.remove()")
        assert "builds" not in page.locator('meta[name="marglot-plugins"]').get_attribute("content")
        assert not errors
        assert not dialogs
    finally:
        page.close()
        server.should_exit = True
        thread.join(5)


def test_settings_browser_third_party_consolidated_confirm(browser, demo_cfg, tmp_path, monkeypatch):
    """多个带写入/执行权限的第三方插件一起开启，在离开设置应用前只弹一次汇总确认。"""
    import importlib.metadata

    alpha = Plugin(
        name="tp-alpha", display_name="第三方甲", version="1", default=False,
        summary="带写目录权限的第三方插件", setup=lambda ctx: None,
        capabilities=("write:/tmp/tp-alpha-out",),
    )
    beta = Plugin(
        name="tp-beta", display_name="第三方乙", version="1", default=False,
        summary="带执行命令权限的第三方插件", setup=lambda ctx: None,
        capabilities=("exec:echo（打印示例）",),
    )
    loaded = {"tp-alpha": alpha, "tp-beta": beta}

    def fake_eps(group=None):
        assert group == ENTRY_GROUP
        return [EntryPoint(k, f"fake:{k}", ENTRY_GROUP) for k in loaded]

    monkeypatch.setattr(importlib.metadata, "entry_points", fake_eps)
    monkeypatch.setattr(EntryPoint, "load", lambda self: loaded[self.name])

    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state"))
    page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page.set_default_timeout(8000)
    errors = []
    seen_dialogs = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url)
        page.click("#settings-btn")
        page.click("[data-section=plugins]")
        third_sec = page.locator('.plugin-tier.is-third-party[data-source="third-party"]')
        third_sec.wait_for()
        assert third_sec.locator('.plugin-row[data-row-id="tp-alpha"]').is_visible()
        assert third_sec.locator('.plugin-row[data-row-id="tp-beta"]').is_visible()

        # 依次开启两个带权限的第三方插件：勾选期间不弹确认框。
        page.locator("input[data-plugin-id=tp-alpha]").click()
        page.locator(".plugin-bar.has-pending", has_text="1 项改动").wait_for()
        page.locator("input[data-plugin-id=tp-beta]").click()
        page.locator(".plugin-bar.has-pending", has_text="2 项改动").wait_for()
        assert not seen_dialogs

        # 切出插件标签触发自动应用：只弹一次汇总确认，同时列出两个插件及权限；点取消保留草稿。
        def on_dismiss(dialog):
            seen_dialogs.append(dialog.message)
            dialog.dismiss()

        page.once("dialog", on_dismiss)
        page.click("[data-section=general]")
        page.locator("#toast", has_text="已取消应用").wait_for()
        assert len(seen_dialogs) == 1
        assert "tp-alpha" in seen_dialogs[0] and "tp-beta" in seen_dialogs[0]
        assert "写入 /tmp/tp-alpha-out" in seen_dialogs[0] and "执行命令 echo" in seen_dialogs[0]

        # 回到插件标签点“立即应用”并确认：同样只弹一次并刷新生效。
        page.click("[data-section=plugins]")
        page.locator(".plugin-bar.has-pending", has_text="2 项改动").wait_for()
        page.once("dialog", lambda d: (seen_dialogs.append(d.message), d.accept()))
        with page.expect_navigation():
            page.click(".plugin-apply")
        assert len(seen_dialogs) == 2
        enabled = page.locator('meta[name="marglot-plugins"]').get_attribute("content").split()
        assert "tp-alpha" in enabled and "tp-beta" in enabled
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
