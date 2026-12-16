"""用同一份合成 PDF 验证稿件身份、真实拖选、缩放和刷新恢复。"""
from __future__ import annotations

import json

import pytest

from marglot import cli

from conftest import serve, single_doc_layout, tbl
from marglot.server import create_app
from test_pdf_reader_ui import sample_pdf
from test_ui_pdf import PICK, open_demo, open_reader


@pytest.fixture
def manuscript(demo_cfg, tmp_path):
    ms = demo_cfg.paper("demo").manuscript
    (ms / "supplementary.tex").write_text(r"\documentclass{article}\begin{document}S\end{document}")
    for name in ("build/main.pdf", "zh/build/main.pdf", "build/supplementary.pdf"):
        target = ms / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(sample_pdf())
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    try:
        yield url + "?paper=demo"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def drag(page):
    line = page.locator('.page[data-page-number="1"] .textLayer span').filter(has_text="study errors").first
    line.scroll_into_view_if_needed()
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    box = line.bounding_box()
    x, y = box["x"], box["y"] + box["height"] / 2
    page.mouse.move(x + 1, y)
    page.mouse.down()
    page.mouse.move(x + box["width"] - 1, y, steps=15)
    page.mouse.up()
    page.wait_for_selector(".pe-quick")
    assert page.evaluate("getSelection().toString().trim()") == "We study errors in coastal navigation."


def test_pdf_shared_annotations(manuscript, browser):
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        open_reader(page)
        page.wait_for_selector(".pe-toggle")
        assert not page.locator(".pe-summary, .pe-scope, .pe-card").count()
        assert not page.is_visible(".pe-rail")
        drag(page)
        assert page.locator(".pe-bar > .pe-selection").count() == 0
        page.click(".pe-quick")
        assert not page.locator(".pe-more-kinds,.pe-selection").count()
        assert page.locator(".note-editor .ed-title").inner_text().startswith("新批注")
        page.fill(".pe-compose textarea", "核对试验海域")
        page.select_option(PICK, "zh|main")
        assert page.input_value(PICK) == "en|main"
        assert page.input_value(".pe-compose textarea") == "核对试验海域"
        page.click(".pe-compose [type=submit]")
        page.wait_for_selector(".pe-card")
        assert "核对试验海域" in page.inner_text(".pe-card")
        page.wait_for_selector(".pe-lines path", state="attached")
        page.select_option(".pdf-zoom select", "1.25")
        page.wait_for_selector(".pe-mark")
        page.click(".pe-card .note-text")
        for key in ("zh|main", "en|supp", "en|main"):
            lang, doc = key.split("|")
            with page.expect_response(f"**/pdf/{lang}/annotations?doc={doc}"):
                page.select_option(PICK, key)
            if key != "en|main":
                assert not page.locator(".pe-card, .pe-mark").count()
        page.wait_for_selector(".pe-card")
        page.reload(wait_until="networkidle")
        page.wait_for_selector(".pe-mark")
        assert "核对试验海域" in page.inner_text(".pe-card")
        assert not [e for e in errors if "favicon" not in e], errors
    finally:
        ctx.close()


