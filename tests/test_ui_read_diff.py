"""浏览器端：“读后有改动”可点。标为已读时记下稿件版本；段落改动后徽标变成按钮，点开显示“标为已读时 → 现在”的差异；
读时版本找不到（旧记录、当时有未提交改动）时改用读之前最近一版并明确说明。用 demo 稿件，不读真实稿件。"""

from __future__ import annotations

import json
import subprocess
import urllib.request

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
from conftest import tbl  # noqa: E402
from test_ui_pdf_view import wait_until  # noqa: E402
from test_ui_plugins import serve  # noqa: E402

from marglot.server import create_app  # noqa: E402

OLD = "审阅者把中文稿与英文稿并排阅读。"
NEW = "审阅者把中文稿与英文稿并排逐段阅读。"


def call(url: str, path: str, body: dict | None = None, method: str = "GET") -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + "api/papers/demo/" + path, data=data, method=method,
                                 headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


@pytest.fixture
def demo(demo_cfg, tmp_path):
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    yield demo_cfg, url
    server.should_exit = True
    thread.join(timeout=10)


def test_read_then_edit_shows_diff_since_read(demo, browser):
    cfg, url = demo
    repo = cfg.repo
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + "?paper=demo", wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    row = '#doc .row[data-pid="intro-01"]'
    page.hover(row + " .row-head")
    page.click(row + " .act-read")
    wait_until(page, f"document.querySelector('{row}').classList.contains('is-read')")
    mark = call(url, "reads")["reads"]["intro-01"]
    assert mark["commit_sha"] == head, "稿件干净时记下 HEAD"
    assert not page.is_visible(row + " .read-mark")

    # 改这一段：徽标“读后有改动”成为可点的按钮，点开是读时 → 现在的差异
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW), encoding="utf-8")
    page.reload(wait_until="networkidle")
    page.wait_for_selector(row + " .act-readdiff:not([hidden])")
    badge = page.locator(row + " .act-readdiff")
    assert badge.inner_text() == "读后有改动 · 本轮"
    assert badge.evaluate("(b) => b.tagName") == "BUTTON" and "点击查看" in badge.get_attribute("aria-label")
    badge.click()
    page.wait_for_selector(row + " .para-diff .nd-head")
    assert "标为已读时" in page.inner_text(row + " .para-diff .nd-head")
    assert "逐段" in page.inner_text(row + " .para-diff .diff ins")
    assert badge.get_attribute("aria-expanded") == "true"
    badge.click()
    assert not page.is_visible(row + " .para-diff") and badge.get_attribute("aria-expanded") == "false"
    assert not errors, errors

    # 读时版本找不到（指纹对不上任何版本）：改用读之前最近一版，并说明
    call(url, "reads", {"para_id": "intro-01", "read": True, "zh_sha": "deadbeef", "en_sha": None}, "PUT")
    snap = call(url, "reads")["reads"]["intro-01"]["commit_sha"]
    assert snap and snap != head, "稿件有未提交改动时记下工作区快照"
    got = call(url, "read-base?para=intro-01")
    assert got["exact"] is False and got["base"] == snap and got["base_time"]
    page.reload(wait_until="networkidle")
    page.wait_for_selector(row + " .act-readdiff:not([hidden])")
    page.click(row + " .act-readdiff")
    page.wait_for_selector(row + " .para-diff .nd-head")
    assert "找不到标为已读时" in page.inner_text(row + " .para-diff .nd-head")
    ctx.close()


