"""个人 PDF 批注与阅读框共用编辑器，连续划选、修改和失败重试。"""
import io

from PIL import Image
from playwright.sync_api import expect

from test_pdf_delete_ui import capture
import test_shared_pdf_ui as shared
from test_ui_pdf import open_demo, open_reader


manuscript = shared.manuscript


def select_second_line(page):
    line = page.locator('.page[data-page-number="1"] .textLayer span').filter(has_text="robust estimator").first
    box = line.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 1, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 1, y, steps=12)
    page.mouse.up()


def test_continuous_personal_notes(manuscript, browser):
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        page.set_default_timeout(6000)
        open_reader(page)
        page.wait_for_selector(".pe-toggle")
        shared.drag(page)
        page.click(".pe-quick")
        form = page.locator(".pdf-app .note-editor.note-frame")
        editor = form.locator("textarea")
        expect(editor).to_be_focused()
        expect(editor).to_have_attribute("placeholder", "写批注…")
        assert not form.locator(".pe-selection, .pe-more-kinds").count()
        editor.fill("这里请说明误差的单位。")
        page.wait_for_selector(".pe-lines path", state="attached")
        capture(page, "write")
        editor.press("Enter")
        cards = page.locator(".pe-card.note.note-frame")
        expect(cards).to_have_count(1)
        expect(page.locator(".pdf-scroll")).to_be_focused()
        assert cards.locator("button").all_text_contents() == ["编辑", "删除"]
        select_second_line(page)
        page.wait_for_selector(".pe-quick")
        page.keyboard.press("c")
        expect(form.locator(".ed-quote")).to_contain_text("robust estimator")
        editor.fill("请补充引用。")
        editor.press("Control+Enter")
        expect(cards).to_have_count(2)
        expect(page.locator(".pdf-scroll")).to_be_focused()
        first = cards.filter(has_text="误差的单位")
        first.locator(".act-edit").click()
        expect(form).to_have_attribute("data-mode", "edit")
        expect(editor).to_have_value("这里请说明误差的单位。")
        editor.fill("请说明误差的单位和计算方式。")
        capture(page, "edit")
        page.route("**/papers/demo/notes", lambda r: r.fulfill(status=409, json={"detail": "冲突"}), times=1)
        editor.press("Enter")
        expect(editor).to_be_enabled()
        expect(editor).to_have_value("请说明误差的单位和计算方式。")
        with page.expect_response("**/papers/demo/notes") as response:
            editor.press("Enter")
        body = response.value.request.post_data_json
        assert response.value.ok and body["action"] == "edit" and body["revision"]
        expect(first).to_contain_text("计算方式")
        expect(cards).to_have_count(2)
        expect(page.locator(".pdf-scroll")).to_be_focused()
        capture(page, "saved")
        page.reload(wait_until="networkidle")
        expect(first).to_contain_text("计算方式")
        expect(cards.filter(has_text="请补充引用")).to_have_count(1)
        assert not [error for error in errors if "409" not in error], errors
    finally:
        ctx.close()


def test_new_selection_during_save(manuscript, browser):
    """上一条批注仍在提交时开始下一次划选，响应返回后保留新选区。"""
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        page.set_default_timeout(4200)
        open_reader(page)
        page.wait_for_selector(".pe-toggle")
        shared.drag(page)
        page.click(".pe-quick")
        editor = page.locator(".note-editor textarea")
        editor.fill("第一条")
        held = []
        page.route("**/pdf/en/annotations?*", lambda r: held.append(r), times=1)
        with page.expect_request("**/pdf/en/annotations?*"):
            editor.press("Enter")
        select_second_line(page)
        assert 'estimator' in page.evaluate('getSelection().toString()')
        held[0].continue_()
        page.wait_for_selector(".pe-card.note")
        assert 'estimator' in page.evaluate('getSelection().toString()')
        page.click(".pe-quick")
        expect(page.locator(".note-editor .ed-quote")).to_contain_text("robust estimator")
        editor.fill("第二条")
        editor.press("Enter")
        expect(page.locator(".pe-card.note")).to_have_count(2)
        assert not errors, errors
    finally:
        ctx.close()


def _assert_visible_pdf_caret(page, editor, typed: str, *, expected_value: str | None = None) -> int:
    expect(editor).to_be_focused()
    assert editor.evaluate("el => document.activeElement === el")
    sel_type = page.evaluate("() => window.getSelection()?.type || ''")
    assert sel_type != "None", f"Expected active FrameSelection, got {sel_type!r}"
    img = Image.open(io.BytesIO(editor.screenshot(caret="initial"))).convert("RGB")
    pixels = img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata()
    red_pixels = sum(1 for r, g, b in pixels if r >= 200 and g <= 60 and b <= 60)
    assert red_pixels > 0, f"Expected visible red caret pixels > 0, got {red_pixels}"
    page.keyboard.type(typed)
    expect(editor).to_have_value(typed if expected_value is None else expected_value)
    return red_pixels


def test_pdf_note_entrypoints_keep_visible_caret(manuscript, browser):
    """PDF 划词点 .pe-quick 与按 c 打开 .pe-compose textarea 均应保留可见光标并可直接录入。"""
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        page.set_default_timeout(6000)
        open_reader(page)
        page.wait_for_selector(".pe-toggle")
        page.add_style_tag(content="textarea { caret-color: #ff0000 !important; }")
        editor = page.locator(".pe-compose textarea")

        # 1. PDF 划词 → 点击 .pe-quick（＋ 批注）
        shared.drag(page)
        page.click(".pe-quick")
        _assert_visible_pdf_caret(page, editor, "点击批注输入")
        editor.press("Enter")
        expect(page.locator(".pe-card.note")).to_have_count(1)

        # 2. PDF 划词 → 按 c 快捷键
        select_second_line(page)
        page.wait_for_selector(".pe-quick")
        page.keyboard.press("c")
        _assert_visible_pdf_caret(page, editor, "快捷键批注输入")
        editor.press("Control+Enter")
        expect(page.locator(".pe-card.note")).to_have_count(2)

        assert not errors, errors
    finally:
        ctx.close()
