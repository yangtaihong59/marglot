"""浏览器端：每个内置插件单独关闭（连同依赖它的插件）时，页面无报错、正文与核心操作照常、该插件的界面整体消失。"""

from __future__ import annotations

import pytest

from marglot.builtin import BUILTIN
from marglot.server import create_app

sync_api = pytest.importorskip("playwright.sync_api")
from conftest import tbl  # noqa: E402
from test_plugins_each import closure  # noqa: E402
from test_ui import open_page  # noqa: E402
from test_ui_plugins import serve  # noqa: E402

# 插件关闭后页面上必须消失的元素（打开时必须存在）
GONE = {
    "builds": ["#docs-panel .bstate"],
    "pages": ["#pages-chip"],
    "pdf-view": ["#pdf-chip", "#settings-panel [data-section=pdf]"],
    "init-docs": ["#docs-panel [data-act=declaration]", "#toml-dialog"],
    "evidence-ui": ["#f-evidence", "#ev-overview-btn"],
    "katex": ["script[src*='katex.min.js']", "#doc .katex"],
    "figures": ["#doc .fig-img"],
    "floats": ["#settings-panel [data-plugin=floats]:not([hidden])"],
    "sync-badges": ["#settings-panel [data-plugin=sync-badges]:not([hidden])", "#doc .badge.sync"],
    "diff-view": ["#settings-panel [data-plugin=diff-view]:not([hidden])", "#pbar-diff"],
    "shortcuts-help": ["#settings-panel [data-section=keys]", "#open-keys"],
    "toc": ["#toc:not([hidden]) a[data-k]", "#toc-handle:not([hidden])", "#settings-panel [data-plugin=toc]:not([hidden])"],
    "drafts": ["#draft-chip"],
    "reading-progress": ["#unread-group:not([hidden])", "#doc .act-read", "#pbar-read",
                         "#settings-panel [data-plugin=reading-progress]:not([hidden])"],
    "mobile-dock": ["#dock:not([hidden])"],
    "rail": ["#rail-toggle:not([hidden])", "#settings-panel [data-plugin=rail]:not([hidden])", "#doc #connector"],
}
# 关掉文档源或渲染：正文无法解析，页面显示“载入失败”，其余界面照常、无脚本错误。
NO_DOC = {"source-latex", "render-latex"}


@pytest.mark.parametrize("name", [p.name for p in BUILTIN if p.name not in ("access-loopback", "store-sqlite")])
def test_ui_each_plugin_off(cfg, tmp_path, browser, name):  # noqa: F811
    disabled = closure(name)
    server, thread, url = serve(create_app(cfg, "example", tmp_path, plugin_table=tbl(disabled)))
    try:
        if name in NO_DOC:
            ctx = browser.new_context(viewport={"width": 1400, "height": 900})
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + "?paper=example")
            page.wait_for_selector("#doc .doc-error")
            assert "文档源与渲染插件" in page.inner_text("#doc .doc-error")
            page.click("#settings-btn")
            page.keyboard.press("Escape")
            assert not errors, errors
            ctx.close()
            return
        ctx, page, errors = open_page(browser, url, viewport={"width": 1400, "height": 900})
        assert page.evaluate("document.querySelectorAll('#doc .row').length") > 10
        if "katex" in disabled:
            assert page.query_selector("#doc .math-source") is not None
        page.click("#settings-btn")
        page.wait_for_selector("#docs-panel .doc-item")
        for off in disabled:
            for sel in GONE.get(off, []):
                assert page.query_selector(sel) is None, (off, sel)
        for other, sels in GONE.items():
            if other not in disabled:
                for sel in sels:
                    assert page.query_selector(sel) is not None, (other, sel)
        # 核心操作：重新解析当前文档、筛选、关闭设置
        page.click("#docs-panel .doc-item.current [data-act=rebuild]")
        page.wait_for_selector("#docs-panel [data-act=rebuild][disabled]", state="detached")
        page.check("#f-notes")
        page.click("#f-clear")
        page.keyboard.press("Escape")
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@pytest.mark.parametrize("rail_on", [True, False])
def test_notes_focus_and_pending_jump_with_and_without_rail(cfg, tmp_path, browser, rail_on):  # noqa: F811
    """批注焦点与 j/k 待处理跳转属于核心，与侧栏无关；关闭侧栏时批注一律在段下（单语视图默认本应在侧栏）。"""
    app = create_app(cfg, "example", tmp_path, plugin_table=tbl([] if rail_on else ["rail"]))
    store = app.state.registry.store("example")
    for para in ("intro-02", "intro-03"):
        store.create(para_id=para, text=f"待处理 {para}")
    store.submit_round()
    server, thread, url = serve(app)
    try:
        ctx, page, errors = open_page(browser, url, viewport={"width": 1400, "height": 900})
        page.click("#view-toggle button[data-view=zh]")
        page.wait_for_timeout(300)
        body = set(page.evaluate("document.body.className").split())
        assert ("notes-side" in body) == rail_on
        active = "[...document.querySelectorAll('.note.active')].map((n) => n.closest('.row').id)"
        seen = []
        for _ in range(3):  # j 依正文顺序走过两条待处理批注，到头循环
            page.keyboard.press("j")
            page.wait_for_timeout(400)
            seen.append(page.evaluate(active))
        assert sorted(x for [x] in seen[:2]) == ["p-intro-02", "p-intro-03"] and seen[2] == seen[0]
        page.keyboard.press("k")
        page.wait_for_timeout(400)
        assert page.evaluate(active) == seen[1]
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
