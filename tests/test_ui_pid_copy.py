"""浏览器端：点段号复制纯编号（如 res-17）。桌面 / 手机点击只复制、不跳转（Alt+点击同样只复制）；
平板复制并选中本段；
navigator.clipboard 不可用（http 访问的非安全上下文）时退回 textarea + execCommand；
未编号段的段号不是链接（无 href、无 data-copy），点了什么也不做。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from test_ui_mobile import PHONE, TABLET  # noqa: E402
from test_ui_shell import open_shell  # noqa: E402

W1 = ".win[data-id=w1]"
PID = f"{W1} .doc-root > .row.block:not([hidden]) > .row-head a.pid[data-copy]"

# 模拟非安全上下文：没有 navigator.clipboard；execCommand('copy') 记下当时选中的文字
NO_CLIPBOARD = """
Object.defineProperty(Navigator.prototype, 'clipboard', { get: () => undefined, configurable: true });
document.execCommand = (cmd) => {
  const el = document.activeElement;
  window.__copied = cmd === 'copy' && el && 'value' in el ? el.value.slice(el.selectionStart, el.selectionEnd) : null;
  return cmd === 'copy';
};
"""


def nth_pid(page, n=3):
    loc = page.locator(PID).nth(n)
    loc.scroll_into_view_if_needed()
    return loc, loc.get_attribute("data-copy")


def wait_toast(page, text):
    page.wait_for_function("(t) => document.querySelector('#toast')?.textContent.includes(t)", arg=text)


# 跳转（jump）会让目标段闪烁；普通点按段头也会让本段获得阅读焦点，所以不能拿 read-focus 判断是否跳转
FLASH = "document.querySelector('.win[data-id=w1] .doc-root > .row.flash')?.dataset.pid ?? null"


def test_desk_click_copies_pid_without_jump(live_url, browser):
    ctx, page, errors = open_shell(browser, live_url, permissions=["clipboard-read", "clipboard-write"])
    pid, pid_id = nth_pid(page)
    assert pid_id and not pid_id.startswith("#")
    assert pid.get_attribute("title").endswith("点击复制段号")
    assert "Alt" not in pid.get_attribute("title")
    pid.click()
    wait_toast(page, f"已复制 {pid_id}")
    assert page.evaluate("navigator.clipboard.readText()") == pid_id
    # 点击不跳转：本段不闪烁
    page.wait_for_timeout(300)
    assert page.evaluate(FLASH) != pid_id
    # Alt+点击不再特殊处理：同样只复制、不跳转
    other, other_id = nth_pid(page, 5)
    other.click(modifiers=["Alt"])
    wait_toast(page, f"已复制 {other_id}")
    assert page.evaluate("navigator.clipboard.readText()") == other_id
    page.wait_for_timeout(300)
    assert page.evaluate(FLASH) != other_id
    # 标题行的段号（有编号时）同样可复制
    heads = page.locator(f"{W1} .doc-root > .row.heading:not([hidden]) a.pid[data-copy]")
    if heads.count():
        head = heads.first
        head_id = head.get_attribute("data-copy")
        head.scroll_into_view_if_needed()
        head.click()
        wait_toast(page, f"已复制 {head_id}")
        assert page.evaluate("navigator.clipboard.readText()") == head_id
    assert errors == []
    ctx.close()


def test_fallback_without_clipboard_api(live_url, browser):
    errors: list[str] = []
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    ctx.add_init_script(NO_CLIPBOARD)
    page = ctx.new_page()
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(live_url + "?paper=example", wait_until="networkidle")
    page.wait_for_selector(PID)
    assert page.evaluate("navigator.clipboard") is None
    pid, pid_id = nth_pid(page)
    pid.click()
    wait_toast(page, f"已复制 {pid_id}")
    assert page.evaluate("window.__copied") == pid_id
    assert page.locator("body > textarea").count() == 0   # 临时 textarea 用完即删
    assert errors == []
    ctx.close()


def test_unmarked_row_not_copied(live_url, browser):
    ctx, page, errors = open_shell(browser, live_url)
    # 未编号段（若稿里没有）：渲染层面检查 data-copy 只出现在有编号的段号上
    bad = page.evaluate(f"""[...document.querySelectorAll('{W1} .doc-root a.pid')]
      .filter((a) => a.dataset.copy !== undefined && (a.textContent === '未编号' || a.dataset.copy !== a.textContent)).length""")
    assert bad == 0
    # 未编号段的段号不是链接：没有 href / data-copy，鼠标指针是默认箭头；点了不复制、不跳转
    unmarked = page.locator(f"{W1} .doc-root > .row:not([hidden]) > .row-head a.pid:not([data-copy])")
    assert page.evaluate(f"""[...document.querySelectorAll('{W1} .doc-root .row-head a.pid:not([data-copy])')]
      .filter((a) => a.hasAttribute('href')).length""") == 0
    if unmarked.count():
        u = unmarked.first
        u.scroll_into_view_if_needed()
        assert u.evaluate("(a) => getComputedStyle(a).cursor") != "pointer"
        u.click()
        page.wait_for_timeout(300)
        assert page.evaluate(FLASH) is None
        assert "已复制" not in (page.evaluate("document.querySelector('#toast').textContent") or "")
    assert errors == []
    ctx.close()


def test_phone_tap_copies_pid(live_url, browser):
    ctx, page, errors = open_shell(browser, live_url, permissions=["clipboard-read", "clipboard-write"], **PHONE)
    page.wait_for_timeout(300)
    pid, pid_id = nth_pid(page, 2)
    b = pid.bounding_box()
    assert b["height"] < 44
    # 点按区撑到 44 px：点在段号上方 10 px 处也算点中段号
    hit = page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('a.pid')?.dataset.copy",
                        [b["x"] + b["width"] / 2, b["y"] - 10])
    assert hit == pid_id
    pid.tap()
    wait_toast(page, f"已复制 {pid_id}")
    assert page.evaluate("navigator.clipboard.readText()") == pid_id
    page.wait_for_timeout(300)
    assert page.evaluate(FLASH) != pid_id   # 轻点只复制、不跳转
    assert errors == []
    ctx.close()


def test_tablet_tap_copies_pid_and_selects_row(live_url, browser):
    ctx, page, errors = open_shell(browser, live_url, permissions=["clipboard-read", "clipboard-write"], **TABLET)
    page.wait_for_timeout(300)
    pid, pid_id = nth_pid(page, 2)
    pid.tap()
    wait_toast(page, f"已复制 {pid_id}")
    assert page.evaluate("navigator.clipboard.readText()") == pid_id
    # 平板原有行为：轻点段落头选中这一段、弹出段落操作条（不跳转）
    page.wait_for_selector("#pbar:not([hidden])")
    assert page.evaluate(f"document.querySelector('{W1} .doc-root > .row.p-selected')?.dataset.pid") == pid_id
    assert errors == []
    ctx.close()
