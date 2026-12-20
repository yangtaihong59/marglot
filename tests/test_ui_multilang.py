"""多语言阅读视图（浏览器）：三语稿的单栏 / 并排选择、旧本地存储值转换、中英稿件的界面不变。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import serve, single_doc_layout, tbl, wait_until
from marglot import config as configmod
from marglot.server import create_app

TRI = Path(__file__).parent / "fixtures" / "trilingual-repo"


@pytest.fixture(scope="module")
def tri_url(tmp_path_factory):
    base = tmp_path_factory.mktemp("tri-ui")
    repo = base / "tri-repo"
    shutil.copytree(TRI, repo)
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-qm", "demo"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    config = base / "config.toml"
    config.write_text(f'repo = "{repo}"\n[[papers]]\nid = "tri"\nname = "三语示例"\ndir = "2026-tri-paper"\n'
                      'manuscript = "manuscript"\n', encoding="utf-8")
    cfg = configmod.load(config)
    app = create_app(cfg, "tri", base / "state", plugin_table=tbl())
    server, thread, url = serve(app)
    yield url
    server.should_exit = True
    thread.join(timeout=10)


def open_tri(browser, url, *, prefs=None, view=None):
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    single_doc_layout(ctx, "tri")
    if prefs is not None or view is not None:
        # 模拟旧版本留下的本地存储值（zh / both / en）
        init = []
        if prefs is not None:
            init.append(f"localStorage.setItem('paper-review:view', {json.dumps(json.dumps(prefs))});")
        if view is not None:
            init.append("const t = JSON.parse(localStorage.getItem('paper-review:tiling'));"
                        f"t.windows.w1.state.view = {json.dumps(view)};"
                        "localStorage.setItem('paper-review:tiling', JSON.stringify(t));")
        ctx.add_init_script("try { " + " ".join(init) + " } catch {}")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + "?paper=tri", wait_until="networkidle")
    page.wait_for_selector(".win[data-id=w1] .row")
    return ctx, page, errors


def visible_langs(page):
    return page.evaluate("""() => [...new Set([...document.querySelectorAll('.win[data-id=w1] .row:not(.heading) .cell')]
        .filter(c => c.offsetParent && !c.classList.contains('alt'))
        .map(c => ['zh', 'en', 'es'].find(l => c.classList.contains(l))))]""")


def test_single_pane_es(browser, tri_url):
    ctx, page, errors = open_tri(browser, tri_url)
    try:
        # 并排视图下分段按钮收成“单 | 双”（语言由下拉框选）；上一个用例留下的偏好可能是并排，先回单栏。
        if page.locator(".win[data-id=w1] button.v-single").is_visible():
            page.click(".win[data-id=w1] button.v-single")
        page.click(".win[data-id=w1] button[data-view=es]")
        wait_until(page, "document.querySelector('.win[data-id=w1] .doc-root').classList.contains('sv-es')")
        assert visible_langs(page) == ["es"]
        root = page.locator(".win[data-id=w1] .doc-root")
        assert "view-single" in root.get_attribute("class")
        assert page.locator(".win[data-id=w1] .cell.es", has_text="El mismo párrafo").count() == 1
        # 西语稿缺 intro-02：折叠条按“<语言名>缺 n 段”提示，且不出现中文/英文栏
        assert page.locator(".win[data-id=w1] .fold-bar[data-miss=es]").count() >= 1
        assert "缺" in page.locator(".win[data-id=w1] .fold-bar[data-miss=es]").first.inner_text()
        # 缺段的行只以隐藏的备选格（.alt）带出别的语言，正文格里没有中文
        assert page.locator(".win[data-id=w1] .cell.zh:not(.alt)").count() == 0
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("pair", [("en", "es"), ("zh", "es")])
def test_pair_panes(browser, tri_url, pair):
    ctx, page, errors = open_tri(browser, tri_url)
    try:
        page.click(".win[data-id=w1] button[data-view=dual]")
        page.wait_for_selector(".win[data-id=w1] .view-pair:not([hidden])")
        page.select_option(".win[data-id=w1] select[data-pair='0']", pair[0])
        page.select_option(".win[data-id=w1] select[data-pair='1']", pair[1])
        wait_until(page, f"document.querySelector('.win[data-id=w1] .doc-root').classList.contains('sv-{pair[1]}')")
        assert visible_langs(page) == list(pair)
        assert page.locator(".win[data-id=w1] .doc-root").get_attribute("class").count("view-dual") == 1
        box = page.evaluate("""() => { const c = [...document.querySelectorAll('.win[data-id=w1] .row:not(.heading) .cells')][0];
            const k = [...c.children].map(e => e.getBoundingClientRect()); return [k[0].left, k[1].left]; }""")
        assert box[0] < box[1]                 # 左右两栏
        saved = page.evaluate("Tiling.env.focusedDoc().inst.win.view")
        assert saved == "|".join(pair)         # 序列化：非默认前两种语言的并排写 a|b
        # 同一件事只有一个控件：并排时语言按钮收起（只剩“单 | 双”），下拉框负责选左右语言；并排下不再出现“点击展开”折叠条
        shown = page.evaluate("[...document.querySelectorAll('.win[data-id=w1] .seg button')].filter(b => b.offsetParent).map(b => b.textContent.trim())")
        assert shown == ["单", "双"]
        assert page.locator(".win[data-id=w1] .fold-bar").first.is_visible() is False
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("old,expect", [("zh", "zh"), ("en", "en"), ("both", "dual")])
def test_old_local_storage_values_convert(browser, tri_url, old, expect):
    ctx, page, errors = open_tri(browser, tri_url, view=old)
    try:
        assert page.evaluate("Tiling.env.focusedDoc().inst.win.view") == expect
        mode = "pair" if expect == "dual" else "single"
        assert page.evaluate("Tiling.env.focusedDoc().inst.win.viewState.mode") == mode
        assert errors == []
    finally:
        ctx.close()


def test_old_pref_value_applies_to_new_window(browser, tri_url):
    ctx, page, errors = open_tri(browser, tri_url, prefs="en")
    try:
        state = page.evaluate("Tiling.env.focusedDoc().inst.win.viewState")
        assert state["mode"] == "single" and state["langs"] == ["en"]
        assert errors == []
    finally:
        ctx.close()


def test_two_language_manuscript_keeps_legacy_ui(browser, live_url):
    """中英稿件（示例）：中/双/英三键、view-dual 根类和双栏输出与旧版一致。"""
    from test_ui_shell import open_shell

    ctx, page, errors = open_shell(browser, live_url)
    try:
        labels = page.eval_on_selector_all(".win[data-id=w1] .seg button[data-view]",
                                           "bs => bs.map(b => [b.dataset.view, b.textContent.trim()])")
        assert labels == [["zh", "中"], ["dual", "双"], ["en", "英"]]
        assert page.locator(".win[data-id=w1] .view-pair").count() == 0
        cls = page.locator(".win[data-id=w1] .doc-root").get_attribute("class")
        assert "view-dual" in cls and "scoped" not in cls
        row = page.locator(".win[data-id=w1] .row:not(.heading) .cells").first
        assert row.locator(".cell.zh").count() == 1 and row.locator(".cell.en").count() == 1
        page.click(".win[data-id=w1] button[data-view=en]")
        wait_until(page, "document.querySelector('.win[data-id=w1] .doc-root').classList.contains('view-en')")
        assert page.get_attribute(".win[data-id=w1] button[data-view=en]", "aria-pressed") == "true"
        assert errors == []
    finally:
        ctx.close()
