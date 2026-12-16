"""通知只读开箱与工作区标志。"""
from __future__ import annotations

from test_platform_ui import ui_page  # noqa: F401
from marglot.store import Store


def test_inbox_ui(ui_page, demo_cfg, tmp_path):
    p = ui_page
    paper = demo_cfg.paper("demo")
    store = Store(paper.state_dir(tmp_path / "state") / "annotations.sqlite", paper.name)
    note = store.create(para_id="intro-01", text="请核实")
    store.submit_round()
    store.reply(note["id"], "replied", "旧回复")
    p.reload(wait_until="networkidle")
    p.locator("#inbox-btn").click()
    box = p.locator(".inbox-panel")
    box.get_by_text("暂无匹配的通知").wait_for()
    assert not p.locator("#inbox-btn span").is_visible()
    box.locator("summary").click()
    subscribe = box.get_by_role("button", name="批注回复")
    assert subscribe.get_attribute("aria-pressed") == "false"
    assert box.get_by_role("button", name="任务变更").get_attribute("aria-pressed") == "false"
    subscribe.click()
    box.locator("button[aria-pressed=true]").filter(has_text="批注回复").wait_for()
    assert not box.get_by_text("旧回复").count()
    next_note = store.create(para_id="intro-02", text="请再次核实")
    store.submit_round()
    store.reply(next_note["id"], "replied", "这是新回复")
    p.reload(wait_until="networkidle")
    p.locator("#inbox-btn").click()
    box = p.locator(".inbox-panel")
    box.get_by_text("这是新回复").first.wait_for()
    assert p.locator("#inbox-btn span").inner_text() == "1"
    box.get_by_text("一小时后提醒").click()
    box.get_by_text("取消提醒").click()
    box.get_by_text("一小时后提醒").wait_for()
    box.get_by_text("标为已读").click()
    box.get_by_text("标为未读").wait_for()
    p.locator("#inbox-btn span").wait_for(state="hidden")
    box.locator("summary").click()
    box.get_by_role("button", name="批注回复").click()
    box.get_by_text("暂无匹配的通知").wait_for()
    box.get_by_role("button", name="批注回复").click()
    box.get_by_text("标为未读").click()
    box.get_by_text("全部已读").click()
    box.get_by_text("标为未读").wait_for()
    p.reload(wait_until="networkidle")
    p.locator("#inbox-btn").click()
    box.get_by_text("标为未读").wait_for()
    p.set_viewport_size({"width": 390, "height": 844})
    p.locator("body.wm-phone").wait_for()
    assert box.evaluate("""el => {
        const bottom = el.querySelector('.ui-dismiss').getBoundingClientRect().bottom;
        return el.querySelector('.ui-filterBar').getBoundingClientRect().top - bottom >= 8 &&
          el.scrollWidth <= el.clientWidth && document.querySelector('#wbar').scrollWidth <= 390;
    }""")
    assert "正文" in box.locator(".ui-tag").first.inner_text()


def test_mobile_bell(browser, demo_cfg, tmp_path):
    from conftest import serve, single_doc_layout, tbl
    from marglot.server import create_app

    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    try:
        with browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True) as ctx:
            single_doc_layout(ctx, "demo")
            page = ctx.new_page()
            page.set_default_timeout(5000)
            page.goto(url + "?paper=demo", wait_until="networkidle")
            page.locator("#wbar #inbox-btn").tap()
            page.locator(".inbox-panel summary").tap()
            page.locator(".inbox-panel").get_by_role("button", name="批注回复").wait_for()
            page.locator(".inbox-panel .ui-dismiss").tap()
            page.locator("#m-launch").tap()
            page.locator("#launcher-list li").first.wait_for()
            assert "通知中心" not in page.locator("#launcher-list .li-label").all_text_contents()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
