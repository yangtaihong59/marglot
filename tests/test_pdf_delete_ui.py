"""删除动作与撤销只作用于当前版本的 PDF 个人标注。"""
import json
import os
from pathlib import Path

from playwright.sync_api import expect

from conftest import single_doc_layout
from marglot import cli
from test_pdf_reader_ui import site  # noqa: F401
from test_shared_pdf_ui import drag, manuscript  # noqa: F401
from test_ui_pdf import open_demo, open_reader


def capture(page, label):
    if dest := os.environ.get("PDF_DELETE_SHOTS"):
        page.screenshot(path=Path(dest) / (label + ".png"))


def test_personal_delete(manuscript, browser, demo_cfg, tmp_path):
    ctx, page, errors = open_demo(browser, manuscript)
    try:
        page.set_default_timeout(5500)
        open_reader(page)
        page.wait_for_selector(".pe-toggle")
        drag(page)
        page.keyboard.press("c")
        text = page.locator(".pe-compose textarea")
        text.fill("请说明近岸航行的误差如何计算。")
        text.press("Enter")
        card = page.locator(".pe-card")
        card.locator(".note-text").click()
        delete = card.locator("[data-note-action=delete]")
        expect(delete).to_be_visible()
        assert not card.locator("[data-act=jump],.pe-verdict").count()
        capture(page, "card")
        assert not card.locator(".pe-card-more,[data-act=agree],[data-act=question]").count()
        drag(page)
        page.click(".pe-quick")
        text.fill("追问草稿")
        delete.click()
        assert text.input_value() == "追问草稿"
        text.press("Escape")
        with page.expect_response("**/papers/demo/notes") as response:
            delete.click()
        assert response.value.ok
        body = response.value.request.post_data_json
        assert body["revision"] and body["action"] == "delete" and body["target"]["lang"] == "en"
        expect(card).to_have_count(0)
        expect(page.locator(".pe-mark")).to_have_count(0)
        page.click("#toast button")
        expect(card).to_have_count(1)
        expect(page.locator(".pe-mark").first).to_be_visible()
        assert cli.main(["pdf-evidence", "reply", "--config", str(demo_cfg.path), "--paper", "demo",
                         "--state-dir", str(tmp_path / "state"), "--lang", "en", "--doc", "main",
                         "--fingerprint", body["target"]["fingerprint"], "--data",
                         json.dumps({"id": body["id"], "text": "使用同一时刻的参考位置。"})]) == 0
        with page.expect_response("**/papers/demo/notes") as stale:
            delete.click()
        assert stale.value.status == 409
        expect(card).to_have_count(1)
        expect(card).to_contain_text("使用同一时刻")
        card.locator(".act-redo").click()
        text.fill("有回复时再改")
        delete.click()
        assert text.input_value() == "有回复时再改"
        text.press("Escape")
        delete.click()
        capture(page, "confirm")
        page.click(".ui-dialog .ghost")
        expect(card).to_have_count(1)
        delete.click()
        page.click(".ui-dialog .danger")
        expect(card).to_have_count(0)
        page.click("#toast button")
        expect(card).to_contain_text("使用同一时刻")
        assert not [error for error in errors if "409" not in error], errors
    finally:
        ctx.close()


def test_reference_delete_touch(site, browser):
    with browser.new_context(viewport={"width": 1800, "height": 970}, has_touch=True) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(6000)
        page.goto(site[0], wait_until="networkidle")
        page.locator("[data-pid=field-01] .ev-badge").first.tap()
        page.wait_for_selector(".pdf-reference .pe-card")
        assert not page.locator(".pe-card [data-note-action=delete]").count()
        drag(page)
        page.tap(".pe-quick")
        page.fill(".pe-compose textarea", "文献中记录的测量环境")
        page.tap(".pe-compose [type=submit]")
        card = page.locator(".pe-card").filter(has_text="文献中记录")
        card.wait_for()
        page.set_viewport_size({"width": 560, "height": 840})
        page.wait_for_selector(".pe-narrow")
        if not card.is_visible():
            page.tap(".pe-toggle")
        assert not card.locator(".pe-card-more").count()
        card.locator(".act-edit").tap()
        page.fill(".pe-compose textarea", "文献中记录的海域")
        page.tap(".pe-compose [type=submit]")
        expect(card).to_contain_text("海域")
        box = card.locator(".note-tools").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 560 and box["y"] + box["height"] <= 840
        page.wait_for_timeout(350)
        capture(page, "touch")
        page.keyboard.press("Escape")
        with page.expect_response("**/papers/demo/notes") as response:
            card.locator("[data-note-action=delete]").tap()
        assert response.value.ok and response.value.request.post_data_json["target"]["bib"] == "Field"
        expect(card).to_have_count(0)
        page.tap("#toast button")
        expect(card).to_have_count(1)
