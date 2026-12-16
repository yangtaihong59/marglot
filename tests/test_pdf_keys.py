"""临时稿件与文献窗口复用同一组可改键批注命令。"""
from conftest import single_doc_layout, wait_until
from test_pdf_reader_ui import site, start, stub  # noqa: F401
from test_shared_pdf_ui import drag, manuscript  # noqa: F401
from test_ui_pdf import open_demo, open_reader


def test_manuscript_keys(manuscript, browser):
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        page.set_default_timeout(6000)
        open_reader(page)
        page.wait_for_selector(".pe-toggle")
        drag(page)
        page.keyboard.press("c")
        editor = page.locator(".pe-compose textarea")
        editor.wait_for()
        assert page.locator(".pdf-app .note-editor").count() == 1
        assert not page.locator(".doc-root .note-editor").count()
        assert "study errors" in page.inner_text(".pe-compose")
        editor.press_sequentially("cjnk")
        editor.press("Shift+Enter")
        page.keyboard.insert_text("核查数据")
        editor.dispatch_event("keydown", {"key": "Enter", "code": "Enter", "isComposing": True})
        editor.dispatch_event("keydown", {"key": "Escape", "code": "Escape", "isComposing": True})
        assert editor.input_value() == "cjnk\n核查数据"
        editor.press("Enter")
        page.wait_for_selector(".pe-card")
        page.keyboard.press("n")
        page.wait_for_selector(".pe-rail", state="hidden")
        page.keyboard.press("n")
        page.wait_for_selector(".pe-rail")
        page.keyboard.press("j")
        page.wait_for_selector(".pe-card.active")
        page.wait_for_selector(".pe-mark.active")
        assert not page.locator(".pe-card .pe-card-more").count()
        page.click(".pe-card .act-edit")
        assert editor.input_value() == "cjnk\n核查数据"
        editor.fill("问一下")
        editor.press("Escape")
        assert not editor.is_visible()
        page.keyboard.press("Control+f")
        query = page.locator(".pdf-find-q")
        query.press_sequentially("cnjk")
        assert query.input_value() == "cnjk" and not editor.is_visible()
        assert page.is_visible(".pe-rail")
        query.press("Escape")
        page.keyboard.press("c")
        assert not editor.is_visible()
        assert not errors, errors
    finally:
        ctx.close()


def test_reference_keys_and_remap(site, browser):
    with browser.new_context(viewport={"width": 1900, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        posts = stub(page, site)
        start(page, site)
        page.locator(".pe-card[data-id=x0] .pe-origin").click()
        page.wait_for_selector(".pe-mark.active[data-id=x0]")
        page.evaluate("Tiling.env.keymap.set('app:KeyJ',['KeyM'])")
        page.keyboard.press("j")
        assert page.locator(".pe-card[data-id=x0].active").count() == 1
        page.keyboard.press("m")
        page.wait_for_selector(".pe-card[data-id=x1].active")
        page.wait_for_selector(".pe-mark[data-id=x1].active")
        page.keyboard.press("k")
        page.wait_for_selector(".pe-card[data-id=x0].active")
        page.keyboard.press("n")
        page.wait_for_selector(".pe-rail", state="hidden")
        page.evaluate("Tiling.env.keymap.set('app:KeyC',['KeyY'])")
        drag(page)
        page.keyboard.press("c")
        assert not page.locator(".pe-compose textarea").is_visible()
        page.keyboard.press("y")
        editor = page.locator(".pe-compose textarea")
        editor.fill("不提交")
        editor.press("Escape")
        assert not posts
        page.keyboard.press("n")
        page.wait_for_selector(".pe-card[data-id=x0]")
        page.click(".pe-card[data-id=x0] .pe-card-more")
        page.click(".ui-popover [data-act=request]")
        editor.fill("确认适用条件")
        editor.press("Control+Enter")
        wait_until(page, "document.querySelector('.pe-compose').hidden")
        assert posts[-1]["action"] == "request" and posts[-1]["id"] == "x0"


def test_shared_binding_follows_focused_reader(manuscript, browser):
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        page.set_default_timeout(6000)
        page.evaluate("Tiling.env.keymap.set('app:KeyC',['KeyY'])")
        page.locator(".doc-root > .row .row-head").first.hover()
        page.keyboard.press("y")
        page.wait_for_selector(".note-editor textarea")
        page.keyboard.press("Escape")
        open_reader(page)
        drag(page)
        first = page.locator(".win:has(.pdf-app)").first
        page.keyboard.press("y")
        first.locator(".pe-compose textarea").fill("第一窗草稿")
        wid = page.evaluate("Tiling.open({app:'pdf',state:{pid:'demo'}})")
        second = page.locator(f'.win[data-id="{wid}"]')
        second.locator(".pdf-file select").select_option("en|main")
        second.locator(".textLayer span").first.wait_for()
        second.locator(".pdf-scroll").click(position={"x": 2, "y": 20})
        page.keyboard.press("y")
        assert not second.locator(".pe-compose textarea").is_visible()
        assert first.locator(".pe-compose textarea").input_value() == "第一窗草稿"
        page.keyboard.press("Control+f")
        second.locator(".pdf-find-q").wait_for()
        assert page.locator(".pdf-find-q:visible").count() == 1
        assert not errors, errors
    finally:
        ctx.close()
