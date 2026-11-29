"""浏览器端：证据插件（evidence + evidence-ui）关闭时页面照常工作、证据界面整体消失；打开时插槽内容回到原位置。"""

from __future__ import annotations

import threading
import time

import pytest

from marglot.server import create_app

sync_api = pytest.importorskip("playwright.sync_api")
from conftest import tbl  # noqa: E402
from test_ui import open_page  # noqa: E402


def serve(app):
    import uvicorn

    from marglot.server import server_config

    server = uvicorn.Server(server_config(app, "127.0.0.1", 0))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    return server, thread, f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/"


@pytest.mark.parametrize("disabled", [[], ["evidence", "evidence-ui"]])
def test_ui_with_and_without_evidence(cfg, tmp_path, browser, disabled):  # noqa: F811
    server, thread, url = serve(create_app(cfg, "example", tmp_path, plugin_table=tbl(disabled)))
    try:
        ctx, page, errors = open_page(browser, url, viewport={"width": 1400, "height": 900})
        on = not disabled
        assert page.evaluate("!!window.Marglot")
        for sel in ("#f-evidence", "#ev-overview-btn", "#act-ev-prev", "#act-ev-next"):
            assert (page.query_selector(sel) is not None) == on, sel
        keys = page.inner_text("section[data-section=keys] dl")
        assert ("证据抽屉" in keys) == on
        # 插槽内容落在原来的位置：证据筛选在“未读”与“批注状态”之间，证据总览在“清除筛选”之前
        labels = page.eval_on_selector_all("section[data-section=filters] .set-row > span:first-child",
                                           "els => els.map(e => e.textContent)")
        if on:
            assert labels.index("未读") < labels.index("证据") < labels.index("批注状态")
            foot = page.eval_on_selector_all("section[data-section=filters] .set-foot > :not(template)", "els => els.map(e => e.id)")
            assert foot == ["filter-count", "ev-overview-btn", "f-clear"]
        page.keyboard.press("e")  # 打开时跳到下一条待确认证据并打开抽屉；关闭时是空操作，不报错
        assert page.is_visible("#ev-drawer") == (on and page.evaluate("!!document.querySelector('.ev-badge')"))
        page.keyboard.press("Escape")
        page.click("#settings-btn")
        page.check("#f-unread")
        page.click("#f-clear")
        assert not errors, errors
        assert page.evaluate("document.querySelectorAll('#doc .row').length") > 10
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


