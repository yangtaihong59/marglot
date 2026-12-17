"""使用合成论文与本地插件核查加号菜单。"""
from __future__ import annotations

import os
from pathlib import Path

import test_platform_ui

ui_page = test_platform_ui.ui_page


def test_launcher_icons(ui_page):
    page = ui_page
    menu = page.locator("#launcher-list")
    options = menu.locator("li")
    for width, height, theme, suffix in ((1400, 1240, "light", ""), (1400, 1240, "dark", "-dark"),
                                          (390, 824, "light", "-mobile")):
        page.emulate_media(color_scheme=theme)
        page.set_viewport_size({"width": width, "height": height})
        page.click("#launch-btn" if width > 600 else "#m-launch")
        options.first.wait_for()
        icons = menu.locator("li > svg.li-icon[aria-hidden=true]")
        names = icons.evaluate_all("els => els.map(e => e.dataset.icon)")
        assert len(names) == options.count() and "plugin" not in names
        assert {"doc", "history", "notes", "help", "settings", "pdf", "toc", "docs",
                "briefs", "evidence", "image", "video", "search", "skeleton", "style"} <= set(names)
        assert icons.evaluate_all("""els => els.every(e => e.clientWidth === 18 && e.clientHeight === 18
            && e.firstElementChild.getTotalLength() > 5)""")
        assert menu.evaluate("el => el.scrollWidth === el.clientWidth")
        if output := os.environ.get("MARGLOT_ICON_SHOTS"):
            page.wait_for_timeout(300)
            page.screenshot(path=Path(output) / f"marglot-plus-icons{suffix}.png")
        page.keyboard.press("Escape")


def test_plugin_icon_names(ui_page):
    page = ui_page
    page.evaluate("""Tiling.app('custom-test', {label:'扩展',icon:'notes',launchItems:()=>[
      {label:'扩展一'}, {label:'扩展二',icon:'video'}, {label:'扩展三',icon:'__proto__'},
      {label:'扩展四',icon:'"><img src=oops>'}
    ]})""")
    page.click("#launch-btn")
    page.fill("#launcher-input", "扩展")
    menu = page.locator("#launcher-list")
    assert not menu.locator("img").count()
    assert menu.locator("li").filter(has_text="扩展").evaluate_all(
        "els=>els.map(e=>e.querySelector('svg').dataset.icon)") == ["notes", "video", "plugin", "plugin"]
    page.keyboard.press("ArrowDown")
    assert menu.locator("[aria-selected=true] .li-label").inner_text() == "扩展二"