def test_touch_selection_is_opt_in(manuscript, browser):
    """真实触屏事件，滚动不误选，窄窗选字可提交并收起卡片。默认反查另由 test_ui_pdf 覆盖。"""
    size = {"width": 1180, "height": 820}
    with browser.new_context(viewport=size, screen=size, is_mobile=True, has_touch=True) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.goto(manuscript, wait_until="networkidle")
        page.tap("#m-launch")
        page.tap('#launcher-list li:has(.li-label:text-is("PDF"))')
        page.wait_for_selector(f"{PICK} option", state="attached")
        page.select_option(PICK, "en|main")
        page.wait_for_selector(".textLayer span")
        assert page.get_attribute(".pe-touch", "aria-pressed") == "false"
        page.tap(".pe-touch")
        line = page.locator(".textLayer span").filter(has_text="study errors").first
        cdp = ctx.new_cdp_session(page)

        def press(scroll):
            line.scroll_into_view_if_needed()
            page.wait_for_timeout(350)
            rect = line.bounding_box()
            pt = {"x": rect["x"] + rect["width"] / 3, "y": rect["y"] + rect["height"] / 2}
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [pt]})
            if scroll:
                pt["y"] -= 64
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [pt]})
            page.wait_for_timeout(700)
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

        press(True)
        assert page.is_hidden(".pe-quick")
        press(False)
        page.wait_for_selector(".pe-quick")
        assert "errors" in page.evaluate("getSelection().toString()")
        page.tap(".pe-quick")
        page.fill(".pe-compose textarea", "核实")
        page.tap(".pe-compose [type=submit]")
        page.wait_for_selector(".pe-card", state="attached")
        assert page.is_visible(".pdfViewer") and page.is_hidden(".pe-rail")
        assert page.get_attribute(".pe-touch", "aria-pressed") == "true"
        press(False)
        page.wait_for_selector(".pe-quick")
        page.tap(".pe-quick")
        page.fill(".note-editor textarea", "继续划选")
        page.tap(".note-editor .composer-cancel")
        page.tap(".pe-toggle")
        page.wait_for_selector(".pe-card")
        assert page.inner_text(".pe-card .note-text") == "核实"
        page.tap(".pe-toggle")
        assert page.is_hidden(".pe-rail")
        page.tap(".pe-touch")
        assert page.get_attribute(".pe-touch", "aria-pressed") == "false"


def test_shared_card_actions(manuscript, browser, demo_cfg, tmp_path):
    """认可保留可处理状态，完结独立可撤回，任务与历史保留。"""
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        page.set_default_timeout(6000)
        open_reader(page)
        page.wait_for_selector(".pe-toggle")
        # 兼容已有核查任务，普通选字入口只新建个人批注。
        api = manuscript.split("?")[0] + "api/papers/demo/pdf/en/annotations?doc=main"
        data = page.request.get(api).json()
        r = page.request.post(api, headers={"X-Paper-Review":"1","Origin":manuscript.split("?")[0].rstrip("/")},
                              data={"action":"create","kind":"judge","text":"核查数值来源","page":1,
                                    "fingerprint":data["fingerprint"],"original":"We study errors in coastal navigation.",
                                    "rects":[{"page":1,"x":0.1,"y":0.1,"w":0.2,"h":0.02}]})
        assert r.ok, r.text()
        page.reload(wait_until="networkidle")
        card = page.locator(".pe-card.review-card[data-source=pdf][data-mode=read]")
        card.wait_for()

        def menu(action):
            card.locator(".pe-card-more").click()
            return page.locator(f".ui-popover [data-note-action={action}]")

        assert not menu("agree").count()
        page.keyboard.press("Escape")
        # 给核查任务补充一条 Agent 回复，保留尚未作出的判定与待办。
        data = page.request.get(manuscript.split("?")[0] + "api/papers/demo/pdf/en/annotations?doc=main").json()
        assert cli.main(["pdf-evidence", "reply", "--config", str(demo_cfg.path), "--paper", "demo",
                         "--state-dir", str(tmp_path / "state"), "--lang", "en", "--doc", "main",
                         "--fingerprint", data["fingerprint"], "--data",
                         json.dumps({"id": card.get_attribute("data-id"), "text": "已找到数据来源，正在核查。"})]) == 0
        page.reload(wait_until="networkidle")
        menu("agree").click()
        card.locator(".review-entry").filter(has_text="已认可").wait_for()
        menu("followup").click()
        field = page.locator("form.review-card[data-mode=reply] textarea")
        field.fill("追问草稿")
        menu("close").click()
        assert field.input_value() == "追问草稿"
        field.press("Escape")
        with page.expect_response("**/papers/demo/notes") as response:
            menu("close").click()
        assert response.value.ok
        payload = response.value.request.post_data_json
        assert payload["target"]["doc"] == "main" and payload["target"]["lang"] == "en"
        assert payload["source"] == "pdf" and payload["action"] == "close" and payload["target"]["fingerprint"]
        card.locator(".review-closed").wait_for()
        assert "核查已暂停" in card.inner_text() and "等待核查" not in card.inner_text()
        assert not menu("agree").count()
        assert not page.locator(".ui-popover [data-note-action=followup]").count()
        page.reload(wait_until="networkidle")
        menu("reopen").click()
        card.locator(".review-closed").wait_for(state="detached")
        menu("close").wait_for()
        assert not card.locator(".review-closed").count()
        assert all(text in card.inner_text() for text in ("核查数值来源", "等待核查", "已认可", "撤回完结"))
        assert not errors, errors
    finally:
        ctx.close()


