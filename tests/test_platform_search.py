"""实际浏览器、FTS 索引及短链接。"""
from __future__ import annotations

from conftest import wait_until
from test_platform_ui import ui_page  # noqa: F401


def test_search_ui(ui_page):
    p = ui_page
    p.context.grant_permissions(["clipboard-write", "clipboard-read"])
    p.keyboard.press("Control+k")
    area = p.locator(".search-dialog")
    area.get_by_role("button", name="建立本地索引").click()
    results = area.locator("#search-results [role=option]")
    results.nth(1).wait_for()
    p.keyboard.press("ArrowDown")
    assert results.nth(1).get_attribute("aria-selected") == "true"
    area.locator("[role=combobox]").fill("并排阅读")
    area.get_by_label("全部类型").select_option("manuscript")
    area.get_by_role("button", name="复制链接").click()
    area.get_by_role("menuitem", name="复制短链接").click()
    wait_until(p, "document.querySelector('#toast').textContent.includes('链接已复制')")
    assert p.evaluate("navigator.clipboard.readText()").startswith("marglot:paper/demo/")
    area.locator("[role=combobox]").focus()
    p.keyboard.press("Enter")
    area.wait_for(state="detached")
    wait_until(p, "location.search.includes('to=paper/')")
    p.keyboard.press("Meta+k")
    area.locator("[role=combobox]").fill("保留草稿")
    area.wait_for()
    p.keyboard.press("Escape")
    area.wait_for(state="detached")


def test_search_mouse_navigation(ui_page):
    p = ui_page
    p.keyboard.press("Control+k")
    area = p.locator(".search-dialog")
    area.get_by_role("button", name="建立本地索引").click()
    results = area.locator("#search-results [role=option]")
    results.nth(1).wait_for()
    area.get_by_label("全部类型").select_option("manuscript")
    results.nth(1).wait_for()
    before = p.evaluate("history.length")
    results.nth(1).click()
    assert results.nth(1).get_attribute("aria-selected") == "true"
    assert area.locator(".ui-card .ui-heading").inner_text() == results.nth(1).inner_text()
    assert p.evaluate("history.length") == before
    results.first.dblclick()
    area.wait_for(state="detached")
    wait_until(p, "location.search.includes('to=paper/')")
    assert p.evaluate("history.length") == before + 1
    p.keyboard.press("Control+k")
    area.get_by_label("全部类型").select_option("manuscript")
    results.nth(1).click()
    area.get_by_role("button", name="打开", exact=True).click()
    area.wait_for(state="detached")
    wait_until(p, f"history.length==={before + 2}")
