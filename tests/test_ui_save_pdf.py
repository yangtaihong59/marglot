# SPDX-License-Identifier: MPL-2.0

"""浏览器端：保存源码与自动编译后，阅读窗口和 PDF 窗口各自保留阅读位置。用 demo 长稿副本，编译时用 pdflatex。"""

from __future__ import annotations

import json
import shutil
from contextlib import contextmanager

import pytest

from marglot.server import create_app

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, tbl, wait_until  # noqa: E402
from test_pdf_view import build_demo  # noqa: E402
from test_ui_apps import open_app  # noqa: E402

needs_pdflatex = pytest.mark.skipif(not shutil.which("pdflatex"), reason="需要 pdflatex 编译 demo 稿件")

W1 = ".win[data-id=w1]"
ROOT = f"{W1} .doc-root"
PDF = ".win:has(.pdf-app)"
BUILD = ["pdflatex", "-synctex=1", "-interaction=nonstopmode", "-output-directory=build", "main.tex"]


def serve_demo(demo_cfg, tmp_path, declare: bool):
    ms = demo_cfg.papers[0].manuscript
    with (ms / "zh/sections/intro.tex").open("a", encoding="utf-8") as f:
        for i in range(24):
            f.write(f"%%¶ fill-{i:02d}\n这是用来测试保存位置的第 {i} 段。\n")
    if declare:
        build_demo(ms, filler=24)
        (ms.parent / "paper-review.toml").write_text(
            '[[docs]]\nid = "main"\nroot = "manuscript-ieee"\nzh = "zh/main.tex"\nen = "main.tex"\n'
            f"build = {{ en = {json.dumps(BUILD)} }}\n", encoding="utf-8")
    else:
        with (ms / "sections/intro.tex").open("a", encoding="utf-8") as f:
            for i in range(24):
                f.write(f"%%¶ fill-{i:02d}\n" + "A paragraph with an inline formula $x_k$. " * 6 + "\n")
    table = tbl(**{"block-edit": {"compile_delay": 0.5}})
    return serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=table))


@contextmanager
def open_demo(browser, demo_cfg, tmp_path, declare=False):
    server, thread, url = serve_demo(demo_cfg, tmp_path, declare)
    try:
        with browser.new_context(viewport={"width": 1600, "height": 960}) as ctx:
            single_doc_layout(ctx, "demo")
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + "?paper=demo", wait_until="networkidle")
            page.wait_for_selector(f"{W1} .row")
            page.click(f"{W1} .win-tools [data-view=en]")
            yield page
            assert not errors
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def position(page, pid):
    """取阅读窗口内实际可见的段落及相对坐标，略过边缘不足 1 px 的残行。"""
    return page.evaluate("""pid => {
        const {scroller, rowEls, rowElOf} = Tiling.env.instance('w1').win;
        const box = scroller.getBoundingClientRect();
        const first = rowEls().find(el => el.getBoundingClientRect().bottom > box.top + 1);
        const r = rowElOf(pid).getBoundingClientRect();
        return {first: first.dataset.pid, y: first.getBoundingClientRect().top - box.top,
                editY: r.top - box.top, visible: r.bottom > box.top && r.top < box.bottom};
    }""", pid)


def check_position(page, pid, before):
    after = position(page, pid)
    assert after["first"] == before["first"], (before, after)
    assert abs(after["y"] - before["y"]) < 4
    assert after["visible"] and abs(after["editY"] - before["editY"]) < 4


def prepare_edit(page, pid, word, mode="middle"):
    row = page.locator(f"{ROOT} > .row[data-pid='{pid}']")
    if mode == "dual":
        page.click(f"{W1} .win-tools [data-view=dual]")
    if mode == "preamble":
        page.click(f"{ROOT} .preamble-box summary")
        page.locator(".pre-edit").first.click()
    else:
        row.evaluate("el => el.scrollIntoView({block: 'center'})")
        row.hover()
        row.locator(".act-source").click()
    page.locator(".bedit .cm-content").click()
    page.keyboard.press("Control+Home")
    page.keyboard.type("% Saved here\n" if mode == "preamble" else word + " ")
    if mode == "preamble":
        page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    else:
        page.locator(".bedit-preview").get_by_text(word, exact=False).first.wait_for()
    # 编辑器展开后把段首放在指定位置；导言保留焦点，滚到正文中部再保存。
    row.evaluate("""(el, top) => {
        const box = el.closest('.win-body');
        box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top
                         - (top ? -12 : box.clientHeight * 0.35);
    }""", mode == "top")
    page.evaluate("""() => {
        window.renders = 0;
        Tiling.env.on('doc', e => { if (e.id === 'w1' && e.kind === 'render') window.renders++; });
    }""")


def pdf_position(page):
    return page.locator(f"{PDF} .pdf-scroll").evaluate("""el => {
        const n = el.closest('.win').querySelector('.pdf-page').value;
        const page = el.querySelector('.page[data-page-number="' + n + '"]');
        return [n, el.getBoundingClientRect().top - page.getBoundingClientRect().top];
    }""")


