"""浏览器端：手机与平板（static/DESIGN.md 第 7 节）。
底部栏（拇指区、≥ 44 px）、轻点段落的操作条（已读 / 批注）、批注编辑框是贴底的面板并跟随键盘、目录从底部滑出且点条目后收起、
左右滑切换视图（边缘起手不算、设置里可关）、向下读时顶栏与底栏收起；引用从底部滑出与“在新窗口打开”、
窗口与工作区面板、启动器；平板最多两格（竖屏上下）；减少动态效果时没有动画。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from test_ui_shell import open_shell  # noqa: E402

PHONE = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}
TABLET = {"viewport": {"width": 820, "height": 1180}, "screen": {"width": 820, "height": 1180}, "is_mobile": True, "has_touch": True}
W1 = ".win[data-id=w1]"

SWIPE = """([x0, y0, x1, y1]) => {
  // 在主窗口的一段纯文字上起手（避开横向可滚动的公式和表格）。
  const target = [...document.querySelectorAll('.win:not(.behind):not(.sheet) .doc-root > .row.block:not([hidden]) .cell.zh .content p')]
    .find((p) => { const r = p.getBoundingClientRect(); return r.top > 140 && r.top < innerHeight - 240; })
    || document.querySelector('.win:not(.behind):not(.sheet) .doc-root');
  const touch = (x, y) => new Touch({identifier: 1, target, clientX: x, clientY: y});
  target.dispatchEvent(new TouchEvent('touchstart', {bubbles: true, touches: [touch(x0, y0)], changedTouches: [touch(x0, y0)]}));
  target.dispatchEvent(new TouchEvent('touchend', {bubbles: true, touches: [], changedTouches: [touch(x1, y1)]}));
}"""


def open_phone(browser, url, **extra):
    ctx, page, errors = open_shell(browser, url, **{**PHONE, **extra})
    page.wait_for_timeout(300)
    return ctx, page, errors


def box(page, selector):
    return page.locator(selector).first.bounding_box()


def body_class(page) -> str:
    return page.evaluate("document.body.className")


def view_of(page, win=W1) -> str:
    return page.evaluate(f"document.querySelector('{win} .doc-root').className")


def first_readable(page) -> str:
    """主窗口里第一个未读、没有引文高亮与公式的正文段，滚到窗口中间。"""
    return page.evaluate(f"""() => {{ const r = [...document.querySelectorAll('{W1} .doc-root > .row.block.kind-para.is-unread')]
        .find((el) => el.querySelector('.cell.zh .content p') && !el.querySelector('mark, .math'));
        r.scrollIntoView({{block: 'center'}}); return r.dataset.pid; }}""")


def tap_text(page, pid):
    b = page.locator(f'{W1} .doc-root > .row[data-pid="{pid}"] .cell.zh .content').first.bounding_box()
    page.touchscreen.tap(b["x"] + 30, b["y"] + 12)
    page.wait_for_timeout(250)


def no_hscroll(page):
    widths = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert widths[0] <= widths[1], widths


def test_phone_bar_pbar_and_editor_sheet(live_url, browser):
    """底部栏在拇指区、按钮 ≥ 44 px；轻点段落浮出操作条（已读 / 批注）；批注编辑框是贴底的面板，跟随键盘。"""
    ctx, page, errors = open_phone(browser, live_url)
    assert "wm-phone" in body_class(page)
    assert "view-zh" in view_of(page), "手机首次打开默认中文单语"
    # 底部栏：窗口与工作区、目录、阅读进度与未读上下、启动器；点击目标不小于 44 px，贴屏幕底。
    ids = page.eval_on_selector_all("#mbar > :not(.mb-slot)", "els => els.filter((e) => !e.hidden).map((e) => e.id)")
    assert ids == ["m-wins", "m-toc", "unread-group", "m-launch"], ids
    for sel in ("#m-wins", "#m-toc", "#m-launch", "#unread-next", "#unread-prev"):
        b = box(page, sel)
        assert b["height"] >= 44 and b["y"] + b["height"] <= 844, (sel, b)
    assert box(page, "#mbar")["y"] + box(page, "#mbar")["height"] == pytest.approx(844, abs=1)
    for sel in ("#ws-list", "#pending-group", "#pages-chip", "#ev-chip", f"{W1} .win-ctl"):
        assert not page.is_visible(sel), sel
    # 不平铺：窗口占满顶栏与底栏之间
    w = box(page, W1)
    assert w["x"] == 0 and w["width"] == 390 and w["y"] == pytest.approx(box(page, "#wbar")["height"], abs=1), w

    # 轻点段落：选中并浮出操作条；“已读”作用于这一段，再点一次段落取消选中。
    pid = first_readable(page)
    read0 = int(page.inner_text("#progress-text").split("/")[0])
    tap_text(page, pid)
    assert "p-selected" in page.get_attribute(f'{W1} .doc-root > .row[data-pid="{pid}"]', "class")
    assert page.is_visible("#pbar")
    labels = page.eval_on_selector_all("#pbar button .pbar-label", "els => els.map((e) => e.textContent)")
    assert labels[:2] == ["批注", "已读"] and "看英文" in labels, labels
    for sel in ('#pbar [data-act=".act-note"]', '#pbar [data-act=".act-read"]'):
        assert box(page, sel)["height"] >= 44, sel
    page.click('#pbar [data-act=".act-read"]')
    page.wait_for_function(f"() => +document.querySelector('#progress-text').textContent.split('/')[0] === {read0 + 1}")
    page.wait_for_function("() => document.querySelector('#pbar [data-act=\".act-read\"] .pbar-label').textContent === '取消已读'")
    page.click('#pbar [data-act=".act-read"]')
    page.wait_for_function(f"() => +document.querySelector('#progress-text').textContent.split('/')[0] === {read0}")
    # 看英文：这一段下面显示英文
    page.click("#pbar [data-act=peek]")
    assert page.is_visible(f'{W1} .doc-root > .row[data-pid="{pid}"] .cell.en')
    page.click("#pbar [data-act=peek]")
    tap_text(page, pid)
    assert not page.is_visible("#pbar")

    # 批注：底部面板贴底、占满宽度，输入框字号 ≥ 16 px（iOS 不放大页面）；键盘高度（--kb）把面板顶上去。
    tap_text(page, pid)
    page.click('#pbar [data-act=".act-note"]')
    form = f'{W1} .doc-root > .row[data-pid="{pid}"] .note-editor'
    page.wait_for_selector(form)
    page.wait_for_timeout(350)
    b = box(page, form)
    assert b["x"] <= 1 and b["width"] >= 389 and b["y"] + b["height"] == pytest.approx(844, abs=1), b
    assert page.evaluate(f"parseFloat(getComputedStyle(document.querySelector('{form} textarea')).fontSize)") >= 16
    assert box(page, "#mbar")["y"] >= 843, "写批注时底部栏让位"
    assert not page.is_visible("#pbar")
    page.evaluate("document.documentElement.style.setProperty('--kb', '300px')")
    assert box(page, form)["y"] + box(page, form)["height"] == pytest.approx(544, abs=1)
    page.evaluate("document.documentElement.style.setProperty('--kb', '0px')")
    page.fill(f"{form} textarea", "手机上写的批注")
    page.click(f"{form} .ed-save")
    page.wait_for_selector(f'{W1} .doc-root > .row[data-pid="{pid}"] .note .note-text >> text=手机上写的批注')
    assert page.locator(f"{W1} .note-editor").count() == 0
    no_hscroll(page)
    assert errors == []
    ctx.close()


def test_phone_toc_sheet_swipe_and_autohide(live_url, browser):
    """目录从底部滑出、点条目后收起；左右滑切换视图（边缘起手不算、设置里可关）；向下读时顶栏与底栏收起。"""
    ctx, page, errors = open_phone(browser, live_url, viewport={"width": 430, "height": 932})
    # 目录：从底部滑出（焦点留在文档窗口），点条目后收起并跳转。
    page.click("#m-toc")
    page.wait_for_selector(".win.sheet .toc-app a.lvl-section")
    page.wait_for_timeout(350)
    b = box(page, ".win.sheet")
    assert b["width"] >= 429 and b["y"] + b["height"] == pytest.approx(932, abs=1) and b["y"] > 150, b
    assert page.evaluate("Tiling.state.workspaces[1].focus") == "w1"
    titles = page.eval_on_selector_all(".win.sheet .toc-app a .ttl", "els => els.map((e) => e.textContent)")
    assert "Introduction" not in titles and "引言" in titles, "中文视图的目录只用中文标题"
    top0 = page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop")
    page.locator(".win.sheet .toc-app a.lvl-section").nth(2).click()
    page.wait_for_timeout(350)
    assert page.locator(".win.sheet").count() == 0
    assert page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop") > top0 + 200

    # 左右滑：中 → 双 → 英；边缘起手的滑动留给系统返回手势；设置里可关。
    page.evaluate(SWIPE, [330, 500, 120, 510])
    assert "view-dual" in view_of(page)
    page.evaluate(SWIPE, [10, 500, 300, 505])
    assert "view-dual" in view_of(page), "屏幕边缘起手不切换"
    page.evaluate(SWIPE, [120, 500, 330, 505])
    assert "view-zh" in view_of(page)
    page.click("#settings-btn")
    page.wait_for_selector('.win:not(.behind) input[data-pref="swipe"]')
    page.click('.win:not(.behind) input[data-pref="swipe"]')
    page.click("#m-wins")   # 窗口面板：切回文档窗口
    page.click('#m-sheet .m-win[data-id="w1"] .m-win-open')
    page.wait_for_timeout(300)
    page.evaluate(SWIPE, [330, 500, 120, 510])
    assert "view-zh" in view_of(page)

    # 向下读时顶栏与底栏都收起，向上滚回来（切换视图后的短暂静默期过后）。
    body = f"document.querySelector('{W1} .win-body')"
    page.wait_for_timeout(800)
    page.evaluate(f"{body}.scrollTop = 2000")
    page.wait_for_timeout(100)
    page.evaluate(f"{body}.scrollTop = 2600")
    page.wait_for_timeout(350)
    assert "header-away" in body_class(page)
    assert box(page, "#mbar")["y"] >= 931
    assert box(page, W1)["y"] <= 1, "收起后正文窗口占满到屏幕顶（安全区为 0）"
    page.evaluate(f"{body}.scrollTop = 2300")
    page.wait_for_timeout(350)
    assert "header-away" not in body_class(page)
    no_hscroll(page)
    assert errors == []
    ctx.close()


def test_phone_xref_sheet_window_list_and_launcher(rich_url, browser):
    """手机：点引用从底部滑出目标（焦点不动），“在新窗口打开”成为占满屏的窗口；窗口面板切换与关闭窗口、工作区；启动器。"""
    ctx, page, errors = open_phone(browser, rich_url, paper="demo")
    page.evaluate(f"document.querySelector('{W1} .doc-root a.xref[href^=\"#L-zh-fig:\"]').scrollIntoView({{block: 'center'}})")
    page.click(f'{W1} .doc-root a.xref[href^="#L-zh-fig:"] >> nth=0')
    page.wait_for_selector(".win.sheet .doc-root .row")
    page.wait_for_timeout(350)
    b = box(page, ".win.sheet")
    assert b["width"] == 390 and b["y"] + b["height"] == pytest.approx(844, abs=1) and b["y"] > 100, b
    assert page.evaluate("Tiling.state.workspaces[1].focus") == "w1" and page.evaluate("Tiling.sheet") == "w2"
    assert page.is_visible("#sheet-scrim") and box(page, "#mbar")["y"] >= 843
    assert page.inner_text(".win.sheet .win-sub").startswith("→ fig:")
    # 点遮罩收起：面板专门开的窗口关掉
    page.mouse.click(200, 60)
    page.wait_for_function("() => !document.querySelector('.win.sheet') && Object.keys(Tiling.state.windows).length === 1")
    # 再开一次，“在新窗口打开”：成为焦点窗口、占满屏
    page.click(f'{W1} .doc-root a.xref[href^="#L-zh-fig:"] >> nth=0')
    page.wait_for_selector(".win.sheet .doc-root .row")
    page.click('.win.sheet [data-wm="promote"]')
    page.wait_for_function("() => !document.querySelector('.win.sheet') && Tiling.state.workspaces[1].focus === 'w3'")
    assert box(page, ".win[data-id=w3]")["width"] == 390 and not page.is_visible(W1)

    # 窗口面板：两个窗口，轻点切换；× 关窗；工作区 2
    page.click("#m-wins")
    page.wait_for_selector("#m-sheet:not([hidden]) .m-win")
    page.wait_for_timeout(350)
    assert page.locator("#m-sheet .m-win").count() == 2
    assert page.locator("#m-sheet .m-ws").count() == 9
    assert box(page, "#m-sheet")["y"] + box(page, "#m-sheet")["height"] == pytest.approx(844, abs=1)
    page.click('#m-sheet .m-win[data-id="w1"] .m-win-open')
    page.wait_for_function("() => Tiling.state.workspaces[1].focus === 'w1'")
    assert page.is_visible(W1) and not page.is_visible(".win[data-id=w3]")
    page.click("#m-wins")
    page.click('#m-sheet .m-win[data-id="w3"] .m-win-close')
    page.wait_for_function("() => Object.keys(Tiling.state.windows).length === 1")
    assert page.locator("#m-sheet .m-win").count() == 1
    page.click('#m-sheet .m-ws[data-ws="2"]')
    page.wait_for_selector("#launcher:not([hidden]) li")
    assert page.evaluate("Tiling.state.active") == 2 and page.inner_text("#mbar .mb-ws") == "2"
    # 启动器：贴顶、几乎占满宽，条目够大；选了就在工作区 2 开一个占满屏的窗口
    lb = box(page, ".launcher-box")
    assert lb["width"] >= 360 and lb["y"] < 40, lb
    assert box(page, "#launcher-list li")["height"] >= 44
    page.click('#launcher-list li:has-text("正文")')
    page.wait_for_selector('.ws[data-ws="2"] .win .doc-root .row')
    assert box(page, '.ws[data-ws="2"] .win')["width"] == pytest.approx(390, abs=0.5)
    no_hscroll(page)
    assert errors == []
    ctx.close()


def test_phone_reduced_motion_and_dark(live_url, browser):
    """减少动态效果：面板与窗口没有动画；暗色下底部栏、面板用暗色材质。"""
    ctx, page, errors = open_phone(browser, live_url, reduced_motion="reduce", color_scheme="dark")
    page.click("#m-wins")
    page.wait_for_selector("#m-sheet:not([hidden])")
    assert page.evaluate("getComputedStyle(document.querySelector('#m-sheet')).animationName") == "none"
    dark = page.evaluate("getComputedStyle(document.querySelector('#m-sheet')).backgroundColor")
    assert dark != "rgb(255, 255, 255)", dark
    assert errors == []
    ctx.close()


def test_tablet_two_panes(rich_url, browser):
    """平板（触屏、两边 ≥ 600 px）：底部栏；竖屏最多两格上下排，第三个窗口顶替较早获得焦点的那格。"""
    ctx, page, errors = open_shell(browser, rich_url, paper="demo", **TABLET)
    assert "wm-tablet" in body_class(page) and page.is_visible("#mbar") and page.is_visible("#ws-list")
    page.click(f'{W1} .doc-root a.xref[href^="#L-zh-fig:"] >> nth=0')
    page.wait_for_selector(".win[data-id=w2] .doc-root .row")
    page.wait_for_timeout(400)
    a, b = box(page, W1), box(page, ".win[data-id=w2]")
    assert a["width"] == b["width"] >= 790 and a["y"] + a["height"] < b["y"], (a, b)
    assert b["y"] + b["height"] <= box(page, "#mbar")["y"] + 1
    # 拖两格之间的缝：上格变高，存成偏好；双击恢复一半
    gap = box(page, ".split.v")
    x, y = gap["x"] + gap["width"] / 2, gap["y"] + gap["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 150, steps=5)
    page.mouse.up()
    a2, b2 = box(page, W1), box(page, ".win[data-id=w2]")
    assert a2["height"] > a["height"] + 100 and b2["height"] < b["height"] - 100, (a2, b2)
    assert page.evaluate("JSON.parse(localStorage.getItem('paper-review:tabletRatio'))") > 0.6
    page.dblclick(".split.v")
    assert abs(box(page, W1)["height"] - a["height"]) < 2
    page.click("#m-launch")
    page.click('#launcher-list li:has-text("补充材料")')
    page.wait_for_selector(".win[data-id=w3] .doc-root .row")
    page.wait_for_timeout(400)
    shown = page.eval_on_selector_all(".ws:not(.off) > .win:not(.behind)", "els => els.map((e) => e.dataset.id)")
    assert sorted(shown) == ["w2", "w3"], shown
    assert errors == []
    ctx.close()


def test_tablet_portrait_bars_not_crowded(live_url, browser):
    """平板竖屏：顶栏只留用着的、当前的和一个空位编号，编号不折行、论文名不截断；底部栏窗口与目录靠左、启动器靠右。"""
    ctx, page, errors = open_shell(browser, live_url, **TABLET)
    visible = page.evaluate("[...document.querySelectorAll('#ws-list .ws-dot')].filter((b) => b.offsetParent).map((b) => +b.dataset.ws)")
    assert visible == [1, 2], visible
    dot = box(page, '#ws-list [data-ws="1"]')
    assert dot["height"] <= 36, dot
    assert page.evaluate("(() => { const l = document.querySelector('#paper-name'); return l.scrollWidth <= l.clientWidth + 1; })()")
    wins, launch = box(page, "#m-wins"), box(page, "#m-launch")
    assert wins["x"] < 60 and launch["x"] + launch["width"] > 820 - 60, (wins, launch)
    no_hscroll(page)
    assert errors == []
    ctx.close()


def test_phone_workspace_grid_close_button(live_url, browser):
    """工作区面板的格子：有窗口或已绑论文的带常显 ×，点了关闭整个工作区（不切换）并给撤销提示；空格子没有 ×。"""
    ctx, page, errors = open_phone(browser, live_url)
    page.click("#m-wins")
    assert page.locator('#m-sheet [data-ws="1"] .m-ws-close').is_visible()
    assert page.locator('#m-sheet [data-ws="2"] .m-ws-close').count() == 0
    assert page.get_attribute('#m-sheet [data-ws="1"] .m-ws-close', "aria-label") == "关闭工作区 1"
    page.click('#m-sheet [data-ws="1"] .m-ws-close')
    assert page.evaluate("Tiling.state.active") == 1 and page.evaluate("Tiling.state.workspaces[1].paper") is None
    assert page.evaluate("Object.keys(Tiling.state.windows).length") == 0
    assert page.locator('#m-sheet [data-ws="1"] .m-ws-close').count() == 0 and page.locator("#m-sheet").is_visible()
    assert "已关闭工作区 1（1 个窗口）" in page.inner_text("#toast")
    page.click("#toast button")
    assert page.evaluate("Tiling.state.workspaces[1].paper") == "example" and page.evaluate("Object.keys(Tiling.state.windows).length") == 1
    assert errors == []
    ctx.close()
