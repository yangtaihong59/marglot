"""lang-sync 的页面：N 语状态徽标、“对齐这一段”、“以 X 为准”（三语虚构稿，临时副本）。"""

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, tbl, wait_until  # noqa: E402
from test_lang_sync_plugin import INTRO, edit, make_tri, sync  # noqa: E402

from marglot.server import create_app  # noqa: E402

ROW = '.win[data-id=w1] .doc-root > .row[data-pid="{}"]'


@pytest.fixture
def live(tmp_path, capsys):
    cfg, root, config = make_tri(tmp_path)
    assert sync(config, "align", "--all", "--by", "测试") in (0, 1)
    capsys.readouterr()
    app = create_app(cfg, "tri", tmp_path / "state", plugin_table=tbl())
    server, thread, url = serve(app)
    try:
        yield url, root
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def open_page(browser, url):
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    single_doc_layout(ctx, "tri")
    page = ctx.new_page()
    page.goto(url + "?paper=tri", wait_until="networkidle")
    page.wait_for_selector(".win[data-id=w1] .row")
    return ctx, page


def badge(page, pid):
    el = page.query_selector(ROW.format(pid) + " .badge.sync")
    return el.inner_text().strip() if el else ""


def same(text, head, *langs):
    """徽标文字 = head + 语言名列表（顺序不限；语言名取自画像：zh 中文、en 英文、es 西班牙文）。"""
    langs = [{"zh": "中文", "en": "英文", "es": "西班牙文"}[x] for x in langs]
    if not text.startswith(head):
        return False
    return sorted(text[len(head):].split("、")) == sorted(langs)


def click_action(page, pid, selector):
    page.hover(ROW.format(pid))
    page.click(ROW.format(pid) + " " + selector)


def test_badges_for_ahead_diverged_missing_and_align_clears(live, browser):
    url, root = live
    edit(root, "zh", "地位对等", "地位完全对等")
    ctx, page = open_page(browser, url)
    try:
        assert badge(page, "intro-02") == "缺此段（西班牙文）"
        assert badge(page, "intro-00") == "已同步"
        assert same(badge(page, "intro-01"), "待跟进 ", "en", "es")
        assert page.query_selector(ROW.format("intro-01") + " .act-prefer") is None  # 非分歧段没有“以 X 为准”
        click_action(page, "intro-01", ".act-align")
        wait_until(page, f"document.querySelector('{ROW.format('intro-01')} .badge.sync').innerText.trim() === '已同步'")
        assert page.query_selector(ROW.format("intro-01") + " .badge.warn") is None
    finally:
        ctx.close()


def test_diverged_prefer_button_marks_other_language(live, browser):
    url, root = live
    edit(root, "zh", "地位对等", "地位完全对等")
    edit(root, "en", "an equal", "an equal peer")
    ctx, page = open_page(browser, url)
    try:
        assert same(badge(page, "intro-01"), "分歧：", "zh", "en")
        btn = page.query_selector(ROW.format("intro-01") + ' .act-prefer[data-lang="zh"]')
        assert btn and btn.get_attribute("aria-label")
        click_action(page, "intro-01", '.act-prefer[data-lang="zh"]')
        wait_until(page, f"document.querySelector('{ROW.format('intro-01')} .badge.sync').innerText.trim().startsWith('待跟进')")
    finally:
        ctx.close()
    assert "地位完全对等" in (root / "langs" / "zh" / INTRO).read_text(encoding="utf-8")
    assert "an equal peer" in (root / "langs" / "en" / INTRO).read_text(encoding="utf-8")