def test_earlier_round_read_diff_entry_and_mobile_pbar(demo, browser):
    """B 类（之前轮次改过、相对当前对比基准无改动，但相对读时有改动）与 A 类（本轮改过）同页对比：
    - 徽标区分“读后有改动 · 本轮”与“读后有改动 · 之前轮次”；
    - B 类段头“对比”按钮点开读后差异框（含新词）；
    - 勾选“改动段落显示对比”展开 B 类读后差异框，取消勾选收起（手动点开的不收）；
    - 手机底栏 #pbar-diff 对 B 类段可见并可切换读后差异框。"""
    cfg, url = demo
    repo = cfg.repo
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"

    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + "?paper=demo", wait_until="networkidle")
    page.wait_for_selector("#doc .row")

    # 1. 把 intro-01 与 intro-04 都标为已读（记下初始提交 HEAD）。
    for pid in ("intro-01", "intro-04"):
        sel = f'#doc .row[data-pid="{pid}"]'
        page.hover(sel + " .row-head")
        page.click(sel + " .act-read")
        wait_until(page, f"document.querySelector('{sel}').classList.contains('is-read')")

    # 2. 改 intro-01 并提交，把对比基准设到改动后的提交 → intro-01 成为 B 类（相对基准无改动，但相对读时有改动）。
    tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW), encoding="utf-8")
    for args in (["add", "-A"],
                 ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-qm", "edit intro-01"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    after_b = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    # 3. 在工作区改 intro-04（不提交）→ intro-04 成为 A 类（相对基准有改动，且相对读时也有改动）。
    tex.write_text(tex.read_text(encoding="utf-8").replace("稳定的编号", "稳定的段落编号"), encoding="utf-8")

    page.goto(f"{url}?paper=demo&base={after_b}", wait_until="networkidle")
    row_b = '#doc .row[data-pid="intro-01"]'
    row_a = '#doc .row[data-pid="intro-04"]'
    page.wait_for_selector(row_b + " .act-readdiff:not([hidden])")
    page.wait_for_selector(row_a + " .act-readdiff:not([hidden])")

    # 徽标区分本轮与之前轮次，title/aria-label 写清楚点开看什么
    badge_b = page.locator(row_b + " .act-readdiff")
    badge_a = page.locator(row_a + " .act-readdiff")
    assert badge_b.inner_text() == "读后有改动 · 之前轮次"
    assert badge_a.inner_text() == "读后有改动 · 本轮"
    assert "之前轮次" in badge_b.get_attribute("aria-label") and "标为已读时" in badge_b.get_attribute("aria-label")
    assert "本轮" in badge_a.get_attribute("aria-label") and "标为已读时" in badge_a.get_attribute("aria-label")

    # B 类段落“对比”按钮存在，点开是读后差异框，框里含新词
    btn_b = page.locator(row_b + " .act-diff")
    assert btn_b.count() == 1
    page.hover(row_b + " .row-head")
    btn_b.click()
    page.wait_for_selector(row_b + " .para-diff .nd-head")
    assert "标为已读时" in page.inner_text(row_b + " .para-diff .nd-head")
    assert "逐段" in page.inner_text(row_b + " .para-diff .diff ins")
    assert btn_b.get_attribute("aria-pressed") == "true"
    assert badge_b.get_attribute("aria-expanded") == "true"
    btn_b.click()
    assert not page.is_visible(row_b + " .para-diff")
    assert btn_b.get_attribute("aria-pressed") == "false"

    # 勾选“改动段落显示对比”：B 类段展开读后差异框；取消勾选收起；手动点开的不收
    page.click("#settings-btn")
    page.check("#f-diff")
    page.wait_for_selector(row_b + " .para-diff:not([hidden]) .nd-head")
    assert "逐段" in page.inner_text(row_b + " .para-diff .diff ins")
    assert "view-diff" in page.get_attribute(row_a, "class")
    page.uncheck("#f-diff")
    assert not page.is_visible(row_b + " .para-diff")
    assert "view-diff" not in page.get_attribute(row_a, "class")
    page.click("#settings-btn")
    page.wait_for_selector("#settings-panel", state="hidden")

    # 手动点开 B 类段后再勾选并取消“改动段落显示对比”，手动点开的不收起
    page.hover(row_b + " .row-head")
    btn_b.click()
    page.wait_for_selector(row_b + " .para-diff:not([hidden])")
    page.click("#settings-btn")
    page.check("#f-diff")
    page.uncheck("#f-diff")
    assert page.is_visible(row_b + " .para-diff")
    assert not errors, errors
    ctx.close()

    # 手机底栏 #pbar-diff 对 B 类段可见，并能展开读后差异框
    mctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    mpage = mctx.new_page()
    merrors: list[str] = []
    mpage.on("pageerror", lambda e: merrors.append(str(e)))
    mpage.goto(f"{url}?paper=demo&base={after_b}", wait_until="networkidle")
    mpage.wait_for_selector(row_b)
    box = mpage.locator(row_b + " .cell.zh .content").first.bounding_box()
    mpage.touchscreen.tap(box["x"] + 30, box["y"] + 12)
    mpage.wait_for_selector("#pbar:not([hidden])")
    assert mpage.is_visible("#pbar-diff")
    mpage.click("#pbar-diff")
    mpage.wait_for_selector(row_b + " .para-diff .nd-head")
    assert "逐段" in mpage.inner_text(row_b + " .para-diff .diff ins")
    assert mpage.get_attribute("#pbar-diff", "aria-pressed") == "true"
    mpage.click("#pbar-diff")
    assert not mpage.is_visible(row_b + " .para-diff")
    assert mpage.get_attribute("#pbar-diff", "aria-pressed") == "false"
    assert not merrors, merrors
    mctx.close()


def test_read_diff_without_diff_view_plugin(demo_cfg, tmp_path, browser):
    """关掉 diff-view（无 paraDiff 服务）时，“读后有改动”徽标保持不可点的 span，无对比按钮。"""
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl(["diff-view"])))
    try:
        ctx = browser.new_context(viewport={"width": 1400, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + "?paper=demo", wait_until="networkidle")
        row = '#doc .row[data-pid="intro-01"]'
        page.hover(row + " .row-head")
        page.click(row + " .act-read")
        wait_until(page, f"document.querySelector('{row}').classList.contains('is-read')")

        tex = demo_cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
        tex.write_text(tex.read_text(encoding="utf-8").replace(OLD, NEW), encoding="utf-8")
        page.reload(wait_until="networkidle")
        page.wait_for_selector(row + " .read-mark:not([hidden])")
        badge = page.locator(row + " .read-mark")
        assert badge.inner_text() == "读后有改动"
        assert badge.evaluate("(b) => b.tagName") == "SPAN"
        assert page.locator(row + " .act-diff").count() == 0
        assert page.locator("#pbar-diff").count() == 0
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