@needs_pdflatex
@pytest.mark.parametrize("sync", [False, True])
def test_save_recompiles_and_pdf_window_reloads_in_place(browser, demo_cfg, tmp_path, sync):
    with open_demo(browser, demo_cfg, tmp_path, declare=True) as page:
        open_app(page, "PDF")
        page.wait_for_selector(f"{PDF} .pdfViewer .page .textLayer span", timeout=30000)
        if not sync:
            page.click(f"{PDF} .pdf-sync")
            page.fill(f"{PDF} .pdf-page", "2")
            page.keyboard.press("Enter")
            wait_until(page, f"document.querySelector('{PDF} .pdf-scroll').scrollTop > 100")
            page.evaluate(f"document.querySelector('{PDF} .pdf-scroll').scrollTop += 140")
        paras = page.evaluate("async () => (await (await fetch('api/papers/demo/pdf/en/sync')).json()).paras")
        pid = next(k for k, v in paras.items() if v[0] == 2 and k.startswith("fill-"))
        prepare_edit(page, pid, "Zanzibarium", "top" if sync else "middle")
        page.wait_for_timeout(1000)  # 等同步滚动的平滑动画落地
        before = position(page, pid)
        number, offset = pdf_position(page)
        assert before["visible"] and number == "2" and offset > 10
        page.keyboard.press("Control+s")
        wait_until(page, f"window.renders === 1 && document.querySelector('{PDF} .pdf-build')?.textContent === '编译中…'")
        check_position(page, pid, before)
        wait_until(page, f"window.renders === 2 && document.querySelector('{PDF} .pdf-build')?.textContent === '已更新'", tries=300)
        wait_until(page, f"[...document.querySelectorAll('{PDF} .textLayer span')].some((s) => s.textContent.includes('Zanzibarium'))")
        page.wait_for_timeout(400)  # 覆盖两向同步的防抖窗口
        check_position(page, pid, before)
        new_number, new_offset = pdf_position(page)
        assert new_number == number and abs(new_offset - offset) < 5
        assert "PDF 已更新" in page.inner_text("#toast") or page.locator("#toast").is_hidden()


@pytest.mark.parametrize("mode", ["top", "middle", "dual", "preamble"])
def test_save_without_build_keeps_position(browser, demo_cfg, tmp_path, mode):
    with open_demo(browser, demo_cfg, tmp_path) as page:
        pid = "fill-12"
        prepare_edit(page, pid, "SavedHere", mode)
        page.wait_for_timeout(150)
        before = position(page, pid)
        assert before["visible"] and (before["first"] == pid) == (mode == "top"), before
        page.keyboard.press("Control+s")
        wait_until(page, "window.renders === 1")
        if mode == "preamble":
            page.locator(".pre-src").filter(has_text="Saved here").first.wait_for()
        else:
            page.locator(f"{ROOT} > .row[data-pid='{pid}'] .cells").get_by_text("SavedHere", exact=False).first.wait_for()
        check_position(page, pid, before)
        if mode == "middle":
            wait_until(page, "document.querySelector('#toast').textContent.includes('未声明编译命令，PDF 不会自动更新')", tries=60)
            assert "paper-review.toml" in page.inner_text("#toast") and "build" in page.inner_text("#toast")
            check_position(page, pid, before)


def test_overlapping_reloads_and_late_layout(browser, demo_cfg, tmp_path):
    """阻塞首次请求，让后发重载先完成。之后段间内容增高应优先对齐编辑段，用户滚动后停止校正。"""
    with open_demo(browser, demo_cfg, tmp_path) as page:
        pid = "fill-12"
        prepare_edit(page, pid, "SavedHere")
        before = position(page, pid)
        requests = []
        def hold(route):
            requests.append(route)
            page.evaluate("window.pending = true")

        page.route("**/api/papers/demo/document*", hold, times=1)
        page.keyboard.press("Control+s")
        wait_until(page, "window.pending")
        check_position(page, pid, before)
        page.evaluate("Tiling.env.reloadDoc('demo', 'main')")
        wait_until(page, "window.renders === 1")
        requests[0].continue_()
        check_position(page, pid, before)
        # 模拟图片在视口顶部段落与编辑段之间占到高度，禁用浏览器自身的滚动锚定。
        row = page.locator(f"{ROOT} > .row[data-pid='{pid}']")
        row.evaluate("""el => {
            el.closest('.win-body').style.overflowAnchor = 'none';
            el.previousElementSibling.style.paddingBottom = '90px';
        }""")
        page.wait_for_timeout(150)
        assert abs(position(page, pid)["editY"] - before["editY"]) < 4
        row.hover()
        top = row.bounding_box()["y"]
        page.mouse.wheel(0, 140)
        wait_until(page, f"Tiling.env.instance('w1').win.rowElOf('{pid}').getBoundingClientRect().top < {top - 100}")
        row.evaluate("el => el.previousElementSibling.style.paddingBottom = '150px'")
        page.wait_for_timeout(150)
        assert row.bounding_box()["y"] == pytest.approx(top - 140 + 60, abs=4)
        assert page.evaluate("window.renders") == 1