def test_quick_selection_geometry_and_draft(manuscript, browser, tmp_path):
    """真实PDF选字：轻按钮不占布局，缩放时保留草稿，滚动/取消不悬空。"""
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        open_reader(page)
        page.wait_for_selector('.pe-toggle')
        bar = page.locator('.pe-bar')
        height = bar.evaluate('el => el.getBoundingClientRect().height')
        assert height == 0
        drag(page)
        quick = page.locator('.pe-quick:visible')
        assert quick.inner_text() == '＋ 批注'
        assert bar.evaluate('el => el.getBoundingClientRect().height') == height
        selection = page.evaluate('getSelection().getRangeAt(0).getBoundingClientRect().toJSON()')
        box = quick.bounding_box()
        assert box['y'] >= selection['bottom'] or box['y'] + box['height'] <= selection['top']
        assert box['height'] == 28
        assert box['x'] >= selection['right'] + 7
        assert box['x'] >= 0 and box['x'] + box['width'] <= page.viewport_size['width']
        page.screenshot(path=str(tmp_path / 'marglot-pdf-quick-selection.png'))
        page.keyboard.press('Escape')
        assert quick.count() == 0
        page.locator('.textLayer span').filter(has_text='study errors').first.click()
        drag(page)
        page.click('.pe-quick')
        page.fill('.pe-compose textarea', '保留这段尚未提交的草稿')
        page.select_option(".pdf-zoom select", "1.25")
        assert page.input_value('.pe-compose textarea') == '保留这段尚未提交的草稿'
        assert not page.locator('.pe-compose .pe-more-kinds').count()
        page.screenshot(path=str(tmp_path / 'marglot-pdf-quick-compose.png'))
        assert not page.locator('.pe-quick').is_visible()
        page.locator('.pe-compose button').filter(has_text='取消').click()
        drag(page)
        page.locator('.pdf-scroll').evaluate('el => { el.scrollTop += 40; el.dispatchEvent(new Event("scroll")); }')
        assert not page.locator('.pe-quick').is_visible()
        assert not errors
    finally:
        ctx.close()


def test_quick_selection_windows(manuscript, browser):
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        open_reader(page)
        drag(page)
        wid = page.evaluate("Tiling.open({app:'pdf',state:{pid:'demo'}})")
        win = page.locator(f'.win[data-id="{wid}"]')
        win.locator('.pdf-file select').select_option('en|main')
        line = win.locator('.textLayer span').filter(has_text='study errors').first
        line.wait_for()
        line.scroll_into_view_if_needed()
        page.evaluate('() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))')
        line.evaluate('''el => { const range=document.createRange(); range.selectNodeContents(el);
                       getSelection().removeAllRanges(); getSelection().addRange(range); }''')
        win.locator('.pe-quick').wait_for(state='visible')
        assert page.locator('.pe-quick:visible').count() == 1
        win.locator('.pe-quick').click()
        win.locator('.pe-compose textarea').fill('第二窗口独立草稿')
        assert page.locator('.pe-compose:visible').count() == 1
        assert win.locator('.pe-compose textarea').input_value() == '第二窗口独立草稿'
        assert not errors
    finally:
        ctx.close()
