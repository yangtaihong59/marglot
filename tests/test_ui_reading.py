"""浏览器端：已读与阅读进度（进度环、u / p、读完自动跳下一段、未读标记）、读后对比、段内对比与
对比基准切换、“展开改动对比”、表格对比、上下翻按文中顺序、PDF 插图按显示宽度绘制。
演示稿件用 conftest 的 live_url（临时 state）；改稿件的用例用 demo 稿件的临时副本。"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, tbl, wait_until  # noqa: E402
from test_figures import add_figures  # noqa: E402
from test_table_diff import NEW_ROWS, OLD_ROWS  # noqa: E402
from test_ui_shell import launch, open_shell  # noqa: E402

from marglot.server import create_app  # noqa: E402

W1 = ".win[data-id=w1]"
ROWS = f"{W1} .doc-root > .row"


# demo 稿件 intro-01 的一处改动（读后对比用）
OLD = "审阅者把中文稿与英文稿并排阅读。"
NEW = "审阅者把中文稿与英文稿并排逐段阅读。"
# 读后差异与本轮对比同一位置：段落中文栏内、替换正文显示
READ_DIFF = ' .cell[data-lang="zh"] .diff[data-key="read"]'


def wait_read_diff(page, row: str, *, fallback=False) -> None:
    """等到实际差异或读时版本缺失的提示出现，检查两栏都没有重复的已读按钮。"""
    diff = page.locator(row + READ_DIFF + ":not([hidden])")
    if fallback:
        diff.locator(".diff-legend", has_text="找不到标为已读时").wait_for()
    else:
        diff.locator("ins, del").first.wait_for()
        assert diff.locator(".diff-legend").count() == 0
    assert page.locator(row + ' .diff[data-key="read"] .diff-legend', has_text="重新标为已读").count() == 0
    assert "view-diff" in page.get_attribute(row, "class")
    assert not page.is_visible(row + ' .cell[data-lang="zh"] .content')


def call(url: str, path: str, body: dict | None = None, method: str = "GET") -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + "api/papers/demo/" + path, data=data, method=method,
                                 headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def progress(page) -> tuple[int, int]:
    read, total = page.inner_text("#progress-text").split("/")
    return int(read), int(total)


def readable_rows(page, view: str) -> list[str]:
    """当前视图下该计入进度的段（按渲染事实）。"""
    return page.evaluate("""([view, rows]) => [...document.querySelectorAll(rows + '.block')].filter((el) => {
        const sel = view === 'zh' ? ['.cell.zh'] : view === 'en' ? ['.cell.en'] : ['.cell.zh', '.cell.en'];
        return !el.classList.contains('deleted') && sel.some((s) => { const c = el.querySelector(s); return c && !c.classList.contains('missing') && !c.classList.contains('cut'); });
    }).map((el) => el.dataset.pid)""", [view, ROWS])


def set_view(page, view: str) -> None:
    page.click(f'{W1} .win-tools [data-view="{view}"]')


def press(page, key: str) -> str:
    """先清掉旧的高亮，按键后返回被高亮（跳到）的段。"""
    page.evaluate("document.querySelectorAll('.row.flash').forEach((e) => e.classList.remove('flash'))")
    page.keyboard.press(key)
    page.wait_for_selector(f"{ROWS}.flash")
    return page.evaluate(f"document.querySelector('{ROWS}.flash').dataset.pid")


def wait_read(page, n: int) -> None:
    wait_until(page, f"document.querySelector('#progress-text').textContent.split('/')[0] === '{n}'")


def test_progress_denominator_excludes_missing(live_url, browser):
    """进度分母不计当前视图里读不到的段；顶栏进度环跟随焦点阅读窗口。"""
    ctx, page, errors = open_shell(browser, live_url)
    for view in ("dual", "zh", "en"):
        set_view(page, view)
        assert progress(page)[1] == len(readable_rows(page, view)), view
    assert errors == []
    ctx.close()


def test_jump_unread_auto_advance_and_marks(live_url, browser):
    """u / p 跳到下一段 / 上一段未读，读完自动跳下一段，未读标记。"""
    ctx, page, errors = open_shell(browser, live_url)
    set_view(page, "zh")
    pids = readable_rows(page, "zh")
    page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop = 0")
    first = press(page, "u")
    assert first == pids[0]
    page.hover(f'{ROWS}[data-pid="{first}"] .row-head')
    page.click(f'{ROWS}[data-pid="{first}"] .act-read')
    wait_read(page, 1)
    second = press(page, "u")
    assert second == pids[1]
    assert press(page, "p") == pids[-1]  # 向前越过已读的第一段，循环到末尾
    # 顶栏按钮等同按键
    page.evaluate("document.querySelectorAll('.row.flash').forEach((e) => e.classList.remove('flash'))")
    page.click("#unread-next")
    page.wait_for_selector(f'{ROWS}.flash[data-pid="{pids[1]}"]')
    # 自动跳转：默认关，设置里打开后标已读直接跳下一段未读
    assert page.evaluate("localStorage.getItem('paper-review:autoNextUnread')") in (None, "false")
    page.click("#settings-btn")
    page.check(".settings-pane [data-pref=autoNextUnread]")
    assert page.evaluate("JSON.parse(localStorage.getItem('paper-review:autoNextUnread'))") is True
    page.click(f"{W1} .win-title")
    page.hover(f'{ROWS}[data-pid="{second}"] .row-head')
    page.click(f'{ROWS}[data-pid="{second}"] .act-read')
    wait_read(page, 2)
    page.wait_for_selector(f'{ROWS}.flash[data-pid="{pids[2]}"]')
    # 未读标记：可读段带 is-unread，个数 = 总数 − 已读；标已读后消失；设置开关 hl-unread
    assert page.locator(f"{ROWS}.is-unread").count() == progress(page)[1] - progress(page)[0]
    assert "is-unread" not in page.get_attribute(f'{ROWS}[data-pid="{second}"]', "class")
    assert page.evaluate("document.body.classList.contains('hl-unread')")
    page.uncheck(".settings-pane [data-pref=hlUnread]")
    assert not page.evaluate("document.body.classList.contains('hl-unread')")
    assert errors == []
    ctx.close()


@pytest.fixture
def demo(demo_cfg, tmp_path):
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    yield demo_cfg, url
    server.should_exit = True
    thread.join(timeout=10)


def open_demo(browser, url):
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + "?paper=demo", wait_until="networkidle")
    page.wait_for_selector(f"{ROWS}")
    return ctx, page, errors


def mark_read(page, pid: str) -> None:
    sel = f'{ROWS}[data-pid="{pid}"]'
    page.hover(sel + " .row-head")
    page.click(sel + " .act-read")
    wait_until(page, f"document.querySelector('{sel}').classList.contains('is-read')")


def test_mark_all_and_undo_across_windows(demo, browser):
    cfg, url = demo
    tex = cfg.papers[0].manuscript / "sections/intro.tex"
    tex.write_text(tex.read_text() + "\n%%¶ en-only\nEnglish only.\n")
    call(url, "reads", {"para_id": "intro-01", "shas": {"zh": "old"}}, "PUT")
    ctx, page, errors = open_demo(browser, url)
    page.set_viewport_size({"width": 1600, "height": 500})
    set_view(page, "zh")
    mark_read(page, "intro-02")
    before = call(url, "reads")["reads"]
    read, total = progress(page)
    assert read == 1 and total == len(readable_rows(page, "zh"))
    launch(page, "正文")
    other = page.locator(".win[data-id=w3] .win-body")
    stale = other.locator('[data-pid="intro-01"] .act-read')
    stale.wait_for(state="attached")
    assert stale.text_content() == "重新标为已读"

    puts = []
    page.on("request", lambda req: puts.append(req.post_data_json) if req.method == "PUT" and "/reads" in req.url else None)
    more = page.locator(f"{W1} .win-more")
    mark = page.locator('#win-menu .menu-app[aria-label="阅读"] button', has_text="全部标为已读")
    more.click()
    page.select_option('#win-menu [data-f="notes"]', "any")  # 筛选结果为零，仍按当前语言全文统计
    assert not page.locator(f"{ROWS}.block:visible").count()
    page.once("dialog", lambda dialog: dialog.dismiss())
    mark.click()
    assert not puts and page.is_hidden("#win-menu")
    more.click()
    top = other.evaluate("el => { el.scrollTop = 120; return el.scrollTop; }")
    assert top > 0
    messages = []
    page.once("dialog", lambda dialog: (messages.append(dialog.message), dialog.accept()))
    mark.click()
    wait_read(page, total)
    assert f"将 {total - 1} 段标为已读" in messages[0] and "1 段读后有改动" in messages[0]
    assert len(puts) == 1 and len(puts[0]["items"]) == total - 1
    assert "en-only" not in call(url, "reads")["reads"]
    assert stale.text_content() == "取消已读" and other.evaluate("el => el.scrollTop") == top
    assert not page.locator(".toc .cnt-unread").count()
    more.click()
    assert mark.is_disabled()
    page.keyboard.press("Escape")
    assert f"已将 {total - 1} 段标为已读" in page.inner_text("#toast")
    page.click("#toast button:text('撤销')")
    wait_read(page, read)
    assert len(puts) == 2 and call(url, "reads")["reads"] == before
    assert stale.text_content() == "重新标为已读" and page.locator(".toc .cnt-unread").count()
    assert other.evaluate("el => el.scrollTop") == top
    assert not errors
    ctx.close()


def test_mark_all_undo_restores_unread_filter_position(demo, browser):
    _, url = demo
    ctx, page, errors = open_demo(browser, url)
    page.set_viewport_size({"width": 1600, "height": 460})
    page.click(f"{W1} .win-more")
    page.check('#win-menu [data-f="unread"]')
    pane = page.locator(f"{W1} .win-body")
    top = pane.evaluate("el => { el.scrollTop = 120; return el.scrollTop; }")
    assert top > 0
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#win-menu button", has_text="全部标为已读").click()
    page.wait_for_selector("#toast button")
    assert not page.locator(f"{ROWS}.block:visible").count()
    page.click("#toast button")
    wait_read(page, 0)
    assert pane.evaluate("el => el.scrollTop") == top
    assert not errors
    ctx.close()


def test_read_then_edit_shows_diff_since_read(demo, browser):
    """标为已读后段落被改：“读后有改动”可点，原位显示读后差异；读时版本找不到时改用读前最近一版并说明。"""
    cfg, url = demo
    head = subprocess.run(["git", "-C", str(cfg.repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    ctx, page, errors = open_demo(browser, url)
    row = f'{ROWS}[data-pid="intro-01"]'
    mark_read(page, "intro-01")
    assert call(url, "reads")["reads"]["intro-01"]["commit_sha"] == head
    assert not page.is_visible(row + " .read-mark")

    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW), encoding="utf-8")
    requests = []
    page.on("request", lambda req: requests.append(req.url))
    page.reload(wait_until="networkidle")
    page.wait_for_selector(row + " .act-readdiff:not([hidden])")
    assert any("/diff-warm?" in url for url in requests)
    assert any("/read-base?para=intro-01" in url for url in requests)
    badge = page.locator(row + " .act-readdiff")
    assert badge.inner_text() == "读后有改动 · 本轮"
    assert badge.evaluate("(b) => b.tagName") == "BUTTON" and "点击查看" in badge.get_attribute("aria-label")
    badge.click()
    wait_read_diff(page, row)
    assert sum("/read-base?para=intro-01" in url for url in requests) == 1
    assert page.locator(row + READ_DIFF + " ins", has_text="逐段").count() == 1
    assert badge.get_attribute("aria-expanded") == "true"
    # 同一位置一次只显示一种对比：点“对比”换成相对对比基准的本轮对比
    page.hover(row + " .row-head")
    page.click(row + " .act-diff")
    assert page.is_visible(row + ' .cell[data-lang="zh"] .diff[data-key="base"]')
    assert not page.is_visible(row + READ_DIFF) and badge.get_attribute("aria-expanded") == "false"
    badge.click()
    assert page.is_visible(row + READ_DIFF) and not page.is_visible(row + ' .cell[data-lang="zh"] .diff[data-key="base"]')
    badge.click()
    assert not page.is_visible(row + READ_DIFF) and "view-diff" not in page.get_attribute(row, "class")

    # 读时版本找不到：改用读之前最近一版，并说明
    call(url, "reads", {"para_id": "intro-01", "read": True, "shas": {"zh": "deadbeef", "en": None}}, "PUT")
    page.reload(wait_until="networkidle")
    page.wait_for_selector(row + " .act-readdiff:not([hidden])")
    page.click(row + " .act-readdiff")
    wait_read_diff(page, row, fallback=True)
    assert not errors, errors
    ctx.close()


def test_stale_summary_walk_and_reread(demo, browser):
    """顶栏“N 段读后有改动”：点它（或按 i）逐段跳到读后有改动的段并展开读时 → 现在的差异，
    段落右上角的“重新标为已读”和 r 键都写入当前指纹、收起差异并更新计数；手机上入口在底部栏，用短文字。"""
    cfg, url = demo
    ctx, page, errors = open_demo(browser, url)
    for pid in ("intro-01", "intro-02", "intro-04"):
        mark_read(page, pid)
    assert page.is_hidden("#stale-next")
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW).replace("稳定的编号", "稳定的段落编号"), encoding="utf-8")
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#stale-next:not([hidden])")
    stale = page.evaluate(f"[...document.querySelectorAll('{ROWS} .act-readdiff:not([hidden])')].map((b) => b.closest('.row').dataset.pid)")
    assert stale == ["intro-01", "intro-04"]
    assert page.inner_text("#stale-next") == "2 段读后有改动"
    assert progress(page)[0] == 1  # 读后有改动按未读计

    page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop = 0")
    page.click("#stale-next")
    row = f'{ROWS}[data-pid="intro-01"]'
    page.wait_for_selector(row + ".flash")
    wait_read_diff(page, row)
    page.hover(row + " .row-head")
    reread = page.locator(row + " .row-head .row-actions .act-read")
    assert reread.is_visible() and reread.inner_text() == "重新标为已读"
    assert page.locator(row + " button", has_text="重新标为已读").count() == 1
    reread.click()
    wait_until(page, f"document.querySelector('{row}').classList.contains('is-read')")
    assert page.inner_text("#stale-next") == "1 段读后有改动"
    assert "还有 1 段读后有改动" in page.inner_text("#toast")
    assert not page.is_visible(row + READ_DIFF)  # 重新标为已读后收起差异
    page.reload(wait_until="networkidle")  # 写入的是当前指纹：刷新后仍是已读
    page.wait_for_selector("#stale-next:not([hidden])")
    assert "is-read" in page.get_attribute(row, "class") and page.inner_text("#stale-next") == "1 段读后有改动"

    row4 = f'{ROWS}[data-pid="intro-04"]'
    assert press(page, "i") == "intro-04"
    wait_read_diff(page, row4)
    # 手机：入口在底部栏，短文字；点它同样跳过去展开差异
    phone = phone_like(browser, ctx)
    chip = phone.locator("#mbar #stale-next")
    assert chip.is_visible() and chip.inner_text() == "读后改 1"
    chip.click()
    phone.wait_for_selector(row4 + ".flash")
    wait_read_diff(phone, row4)
    phone.context.close()
    page.hover(row4 + " .row-head")
    page.keyboard.press("r")
    wait_until(page, "document.querySelector('#stale-next').hidden")
    assert progress(page)[0] == 3
    assert not page.is_visible(row4 + READ_DIFF)
    assert "读后有改动的段落都已重新标为已读" in page.inner_text("#toast")
    assert not errors, errors
    ctx.close()


def opened(page, row: str) -> None:
    wait_until(page, f"document.querySelector('{row}').dataset.diff === 'base'")
    assert page.is_visible(row + ' .cell[data-lang="zh"] .diff[data-key="base"]')


def test_keys_toggle_diff_and_confirm_read(demo, browser):
    """窗口键 d 开 / 关当前段（最近跳到或点击的段）的对比，Shift+D 关掉全部，r 切换已读 / 未读，标为已读时收起对比。
    两段在工作区里改过，既是本轮修改也是读后有改动，d 打开的是本轮对比。"""
    cfg, url = demo
    ctx, page, errors = open_demo(browser, url)
    for pid in ("intro-01", "intro-04"):
        mark_read(page, pid)
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW).replace("稳定的编号", "稳定的段落编号"), encoding="utf-8")
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#stale-next:not([hidden])")
    row, row4 = f'{ROWS}[data-pid="intro-01"]', f'{ROWS}[data-pid="intro-04"]'
    page.click(f"{W1} .win-title")

    page.click(row + " .cell")
    page.keyboard.press("d")
    opened(page, row)
    page.keyboard.press("d")
    assert "view-diff" not in page.get_attribute(row, "class")

    page.keyboard.press("d")
    opened(page, row)
    assert press(page, "i") == "intro-04"
    wait_read_diff(page, row4)
    page.keyboard.press("d")  # 先收起 I 自动展开的读后差异
    page.click(row4 + " .cell")
    page.keyboard.press("d")
    opened(page, row4)
    page.keyboard.press("Shift+D")
    wait_until(page, f"!document.querySelector('{ROWS}.view-diff')")

    page.click(row4 + " .cell")
    page.keyboard.press("d")
    opened(page, row4)
    page.keyboard.press("r")
    wait_until(page, f"document.querySelector('{row4}').classList.contains('is-read')")
    assert "view-diff" not in page.get_attribute(row4, "class")
    assert page.inner_text("#stale-next") == "1 段读后有改动"
    page.keyboard.press("r")  # 再按一次切回未读
    wait_until(page, f"!document.querySelector('{row4}').classList.contains('is-read')")
    page.keyboard.press("r")
    wait_until(page, f"document.querySelector('{row4}').classList.contains('is-read')")
    assert not errors, errors
    ctx.close()


def test_arrow_keys_reading_scope_and_guards(demo, browser):
    """阅读窗口里 ↓/↑ 跳未读、← 开关对比、→ 切换已读；在批注编辑框、菜单和批注列表窗口里按方向键不触发。"""
    cfg, url = demo
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW).replace("稳定的编号", "稳定的段落编号"), encoding="utf-8")
    ctx, page, errors = open_demo(browser, url)
    set_view(page, "zh")
    pids = readable_rows(page, "zh")
    row1 = f'{ROWS}[data-pid="intro-01"]'
    page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop = 0")

    # ↓ / ↑ 在阅读窗口里跳下一段 / 上一段未读
    assert press(page, "ArrowDown") == pids[0]
    assert press(page, "ArrowDown") == pids[1]
    assert press(page, "ArrowUp") == pids[0]

    # ← 开关当前段对比；→ 切换已读（标已读时收起对比）
    page.click(row1 + " .cell")
    page.keyboard.press("ArrowLeft")
    opened(page, row1)
    page.keyboard.press("ArrowLeft")
    assert "view-diff" not in page.get_attribute(row1, "class")
    page.keyboard.press("ArrowLeft")
    opened(page, row1)
    page.keyboard.press("ArrowRight")
    wait_until(page, f"document.querySelector('{row1}').classList.contains('is-read')")
    assert "view-diff" not in page.get_attribute(row1, "class")
    page.keyboard.press("ArrowRight")
    wait_until(page, f"!document.querySelector('{row1}').classList.contains('is-read')")

    # 批注编辑框里按方向键不触发任何阅读命令
    page.keyboard.press("c")
    ta = page.locator(f"{row1} .composer textarea")
    ta.wait_for(state="visible")
    ta.type("test")
    page.evaluate("document.querySelectorAll('.row.flash').forEach((e) => e.classList.remove('flash'))")
    for key in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"):
        page.keyboard.press(key)
    page.wait_for_timeout(100)
    assert page.locator(f"{ROWS}.flash").count() == 0
    assert "is-read" not in page.get_attribute(row1, "class")
    assert "view-diff" not in page.get_attribute(row1, "class")
    page.keyboard.press("Escape")
    ta.wait_for(state="detached")

    # 打开窗口菜单时按方向键不触发阅读命令（无论焦点在菜单项还是菜单标题）
    page.click(f"{W1} .win-more")
    page.wait_for_selector("#win-menu:not([hidden])")
    page.evaluate("document.querySelectorAll('.row.flash').forEach((e) => e.classList.remove('flash'))")
    for key in ("ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"):
        page.keyboard.press(key)
    page.evaluate("document.activeElement?.blur?.()")
    for key in ("ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"):
        page.keyboard.press(key)
    page.wait_for_timeout(100)
    assert page.locator(f"{ROWS}.flash").count() == 0
    assert "is-read" not in page.get_attribute(row1, "class")
    assert "view-diff" not in page.get_attribute(row1, "class")
    page.keyboard.press("Escape")
    page.wait_for_selector("#win-menu", state="hidden")

    # 焦点在批注列表窗口时按方向键不触发阅读窗口命令
    launch(page, "批注列表")
    page.wait_for_selector(".win .nl-list")
    assert page.evaluate("Tiling.state.windows[Tiling.state.workspaces[Tiling.state.active].focus].app") == "notes"
    page.evaluate("document.querySelectorAll('.row.flash').forEach((e) => e.classList.remove('flash'))")
    for key in ("ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"):
        page.keyboard.press(key)
    page.wait_for_timeout(100)
    assert page.locator(f"{ROWS}.flash").count() == 0
    assert "is-read" not in page.get_attribute(row1, "class")
    assert "view-diff" not in page.get_attribute(row1, "class")
    assert not errors, errors
    ctx.close()


def test_earlier_round_read_diff_base_switch_and_show_diff(demo, browser):
    """对比基准在窗口的面板里切换（“其他 ref…”输入提交号）；B 类（之前轮次改过）与 A 类（本轮改过）的徽标与对比；
    “展开改动对比”展开 / 收起，手动点开的不收。"""
    cfg, url = demo
    repo = cfg.repo
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    ctx, page, errors = open_demo(browser, url)
    for pid in ("intro-01", "intro-04"):
        mark_read(page, pid)
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW), encoding="utf-8")
    for args in (["add", "-A"], ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false",
                                 "commit", "-qm", "edit intro-01"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    after_b = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    tex.write_text(tex.read_text(encoding="utf-8").replace("稳定的编号", "稳定的段落编号"), encoding="utf-8")

    # 菜单里换对比基准：其他 ref… → 输入提交号；窗口状态记下 base
    page.reload(wait_until="networkidle")
    page.wait_for_selector(ROWS)
    page.click(f"{W1} .win-more")
    page.wait_for_selector("#win-menu .menu-app .base-select optgroup", state="attached")
    page.once("dialog", lambda d: d.accept(after_b))
    page.select_option("#win-menu .menu-app .base-select", "__custom")
    row_b = f'{ROWS}[data-pid="intro-01"]'
    row_a = f'{ROWS}[data-pid="intro-04"]'
    page.wait_for_selector(row_b + " .act-readdiff:not([hidden])")
    page.wait_for_selector(row_a + " .act-readdiff:not([hidden])")
    wait_until(page, f"Tiling.state.windows.w1.state.base === '{after_b}'")  # 窗口状态防抖后写入
    assert page.input_value("#win-menu .base-select") == after_b and page.is_visible("#win-menu")
    page.keyboard.press("Escape")
    badge_b = page.locator(row_b + " .act-readdiff")
    badge_a = page.locator(row_a + " .act-readdiff")
    assert badge_b.inner_text() == "读后有改动 · 之前轮次" and badge_a.inner_text() == "读后有改动 · 本轮"
    assert "之前轮次" in badge_b.get_attribute("aria-label") and "标为已读时" in badge_b.get_attribute("aria-label")

    btn_b = page.locator(row_b + " .act-diff")
    assert btn_b.count() == 1
    page.hover(row_b + " .row-head")
    btn_b.click()
    wait_read_diff(page, row_b)
    assert page.locator(row_b + READ_DIFF + " ins", has_text="逐段").count() == 1
    assert btn_b.get_attribute("aria-pressed") == "true" and badge_b.get_attribute("aria-expanded") == "true"
    btn_b.click()
    assert not page.is_visible(row_b + READ_DIFF) and btn_b.get_attribute("aria-pressed") == "false"

    # 展开改动对比：B 类展开读后差异、A 类展开本轮对比；取消收起
    page.click(f"{W1} .win-more")
    page.check("#win-menu .menu-app .f-diff")
    wait_read_diff(page, row_b)
    assert "view-diff" in page.get_attribute(row_a, "class")
    page.uncheck("#win-menu .menu-app .f-diff")
    assert not page.is_visible(row_b + READ_DIFF) and "view-diff" not in page.get_attribute(row_a, "class")
    page.click(f"{W1} .win-more")
    # 手动点开的不收
    page.hover(row_b + " .row-head")
    btn_b.click()
    page.wait_for_selector(row_b + READ_DIFF + ":not([hidden])")
    page.click(f"{W1} .win-more")
    page.check("#win-menu .menu-app .f-diff")
    page.uncheck("#win-menu .menu-app .f-diff")
    assert page.is_visible(row_b + READ_DIFF)
    page.click(f"{W1} .win-more")
    page.hover(row_b + " .row-head")
    btn_b.click()
    # 手机（同一份布局与窗口状态）：轻点 B 类段，操作条有“对比”，点开是读后差异
    phone = phone_like(browser, ctx)
    tap_row(phone, "intro-01")
    assert phone.locator('#pbar [data-act=".act-diff"]').count() == 1
    phone.click('#pbar [data-act=".act-diff"]')
    wait_read_diff(phone, row_b)
    phone.context.close()
    # 读后有改动的段重新标为已读：只因读后有改动而显示的“对比”按钮隐藏，手机操作条里也没有
    page.hover(row_b + " .row-head")
    page.click(row_b + " .act-read")
    wait_until(page, f"document.querySelector('{row_b} .act-diff').hidden")
    phone = phone_like(browser, ctx)
    tap_row(phone, "intro-01")
    assert phone.locator('#pbar [data-act=".act-read"]').count() == 1
    assert phone.locator('#pbar [data-act=".act-diff"]').count() == 0
    phone.context.close()
    assert not errors, errors
    ctx.close()


def phone_like(browser, ctx):
    """与 ctx 同一份本地存储（布局、窗口状态、偏好）的手机页面。"""
    phone = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                storage_state=ctx.storage_state())
    page = phone.new_page()
    page.goto(ctx.pages[0].url, wait_until="networkidle")
    page.wait_for_selector(ROWS)
    return page


def tap_row(page, pid: str) -> None:
    """手机上轻点一段的正文（先滚到窗口中间），等段落操作条出现。"""
    sel = f'{ROWS}[data-pid="{pid}"]'
    page.evaluate(f"document.querySelector('{sel}').scrollIntoView({{block: 'center'}})")
    page.wait_for_timeout(200)
    b = page.locator(f"{sel} .cell.zh .content").first.bounding_box()
    page.touchscreen.tap(b["x"] + 30, b["y"] + 12)
    page.wait_for_selector("#pbar:not([hidden])")


def test_read_diff_without_diff_view_plugin(demo_cfg, tmp_path, browser):
    """关掉 diff-view 插件时“读后有改动”只是文字徽标，没有对比按钮，页面照常。"""
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl(["diff-view"])))
    try:
        ctx, page, errors = open_demo(browser, url)
        row = f'{ROWS}[data-pid="intro-01"]'
        mark_read(page, "intro-01")
        tex = demo_cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
        tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW), encoding="utf-8")
        page.reload(wait_until="networkidle")
        page.wait_for_selector(row + " .read-mark:not([hidden])")
        badge = page.locator(row + " .read-mark")
        assert badge.inner_text() == "读后有改动" and badge.evaluate("(b) => b.tagName") == "SPAN"
        assert page.locator(row + " .act-diff").count() == 0
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_table_diff_in_window(demo, browser):
    """段内对比里表格仍是表格，只有改动的格带差分。"""
    cfg, url = demo
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD_ROWS, NEW_ROWS), encoding="utf-8")
    ctx, page, errors = open_demo(browser, url)
    row = f'{ROWS}[data-pid="intro-03"]'
    page.hover(row + " .row-head")
    hit = page.evaluate(f"""() => {{ const b = document.querySelector('{row} .act-diff').getBoundingClientRect();
      const e = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2); return !!(e && e.closest('.act-diff')); }}""")
    assert hit, "“对比”按钮可见、没被盖住"
    page.click(row + " .act-diff")
    diff = row + ' .cell[data-lang="zh"] .diff'
    page.wait_for_selector(diff + " table.dtable")
    assert page.locator(diff + " table").count() == 1 and page.locator(diff + " tr").count() == 3
    mod = page.locator(diff + " td.dc-mod")
    assert mod.count() == 1 and mod.locator("del.d").inner_text() == "2" and mod.locator("ins.d").inner_text() == "3"
    assert page.locator(diff + " tr.dr-add td.dc-add").all_inner_texts() == ["5", "6"]
    assert not errors, errors
    ctx.close()


def test_unread_and_pending_follow_text_order(demo_cfg, tmp_path, browser):
    """未读与待处理批注按文中顺序走，
    收在“缺 N 段”折叠条里的段跳到时先展开。"""
    ms = demo_cfg.papers[0].manuscript
    tex = ms / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace("%%¶ intro-02", "%%¶ intro-new\n新插的一段，英文稿还没有。\n%%¶ intro-02", 1),
                   encoding="utf-8")
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    try:
        for pid in ("intro-04", "intro-new"):  # 创建先后是 intro-04 在前，文中顺序是 intro-new 在前
            req = urllib.request.Request(url + "api/papers/demo/annotations", method="POST",
                                         data=json.dumps({"para_id": pid, "lang": "zh", "text": "看一下"}).encode(),
                                         headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).read()
        req = urllib.request.Request(url + "api/papers/demo/rounds/submit", method="POST", data=b"{}",
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=60).read()
        ctx, page, errors = open_demo(browser, url)
        page.set_viewport_size({"width": 1400, "height": 600})
        seen = []
        for _ in range(8):
            page.click("#unread-next")
            page.wait_for_timeout(250)
            seen.append(page.evaluate(f"document.querySelector('{ROWS}.flash').dataset.pid"))
            page.evaluate("document.querySelectorAll('.row.flash').forEach((e) => e.classList.remove('flash'))")
        order = page.evaluate(f"[...document.querySelectorAll('{ROWS}')].map((e) => e.dataset.pid)")
        idx = [order.index(p) for p in seen]
        wrap = next((k for k in range(1, len(idx)) if idx[k] < idx[k - 1]), len(idx))
        assert idx[:wrap] == sorted(idx[:wrap]) and "intro-new" in seen, seen
        assert page.evaluate(f"document.querySelector('{ROWS}[data-pid=\"intro-new\"]').getClientRects().length") > 0
        assert "待处理 2" in page.inner_text("#pending-group")
        hits = []
        for _ in range(2):
            page.click("#pending-next")
            page.wait_for_timeout(400)
            hits.append(page.evaluate(f"document.querySelector('{W1} .note.active').closest('.row').dataset.pid"))
        assert hits == ["intro-new", "intro-04"], hits
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_one_sided_runs_fold(demo_cfg, tmp_path, browser):
    """双栏里连续只有一种语言的段落收成一条折叠条（缺失一侧不占位），点开显示、再点收起。"""
    tex = demo_cfg.papers[0].manuscript / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(
        "%%¶ intro-04", "%%¶ intro-en1\nOnly the English draft has this sentence.\n"
                       "%%¶ intro-en2\nAnd this one as well.\n%%¶ intro-04", 1), encoding="utf-8")
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    try:
        ctx, page, errors = open_demo(browser, url)
        bar = page.locator(f"{W1} .doc-root > .fold-bar")
        assert bar.count() == 1 and "中文缺 2 段" in bar.inner_text() and "点击展开" in bar.inner_text()
        run = bar.get_attribute("data-run")
        rows = f'{ROWS}[data-run="{run}"]'
        assert page.locator(rows).count() == 2
        missing = f"getComputedStyle(document.querySelector('{rows} .cell.missing')).display"
        assert page.evaluate(missing) == "none", "折叠时缺失一侧不占位"
        bar.locator(".fold-toggle").click()
        assert "点击收起" in bar.inner_text() and page.evaluate(missing) != "none"
        bar.locator(".fold-toggle").click()
        assert "点击展开" in bar.inner_text() and page.evaluate(missing) == "none"
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_pdf_figure_renders_at_display_width(demo_cfg, tmp_path, browser):
    """PDF 插图由 pdf.js 按显示宽度 × 像素密度画到 canvas，宽高比取自 PDF 页面；窗口变窄后按新宽度重画。PNG 插图仍是 <img>。"""
    add_figures(demo_cfg.papers[0].manuscript)
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    try:
        ctx = browser.new_context(viewport={"width": 1200, "height": 900}, device_scale_factor=2)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(url + "?paper=demo", wait_until="networkidle")
        page.wait_for_selector(ROWS)
        set_view(page, "en")
        fig = f'{ROWS}[data-pid="fig-01"] .cell[data-lang="en"] .fig-pdf'
        page.evaluate(f"document.querySelector('{ROWS}[data-pid=\"fig-01\"]').scrollIntoView({{block: 'center'}})")
        wait_until(page, f"!!document.querySelector('{fig} canvas')")
        size = page.evaluate(f"(() => {{ const e = document.querySelector('{fig}'); const c = e.querySelector('canvas');"
                             " return [e.clientWidth, c.width, e.clientHeight, c.height]; })()")
        assert abs(size[1] - 2 * size[0]) <= 2 and abs(size[3] - 2 * size[2]) <= 3, size
        assert abs(size[0] / size[2] - 612 / 792) < 0.02, "宽高比取自 PDF 页面"
        page.set_viewport_size({"width": 700, "height": 900})
        wait_until(page, f"(() => {{ const e = document.querySelector('{fig}');"
                         f" return Math.abs(e.querySelector('canvas').width - 2 * e.clientWidth) <= 2 && e.clientWidth < {size[0]}; }})()")
        png = f'{ROWS}[data-pid="fig-02"] .cell[data-lang="en"] img.fig-img'
        assert page.evaluate(f"document.querySelector('{png}').naturalWidth") == 1
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_focus_reverse_diff_and_stationary_pointer(demo, browser):
    cfg, url = demo
    ctx, page, errors = open_demo(browser, url)
    for pid in ("intro-01", "intro-04"):
        mark_read(page, pid)
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text().replace(OLD, NEW).replace("稳定的编号", "稳定的段落编号"))
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#stale-next:not([hidden])")
    first = f'{ROWS}[data-pid="intro-01"]'
    page.click(first + " .cell")
    page.hover(f'{ROWS}[data-pid="intro-02"] .cell')
    assert press(page, "i") == "intro-04"
    assert press(page, "Shift+i") == "intro-01"
    wait_read_diff(page, first)
    page.dispatch_event("body", "keydown", {"key": "I", "code": "KeyI", "shiftKey": True, "isComposing": True})
    assert page.locator(ROWS + ".read-focus").get_attribute("data-pid") == "intro-01"
    page.keyboard.press("ArrowLeft")
    assert "view-diff" not in page.get_attribute(first, "class")
    page.keyboard.press("ArrowLeft")
    opened(page, first)
    if path := os.environ.get("MARGLOT_FOCUS_SHOT"):
        page.screenshot(path=path)
    page.keyboard.press("ArrowRight")
    page.wait_for_selector(first + ".is-read.read-focus")
    assert page.inner_text("#stale-next") == "1 段读后有改动"
    assert not errors, errors
    ctx.close()


def test_focus_independent_windows_and_wheel(demo, browser):
    _, url = demo
    ctx, page, errors = open_demo(browser, url)
    first = f'{ROWS}[data-pid="intro-01"]'
    page.click(first + " .cell")
    launch(page, "正文")
    other = '.win[data-id=w3] .doc-root > .row[data-pid="intro-02"]'
    page.click(other + " .cell")
    page.keyboard.press("ArrowRight")
    page.wait_for_selector(other + ".is-read.read-focus")
    assert page.locator(first + ".read-focus.is-unread").count() == 1
    page.set_viewport_size({"width": 1600, "height": 440})
    page.click(first + " .cell")
    page.mouse.wheel(0, 500)
    wait_until(page, f"document.querySelector('{ROWS}.read-focus:not([data-pid=\"intro-01\"])')")
    assert page.locator(other + ".read-focus").count() == 1
    assert not errors, errors
    ctx.close()


def test_focus_visual_states_actions_and_narrow_mobile(demo, browser):
    """阅读焦点视觉态回归：未读/读后改动/已读三态区分、未悬停操作栏可点、360px 窄窗与手机单层无溢出。"""
    cfg, url = demo
    ctx, page, errors = open_demo(browser, url)
    mark_read(page, "intro-01")
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW), encoding="utf-8")
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#stale-next:not([hidden])")

    row1 = f'{ROWS}[data-pid="intro-01"]'
    row2 = f'{ROWS}[data-pid="intro-02"]'

    def focus_styles(sel: str) -> dict:
        return page.evaluate(f"""() => {{
            const row = document.querySelector('{sel}');
            const head = row.querySelector('.row-head');
            const pid = head.querySelector('.pid');
            const actions = head.querySelector('.row-actions');
            const btn = actions.querySelector('.act-read');
            const r = btn.getBoundingClientRect();
            const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            const bar = getComputedStyle(row, '::before');
            const surface = getComputedStyle(row, '::after');
            const dot = getComputedStyle(head, '::before');
            return {{
                cls: row.className,
                rowBg: getComputedStyle(row).backgroundColor,
                barBg: bar.backgroundColor,
                barRadius: parseFloat(bar.borderRadius),
                surfaceBg: surface.backgroundColor,
                surfaceRadius: parseFloat(surface.borderRadius),
                dotContent: dot.content,
                pidColor: getComputedStyle(pid).color,
                pidBg: getComputedStyle(pid).backgroundColor,
                actionsOpacity: parseFloat(getComputedStyle(actions).opacity),
                btnHit: !!(hit && hit.closest('.act-read')),
            }};
        }}""")

    # 1. 读后有改动焦点段（is-stale）：按 i 跳过去，指针停在窗口标题栏（未悬停段落）
    page.mouse.move(10, 10)
    assert press(page, "i") == "intro-01"
    wait_read_diff(page, row1)
    wait_until(page, f"parseFloat(getComputedStyle(document.querySelector('{row1} > .row-head .row-actions')).opacity) >= 0.8")
    st_stale = focus_styles(row1)
    assert "is-stale" in st_stale["cls"] and "read-focus" in st_stale["cls"]
    assert st_stale["dotContent"] == "none", "焦点段隐藏左侧未读圆点"
    assert st_stale["barRadius"] >= 99 and st_stale["surfaceRadius"] >= 10
    assert st_stale["actionsOpacity"] >= 0.8 and st_stale["btnHit"], st_stale
    assert page.evaluate(f"getComputedStyle(document.querySelector('{row2} > .row-head'), '::before').content") != "none"

    # 2. 不悬停直接点击焦点段右上角“重新标为已读”按钮 → 进入已读焦点态（is-read）
    page.locator(row1 + " .act-read").click()
    wait_until(page, f"document.querySelector('{row1}').classList.contains('is-read')")
    page.mouse.move(10, 10)
    page.wait_for_timeout(200)
    st_read = focus_styles(row1)
    assert "is-read" in st_read["cls"] and "is-stale" not in st_read["cls"] and "read-focus" in st_read["cls"]

    # 3. 普通未读焦点段（intro-02）：按 ↓ 跳转，不悬停
    assert press(page, "ArrowDown") == "intro-02"
    page.mouse.move(10, 10)
    wait_until(page, f"parseFloat(getComputedStyle(document.querySelector('{row2} > .row-head .row-actions')).opacity) >= 0.8")
    st_unread = focus_styles(row2)
    assert "is-unread" in st_unread["cls"] and "is-stale" not in st_unread["cls"] and "read-focus" in st_unread["cls"]
    assert st_unread["actionsOpacity"] >= 0.8 and st_unread["btnHit"], st_unread

    # 三种状态的胶囊条色与段号色均互相区分，且已读焦点绝非强调蓝
    assert len({st_unread["barBg"], st_stale["barBg"], st_read["barBg"]}) == 3, (st_unread, st_stale, st_read)
    assert len({st_unread["pidColor"], st_stale["pidColor"], st_read["pidColor"]}) == 3, (st_unread, st_stale, st_read)
    assert st_read["barBg"] != st_unread["barBg"] and st_read["pidColor"] != st_unread["pidColor"]

    # 3b. 非焦点段悬停在正文上浮现圆角淡底，悬停在旁注卡上不误染父段
    call(url, "annotations", {"para_id": "intro-01", "lang": "zh", "text": "旁注悬停隔离检查"}, "POST")
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{row1} .notes .note")
    page.hover(f"{row1} .cell.zh")
    assert page.evaluate(f"getComputedStyle(document.querySelector('{row1}'), '::after').content") != "none"
    page.hover(f"{row1} .notes .note")
    assert page.evaluate(f"getComputedStyle(document.querySelector('{row1}'), '::after').content") == "none"
    page.click(f"{row2} .cell")
    page.mouse.move(10, 10)

    # 4. 手机模式（390x844）：轻点段落（同时拥有 .read-focus 和 .p-selected）无双层叠加、无横向溢出、不被裁切
    phone = phone_like(browser, ctx)
    tap_row(phone, "intro-02")
    mob = phone.evaluate(f"""() => {{
        const body = document.querySelector('{W1} .win-body');
        const row = document.querySelector('{row2}');
        const br = body.getBoundingClientRect();
        const rr = row.getBoundingClientRect();
        const cs = getComputedStyle(row);
        const surf = getComputedStyle(row, '::after');
        const bar = getComputedStyle(row, '::before');
        return {{
            cls: row.className,
            rowBg: cs.backgroundColor,
            rowShadow: cs.boxShadow,
            docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            bodyOverflow: body.scrollWidth - body.clientWidth,
            surfaceLeft: rr.left + parseFloat(surf.left) - br.left,
            barLeft: rr.left + parseFloat(bar.left) - br.left,
            surfaceRadius: parseFloat(surf.borderRadius),
        }};
    }}""")
    assert "p-selected" in mob["cls"] and "read-focus" in mob["cls"], mob
    assert mob["rowBg"] == "rgba(0, 0, 0, 0)" and mob["rowShadow"] == "none", "不叠加双层背景与阴影"
    assert mob["docOverflow"] <= 0 and mob["bodyOverflow"] <= 0, mob
    assert mob["surfaceLeft"] >= 0 and mob["barLeft"] >= 2 and mob["surfaceRadius"] >= 10, mob
    phone.context.close()

    # 5. 360 px 桌面窄窗：焦点段胶囊条与圆角纸面层不被左缘裁切、无横向溢出
    page.evaluate("for (const [id, w] of Object.entries(Tiling.state.windows)) if (w.app !== 'doc') Tiling.run('close', null, id)")
    page.evaluate("Tiling.open({app: 'help', state: {}})")
    page.wait_for_selector(".help-pane")
    sp = page.locator(".split.h").first.bounding_box()
    page.mouse.move(sp["x"] + sp["width"] / 2, sp["y"] + sp["height"] / 2)
    page.mouse.down()
    page.mouse.move(374, sp["y"] + sp["height"] / 2, steps=6)
    page.mouse.up()
    page.wait_for_timeout(250)
    narrow = page.evaluate(f"""() => {{
        const body = document.querySelector('{W1} .win-body');
        const row = document.querySelector('{row2}');
        const br = body.getBoundingClientRect();
        const rr = row.getBoundingClientRect();
        const surfaceLeft = rr.left + parseFloat(getComputedStyle(row, '::after').left) - br.left;
        const barLeft = rr.left + parseFloat(getComputedStyle(row, '::before').left) - br.left;
        return {{
            winWidth: body.clientWidth,
            overflow: body.scrollWidth - body.clientWidth,
            surfaceLeft,
            barLeft,
        }};
    }}""")
    assert narrow["winWidth"] <= 400 and narrow["overflow"] <= 0, narrow
    assert narrow["surfaceLeft"] >= 0 and narrow["barLeft"] >= 2, narrow

    assert not errors, errors
    ctx.close()
