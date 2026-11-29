"""浏览器端（手机）：底部工具栏、轻点段落出现的操作条、批注底部抽屉、目录底部抽屉、左右滑切换语言、
滚动时工具栏收起、点击目标尺寸与无横向滚动（需要 playwright 与 chromium）。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from test_ui import browser, live_url, open_page  # noqa: E402,F401

PHONE = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}

SWIPE = """([x0, y0, x1, y1]) => {
  // 在一段纯文字上起手（避开横向可滚动的公式和表格）。
  const target = [...document.querySelectorAll('#doc > .row.block:not([hidden]) .cell.zh .content p')]
    .find((p) => { const r = p.getBoundingClientRect(); return r.top > 120 && r.bottom < innerHeight - 120; })
    || document.querySelector('#doc');
  const touch = (x, y) => new Touch({identifier: 1, target, clientX: x, clientY: y});
  target.dispatchEvent(new TouchEvent('touchstart', {bubbles: true, touches: [touch(x0, y0)], changedTouches: [touch(x0, y0)]}));
  target.dispatchEvent(new TouchEvent('touchend', {bubbles: true, touches: [], changedTouches: [touch(x1, y1)]}));
}"""


def box(page, selector):
    return page.locator(selector).first.bounding_box()


def first_readable(page) -> str:
    """当前视图下第一个未读、没有批注引文高亮的正文段（点引文高亮会打开批注，不是选中段落）。"""
    return page.evaluate("""() => { const r = [...document.querySelectorAll('#doc > .row.block.kind-para.is-unread')]
        .find((el) => el.querySelector('.cell.zh .content p') && !el.querySelector('mark, .math')); r.scrollIntoView({block: 'center'}); return r.dataset.pid; }""")


def tap_text(page, pid):
    b = page.locator(f'#doc > .row[data-pid="{pid}"] .cell.zh .content').first.bounding_box()
    page.touchscreen.tap(b["x"] + 30, b["y"] + 12)
    page.wait_for_timeout(250)


def test_dock_pbar_and_editor_sheet(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, **PHONE)
    assert "view-zh" in page.evaluate("document.body.className"), "手机首次打开默认中文单语"
    # 工具栏：目录、中/双/英、未读上下、设置都在底部，点击目标不小于 44 px。
    dock = page.eval_on_selector_all("#dock > *", "els => els.map((e) => e.id)")
    assert dock == ["toc-handle", "view-toggle", "unread-group", "settings-btn"], dock
    for sel in ("#toc-handle", "#settings-btn", "#unread-next", "#unread-prev", "#view-toggle"):
        b = box(page, sel)
        assert b["height"] >= 44 and b["y"] + b["height"] <= 844, (sel, b)
    assert box(page, "#dock")["y"] + box(page, "#dock")["height"] == pytest.approx(844, abs=1)
    for sel in ("#rail-toggle", "#pages-chip", "#pending-group"):
        assert not page.is_visible(sel), sel

    # 轻点段落：选中并浮出操作条；“已读”作用于这一段，再点一次段落取消选中。
    pid = first_readable(page)
    read0 = int(page.inner_text("#progress-text").split("/")[0])
    tap_text(page, pid)
    assert "p-selected" in page.get_attribute(f'#doc > .row[data-pid="{pid}"]', "class")
    assert page.is_visible("#pbar")
    for sel in ("#pbar-note", "#pbar-read"):
        assert box(page, sel)["height"] >= 44, sel
    page.click("#pbar-read")
    page.wait_for_function(f"() => +document.querySelector('#progress-text').textContent.split('/')[0] === {read0 + 1}")
    assert page.inner_text("#pbar-read .pbar-label") == "取消已读"
    page.click("#pbar-read")
    page.wait_for_function(f"() => +document.querySelector('#progress-text').textContent.split('/')[0] === {read0}")
    tap_text(page, pid)
    assert not page.is_visible("#pbar")

    # 批注：底部抽屉贴底、占满宽度，输入框字号 ≥ 16 px（iOS 不放大页面）；键盘高度（--kb）把抽屉顶上去。
    tap_text(page, pid)
    page.click("#pbar-note")
    form = f'#doc > .row[data-pid="{pid}"] .note-editor'
    page.wait_for_selector(form)
    page.wait_for_timeout(300)
    b = box(page, form)
    assert b["x"] <= 1 and b["width"] >= 389 and b["y"] + b["height"] == pytest.approx(844, abs=1), b
    assert page.evaluate(f"parseFloat(getComputedStyle(document.querySelector('{form} textarea')).fontSize)") >= 16
    assert not page.is_visible("#dock") or box(page, "#dock")["y"] >= 843, "写批注时工具栏让位"
    page.evaluate("document.documentElement.style.setProperty('--kb', '300px')")
    assert box(page, form)["y"] + box(page, form)["height"] == pytest.approx(544, abs=1)
    page.evaluate("document.documentElement.style.setProperty('--kb', '0px')")
    page.fill(f"{form} textarea", "手机上写的批注")
    page.click(f"{form} .ed-save")
    page.wait_for_selector(f'#doc > .row[data-pid="{pid}"] .note .note-text >> text=手机上写的批注')
    assert "editor-open" not in page.evaluate("document.body.className")
    widths = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert widths[0] <= widths[1], widths
    assert errors == []
    ctx.close()


def test_toc_sheet_swipe_and_autohide(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 430, "height": 932}, is_mobile=True, has_touch=True)
    # 目录：底部抽屉，点条目后收起并跳转。
    page.click("#toc-handle")
    page.wait_for_timeout(350)
    assert "toc-open" in page.evaluate("document.body.className")
    b = box(page, "#toc")
    assert b["width"] >= 429 and b["y"] + b["height"] == pytest.approx(932, abs=1), b
    titles = page.eval_on_selector_all("#toc a .ttl", "els => els.map((e) => e.textContent)")
    assert "Introduction" not in titles and "引言" in titles, "中文视图的目录只用中文标题"
    page.locator("#toc a.lvl-section").nth(2).click()
    page.wait_for_timeout(350)
    assert "toc-open" not in page.evaluate("document.body.className")

    # 左右滑：中 → 双 → 英；边缘起手的滑动留给系统返回手势；设置里可关。
    page.evaluate("window.scrollTo(0, 600)")
    page.evaluate(SWIPE, [330, 500, 120, 510])
    assert "view-dual" in page.evaluate("document.body.className")
    page.evaluate(SWIPE, [10, 500, 300, 505])
    assert "view-dual" in page.evaluate("document.body.className"), "屏幕边缘起手不切换"
    page.evaluate(SWIPE, [120, 500, 330, 505])
    assert "view-zh" in page.evaluate("document.body.className")
    page.evaluate("document.querySelector('#s-swipe').click()")
    page.evaluate(SWIPE, [330, 500, 120, 510])
    assert "view-zh" in page.evaluate("document.body.className")

    # 向下读时顶栏与底栏都收起，向上滚回来（切换视图后的短暂静默期过后）。
    page.wait_for_timeout(800)
    page.evaluate("window.scrollTo(0, 2000)")
    page.wait_for_timeout(100)
    page.evaluate("window.scrollTo(0, 2600)")
    page.wait_for_timeout(350)
    assert "header-away" in page.evaluate("document.body.className")
    assert box(page, "#dock")["y"] >= 931
    page.evaluate("window.scrollTo(0, 2300)")
    page.wait_for_timeout(350)
    assert "header-away" not in page.evaluate("document.body.className")
    widths = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert widths[0] <= widths[1], widths
    assert errors == []
    ctx.close()
