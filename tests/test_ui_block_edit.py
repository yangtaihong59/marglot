"""浏览器端：按块编辑（插件 block-edit，static/shell/ext/block-edit.js）。段头“源码”与 s 键在原位打开编辑器，
输入后预览刷新，Ctrl+S 只写回这一块并重新载入；打开后磁盘上被改过时显示冲突对比、可覆盖；文档顶部的导言默认折叠、
可按块编辑；文档重新载入后编辑器与草稿挂回原块（磁盘变了则进入冲突对比），离开页面前提示未保存草稿；
手机上经段落操作条打开、编辑器占满宽度且操作条收起。只用 tests/fixtures/demo-repo 的临时副本。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, tbl, wait_until  # noqa: E402

from marglot.server import create_app  # noqa: E402

ROOT = ".win[data-id=w1] .doc-root"
PHONE = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}


@pytest.fixture
def demo(demo_cfg, tmp_path):
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    server, thread, url = serve(app)
    yield url, demo_cfg.paper("demo").manuscript
    server.should_exit = True
    thread.join(timeout=10)


def open_doc(browser, url, **ctx_args):
    ctx = browser.new_context(**(ctx_args or {"viewport": {"width": 1400, "height": 900}}))
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + "?paper=demo", wait_until="networkidle")
    page.wait_for_selector(f"{ROOT} > .row[data-pid='intro-01']")
    return ctx, page, errors


def type_at_start(page, text):
    page.locator(".bedit .cm-content").first.click()
    page.keyboard.press("Control+Home")
    page.keyboard.type(text)


def test_edit_preview_save(browser, demo):
    url, root = demo
    ctx, page, errors = open_doc(browser, url)
    row = page.locator(f"{ROOT} > .row[data-pid='intro-01']")
    row.hover()
    row.locator(".act-source").click()
    page.wait_for_selector(f"{ROOT} .bedit .bedit-preview .content")
    assert "保存会直接写回原 .tex 文件" in page.locator(".bedit-note").inner_text()
    assert page.locator(".bedit-tabs button").all_inner_texts() == ["中文源码", "英文源码"]
    assert page.locator(".bedit-tabs button[aria-pressed=true]").inner_text() == "中文源码"  # 双栏默认中文
    page.locator(".bedit-tabs button[data-tab='1']").click()
    type_at_start(page, "Carefully, ")
    wait_until(page, "document.querySelector('.bedit-preview').textContent.includes('Carefully, Reviewers')")
    page.keyboard.press("Control+s")
    wait_until(page, f"!document.querySelector('{ROOT} .bedit') && document.querySelector(\"{ROOT} > .row[data-pid='intro-01'] .cell.en\")"
                     "?.textContent.includes('Carefully')")
    text = (root / "sections/intro.tex").read_text()
    assert "%%¶ intro-01 zh=d225ac1c\nCarefully, Reviewers read" in text
    assert "本轮修改" in page.locator(f"{ROOT} > .row[data-pid='intro-01'] .badges").inner_text()
    # s 键打开点击的那一块，Esc 关闭（没有改动时不询问）
    page.locator(f"{ROOT} > .row[data-pid='intro-04'] .cells").click()
    page.keyboard.press("s")
    page.wait_for_selector(f"{ROOT} > .row[data-pid='intro-04'] .bedit .cm-content")
    page.locator(".bedit .cm-content").first.click()
    page.keyboard.press("Escape")
    wait_until(page, f"!document.querySelector('{ROOT} .bedit')")
    assert not errors
    ctx.close()


def test_conflict(browser, demo):
    url, root = demo
    ctx, page, errors = open_doc(browser, url)
    row = page.locator(f"{ROOT} > .row[data-pid='intro-04']")
    row.hover()
    row.locator(".act-source").click()
    page.wait_for_selector(f"{ROOT} .bedit .cm-content")
    path = root / "zh/sections/intro.tex"
    path.write_text(path.read_text().replace("每一段都带一个稳定的编号", "代理改过这一段"))
    type_at_start(page, "我的")
    page.keyboard.press("Control+s")
    page.wait_for_selector(".bedit-conflict:not([hidden]) .bd-force")
    box = page.locator(".bedit-conflict").inner_text()
    assert "打开时 → 磁盘现在" in box and "打开时 → 你的修改" in box and "代理改过这一段" in box
    assert "代理改过这一段" in path.read_text()  # 没有保存
    page.once("dialog", lambda d: d.accept())
    page.locator(".bd-force").click()
    wait_until(page, f"!document.querySelector('{ROOT} .bedit')")
    assert "我的" in path.read_text() and "代理改过这一段" not in path.read_text()
    assert not errors
    ctx.close()


def test_preamble_box(browser, demo):
    url, root = demo
    ctx, page, errors = open_doc(browser, url)
    box = page.locator(f"{ROOT} > .preamble-box")
    assert box.count() == 1 and box.get_attribute("open") is None
    box.locator("summary").click()
    page.wait_for_selector(f"{ROOT} .pre-unit .pre-edit")
    assert page.locator(f"{ROOT} .pre-langs button").all_inner_texts() == ["中文稿", "英文稿"]
    page.locator(f"{ROOT} .pre-langs button[data-lang=en]").click()
    page.locator(f"{ROOT} .pre-unit .pre-edit").first.click()
    page.wait_for_selector(f"{ROOT} .pre-unit .bedit .cm-content")
    assert "保存后重新渲染全文" in page.locator(".bedit-preview").inner_text()
    page.locator(".bedit .cm-content").first.click()
    page.keyboard.press("Control+End")
    page.keyboard.type("\\usepackage{bm}\n")
    page.keyboard.press("Control+s")
    wait_until(page, f"!document.querySelector('{ROOT} .bedit') && document.querySelector('{ROOT} > .preamble-box[open]')")
    assert "\\usepackage{bm}\n\\begin{document}" in (root / "main.tex").read_text()
    assert not errors
    ctx.close()


def test_phone(browser, demo):
    url, _ = demo
    ctx, page, errors = open_doc(browser, url, **PHONE)
    page.locator(f"{ROOT} > .row[data-pid='intro-01'] .cells").tap()
    page.wait_for_selector("#pbar:not([hidden]) button[data-act='.act-source']")
    page.locator("#pbar button[data-act='.act-source']").tap()
    page.wait_for_selector(f"{ROOT} .bedit .cm-content")
    width = page.locator(f"{ROOT} .bedit").bounding_box()["width"]
    assert width > 340
    save = page.locator(".bedit-save").bounding_box()
    assert save["height"] >= 32
    assert page.locator("#pbar").is_hidden()  # 操作条收起，不挡编辑器与预览的下沿
    assert not errors
    ctx.close()


def reload_doc(page):
    page.evaluate(f"window.__old = document.querySelector(\"{ROOT} > .row[data-pid='intro-01']\")")
    page.evaluate("Tiling.env.reloadDoc('demo', 'main')")
    wait_until(page, f"(el => el && el !== window.__old)(document.querySelector(\"{ROOT} > .row[data-pid='intro-01']\"))")


def test_reload_keeps_draft(browser, demo):
    url, root = demo
    ctx, page, errors = open_doc(browser, url)
    row = page.locator(f"{ROOT} > .row[data-pid='intro-01']")
    row.hover()
    row.locator(".act-source").click()
    page.wait_for_selector(f"{ROOT} .bedit .cm-content")
    type_at_start(page, "草稿")
    leave = "(() => { const e = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; })()"
    assert page.evaluate(leave)  # 有未保存草稿：离开页面先提示
    reload_doc(page)  # 如“稿件已更新 → 重新载入”
    ed = page.locator(f"{ROOT} > .row[data-pid='intro-01'] .bedit .cm-content")
    assert ed.count() == 1 and ed.inner_text().startswith("草稿")
    assert page.locator(".bedit-conflict").is_hidden()  # 磁盘没变：不进入冲突
    # 磁盘上这一块被别人改过，再重新载入：直接进入冲突对比，草稿仍在
    path = root / "zh/sections/intro.tex"
    path.write_text(path.read_text().replace("并排阅读", "代理改过"))
    reload_doc(page)
    page.wait_for_selector(f"{ROOT} > .row[data-pid='intro-01'] .bedit-conflict:not([hidden]) .bd-force")
    assert "代理改过" in page.locator(".bedit-conflict").inner_text()
    page.once("dialog", lambda d: d.accept())
    page.locator(".bd-force").click()
    wait_until(page, f"!document.querySelector('{ROOT} .bedit')")
    assert "草稿" in path.read_text()
    assert not page.evaluate(leave)
    assert not errors
    ctx.close()


def test_close_workspace_confirms_unsaved(browser, demo):
    """关整个工作区：有未保存的源码修改时先确认，取消则不关；没有修改时直接关。"""
    url, _ = demo
    ctx, page, errors = open_doc(browser, url)
    row = page.locator(f"{ROOT} > .row[data-pid='intro-01']")
    row.hover()
    row.locator(".act-source").click()
    page.wait_for_selector(f"{ROOT} .bedit .cm-content")
    type_at_start(page, "草稿")
    asked: list[str] = []
    accept = [False]
    page.on("dialog", lambda d: (asked.append(d.message), d.accept() if accept[0] else d.dismiss()))
    page.click(".win-ctl [data-wm=close]")
    page.keyboard.press("Alt+q")
    page.click(".win-more")
    page.click("#win-menu [data-wm=close]")
    assert len(asked) == 3 and all("未保存" in msg for msg in asked)
    assert "草稿" in page.inner_text(".cm-content")
    asked.clear()
    assert page.evaluate("Tiling.closeWorkspace(1)") == 0
    assert len(asked) == 1 and "未保存" in asked[0] and page.evaluate("Object.keys(Tiling.state.windows).length") == 1
    accept[0] = True
    assert page.evaluate("Tiling.closeWorkspace(1)") == 1
    assert page.evaluate("Object.keys(Tiling.state.windows).length") == 0
    assert not errors
    ctx.close()
