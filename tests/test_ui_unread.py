"""浏览器端：u/p 跳到下一/上一段未读、缺失段不占进度条、标已读后自动跳转开关（需要 playwright 与 chromium）。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from test_ui import browser, live_url, open_page  # noqa: E402,F401



def progress(page) -> tuple[int, int]:
    read, total = page.inner_text("#progress-text").split("/")
    return int(read), int(total)


def readable_rows(page, view: str) -> list[str]:
    """当前视图下该计入进度的段 pid（按渲染事实：对应语言的内容单元不是“缺失占位”，
    也不是“只在这种语言里本轮删除”的旧文 .cut）。"""
    return page.evaluate("""(view) => [...document.querySelectorAll('#doc > .row.block')].filter((el) => {
        const sel = view === 'zh' ? ['.cell.zh'] : view === 'en' ? ['.cell.en'] : ['.cell.zh', '.cell.en'];
        return !el.classList.contains('deleted') && sel.some((s) => { const c = el.querySelector(s); return c && !c.classList.contains('missing') && !c.classList.contains('cut'); });
    }).map((el) => el.dataset.pid)""", view)


def test_progress_denominator_excludes_missing(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    for view in ("dual", "zh", "en"):
        page.click(f'#view-toggle [data-view="{view}"]')
        assert progress(page)[1] == len(readable_rows(page, view)), view
    assert errors == []
    ctx.close()


def wait_read(page, n: int) -> None:
    for _ in range(100):
        if progress(page)[0] == n:
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"已读数没有变成 {n}：{progress(page)}")


def press(page, key: str) -> str:
    """先清掉旧的高亮，按键后返回被高亮（跳到）的段。"""
    page.evaluate("document.querySelectorAll('#doc > .row.flash').forEach((e) => e.classList.remove('flash'))")
    page.keyboard.press(key)
    page.wait_for_selector("#doc > .row.flash")
    return page.evaluate("document.querySelector('#doc > .row.flash').dataset.pid")


def test_jump_next_prev_unread_and_auto_advance(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    page.click('#view-toggle [data-view="zh"]')
    pids = readable_rows(page, "zh")
    assert len(pids) > 3
    page.evaluate("window.scrollTo(0, 0)")
    first = press(page, "u")
    assert first == pids[0]
    # 把它标为已读后再按 u，应跳到下一个可读段，且不会落在缺中文的段上
    page.click(f'#doc > .row[data-pid="{first}"] .act-read', force=True)
    wait_read(page, 1)
    second = press(page, "u")
    assert second == pids[1]
    assert press(page, "p") == pids[-1]  # 向前越过已读的第一段，循环到末尾
    # 自动跳转开关：默认关，开启后标已读直接跳下一段未读
    assert page.evaluate("localStorage.getItem('paper-review:autoNextUnread')") in (None, "false")
    page.evaluate("document.querySelector('#s-autonext').click()")
    assert page.evaluate("JSON.parse(localStorage.getItem('paper-review:autoNextUnread'))") is True
    page.click(f'#doc > .row[data-pid="{second}"] .act-read', force=True)
    wait_read(page, 2)
    page.wait_for_selector(f'#doc > .row.flash[data-pid="{pids[2]}"]')
    assert errors == []
    ctx.close()


def test_toc_buttons_and_unread_marks(live_url, browser):
    ctx, page, errors = open_page(browser, live_url, viewport={"width": 1400, "height": 900})
    assert page.is_visible("#toc")
    page.click("#toc-collapse")
    assert not page.is_visible("#toc") and page.is_visible("#toc-handle")
    page.click("#toc-handle")
    assert page.is_visible("#toc")
    # 目录显示每节剩余未读
    assert page.locator("#toc .cnt-unread").count() > 0
    # 未读段带标识 class；标已读后消失
    page.click('#view-toggle [data-view="zh"]')
    before = progress(page)[0]
    pid = page.evaluate("document.querySelector('#doc > .row.is-unread').dataset.pid")
    row = page.locator(f'#doc > .row[data-pid="{pid}"]')
    assert "is-unread" in row.get_attribute("class")
    page.click(f'#doc > .row[data-pid="{pid}"] .act-read', force=True)
    wait_read(page, before + 1)
    assert "is-unread" not in row.get_attribute("class")
    # 缺失侧不标：英文视图下只有可读段带标识
    n = page.locator("#doc > .row.is-unread").count()
    assert n == progress(page)[1] - progress(page)[0]
    # 设置开关
    assert page.evaluate("document.body.classList.contains('hl-unread')")
    page.evaluate("document.querySelector('#s-hlunread').click()")
    assert not page.evaluate("document.body.classList.contains('hl-unread')")
    assert errors == []
    ctx.close()
