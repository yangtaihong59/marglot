# SPDX-License-Identifier: MPL-2.0

"""浏览器端：按块编辑保存后自动重编 PDF，已打开的 PDF 窗口自动换上新版并保留页码；未声明 build 时提示一次。
保存只编被改动的一侧；用 demo 稿件（pdflatex 现编译，英文稿撑到多页）。"""

from __future__ import annotations

import json
import shutil

import pytest

from marglot.server import create_app

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, tbl, wait_until  # noqa: E402
from test_pdf_view import build_demo  # noqa: E402
from test_ui_apps import open_app  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("pdflatex"), reason="需要 pdflatex 编译 demo 稿件")

W1 = ".win[data-id=w1]"
ROOT = f"{W1} .doc-root"
PDF = ".win:has(.pdf-app)"
BUILD = ["pdflatex", "-synctex=1", "-interaction=nonstopmode", "-output-directory=build", "main.tex"]


def serve_demo(demo_cfg, tmp_path, declare: bool):
    ms = demo_cfg.papers[0].manuscript
    build_demo(ms, filler=12)
    if declare:
        (ms.parent / "paper-review.toml").write_text(
            '[[docs]]\nid = "main"\nroot = "manuscript-ieee"\nzh = "zh/main.tex"\nen = "main.tex"\n'
            f"build = {{ en = {json.dumps(BUILD)} }}\n", encoding="utf-8")
    table = tbl(**{"block-edit": {"compile_delay": 0.5}})
    return serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=table))


def open_demo(browser, url):
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + "?paper=demo", wait_until="networkidle")
    page.wait_for_selector(f"{W1} .row")
    page.click(f"{W1} .win-tools [data-view=en]")
    return ctx, page, errors


def edit_block(page, pid: str, word: str) -> None:
    row = page.locator(f"{ROOT} > .row[data-pid='{pid}']")
    row.scroll_into_view_if_needed()
    row.hover()
    row.locator(".act-source").click()
    page.wait_for_selector(f"{ROOT} .bedit .cm-content")
    page.locator(".bedit .cm-content").first.click()
    page.keyboard.press("Control+Home")
    page.keyboard.type(word + " ")
    page.keyboard.press("Control+s")
    wait_until(page, f"!document.querySelector('{ROOT} .bedit')")


def test_save_recompiles_and_pdf_window_reloads_in_place(browser, demo_cfg, tmp_path):
    server, thread, url = serve_demo(demo_cfg, tmp_path, declare=True)
    try:
        ctx, page, errors = open_demo(browser, url)
        open_app(page, "PDF")
        page.wait_for_selector(f"{PDF} .pdfViewer .page .textLayer span", timeout=30000)
        page.click(f"{PDF} .pdf-sync")  # 关掉同步滚动，单看换新版后阅读位置是否保留
        paras = page.evaluate("async () => (await (await fetch('api/papers/demo/pdf/en/sync')).json()).paras")
        pid = next(k for k, v in paras.items() if v[0] == 2 and k.startswith("fill-"))  # 第 2 页上的一段
        page.fill(f"{PDF} .pdf-page", "2")
        page.keyboard.press("Enter")
        wait_until(page, f"document.querySelector('{PDF} .pdf-scroll').scrollTop > 100")
        top = page.evaluate(f"document.querySelector('{PDF} .pdf-scroll').scrollTop")
        edit_block(page, pid, "Zanzibarium")
        wait_until(page, f"document.querySelector('{PDF} .pdf-build')?.textContent === '编译中…'", tries=100)
        wait_until(page, f"document.querySelector('{PDF} .pdf-build')?.textContent === '已更新'", tries=300)
        wait_until(page, f"[...document.querySelectorAll('{PDF} .textLayer span')].some((s) => s.textContent.includes('Zanzibarium'))", tries=100)
        assert page.input_value(f"{PDF} .pdf-page") == "2"  # 页码、滚动位置不动
        assert abs(page.evaluate(f"document.querySelector('{PDF} .pdf-scroll').scrollTop") - top) < 5
        assert "PDF 已更新" in page.inner_text("#toast") or page.locator("#toast").is_hidden()
        assert not errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_save_without_build_tells_once(browser, demo_cfg, tmp_path):
    server, thread, url = serve_demo(demo_cfg, tmp_path, declare=False)
    try:
        ctx, page, errors = open_demo(browser, url)
        edit_block(page, "intro-01", "Carefully,")
        wait_until(page, "document.querySelector('#toast').textContent.includes('未声明编译命令，PDF 不会自动更新')", tries=60)
        assert "paper-review.toml" in page.inner_text("#toast") and "build" in page.inner_text("#toast")
        assert not errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
