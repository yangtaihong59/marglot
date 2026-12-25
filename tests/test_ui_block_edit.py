"""浏览器端：按块编辑（插件 block-edit，static/shell/ext/block-edit.js）。段头“源码”与 s 键在原位打开编辑器，
输入后段落原来的位置就是预览（没有第三块），Ctrl+S 只写回这一块并重新载入；打开后磁盘上被改过时显示冲突对比、可覆盖；文档顶部的导言默认折叠、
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
    page.wait_for_selector(f"{ROOT} .bedit .cm-content")
    assert "保存会直接写回原 .tex 文件" in page.locator(".bedit-note").inner_text()
    assert page.locator(".bedit-tabs button").all_inner_texts() == ["中文源码", "英文源码"]
    assert page.locator(".bedit-tabs button[aria-pressed=true]").inner_text() == "中文源码"  # 双栏默认中文
    page.locator(".bedit-tabs button[data-tab='1']").click()
    type_at_start(page, "Carefully, ")
    wait_until(page, "document.querySelector('.cell.en.live')?.textContent.includes('Carefully, Reviewers')")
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
    assert "保存后重新渲染全文" in page.locator(".bedit-note").inner_text()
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


# ---------------------------------------------------------------- 原位预览
def open_source(page, pid):
    row = page.locator(f"{ROOT} > .row[data-pid='{pid}']")
    row.hover()
    row.locator(".act-source").click()
    page.wait_for_selector(f"{ROOT} > .row[data-pid='{pid}'] .bedit .cm-content")
    page.wait_for_timeout(100)
    return row


def shown(page, pid, lang="zh"):
    """这一段这种语言现在看得见的文字（每种语言只应有一格）。"""
    return page.evaluate("""([sel, lang]) => [...document.querySelectorAll(`${sel} :is(.cells, .heading-cells) > [data-lang=${lang}]`)]
        .filter((e) => e.getClientRects().length).map((e) => e.innerText.trim())""", [f"{ROOT} > .row[data-pid='{pid}']", lang])


def replace_all(page, text):
    page.locator(".bedit .cm-content").first.click()
    page.keyboard.press("Control+a")
    page.keyboard.insert_text(text)


def wait_live(page, text):
    wait_until(page, f"[...document.querySelectorAll('.live')].some((e) => e.textContent.includes({text!r}))")


def test_two_layers_then_cancel(browser, demo):
    """上面原位置是预览、下面是源码，没有第三层；取消后恢复原文，不留预览。"""
    url, root = demo
    ctx, page, errors = open_doc(browser, url)
    before = page.locator(f"{ROOT} > .row[data-pid='intro-01'] .cells").inner_html()
    path = root / "zh/sections/intro.tex"
    disk = path.read_text()
    row = open_source(page, "intro-01")
    page.wait_for_timeout(600)
    assert page.locator(".live").count() == 0  # 还没改：上面就是已保存的原文
    type_at_start(page, "现在")
    wait_live(page, "现在审阅者")
    assert row.locator(":scope > .bedit").count() == 1 and page.locator(".bedit .content, .bedit-preview").count() == 0
    assert shown(page, "intro-01") == ["现在审阅者把中文稿与英文稿并排阅读。"]
    assert page.evaluate("document.querySelector('.live').getBoundingClientRect().bottom <= document.querySelector('.bedit').getBoundingClientRect().top")
    assert "未保存的预览" in page.locator(".bedit-note").inner_text()
    page.once("dialog", lambda d: d.accept())
    page.keyboard.press("Escape")
    wait_until(page, f"!document.querySelector('{ROOT} .bedit')")
    assert page.locator(".live, .has-live, .bedit-on, .bedit-swap").count() == 0
    assert page.locator(f"{ROOT} > .row[data-pid='intro-01'] .cells").inner_html() == before
    assert path.read_text() == disk
    assert not errors
    ctx.close()


def test_save_matches_preview(browser, demo):
    url, _ = demo
    ctx, page, errors = open_doc(browser, url)
    open_source(page, "intro-02")
    replace_all(page, "新规则为\n\\begin{equation}\ny = x^2 .\n\\end{equation}\n")
    wait_live(page, "新规则为")
    preview = shown(page, "intro-02")
    page.keyboard.press("Control+s")
    wait_until(page, f"!document.querySelector('{ROOT} .bedit') && !document.querySelector('.live')")
    assert shown(page, "intro-02") == preview and "新规则为" in preview[0]
    assert not errors
    ctx.close()


def test_failed_preview_keeps_last(browser, demo):
    """请求失败、渲染不出内容、公式没写完：都保留上一次可用的预览，编辑器里就地报错；改好后提示消失。"""
    url, _ = demo
    ctx, page, errors = open_doc(browser, url)
    open_source(page, "intro-04")
    replace_all(page, "可用的一版 $a+b$。\n")
    wait_live(page, "可用的一版")
    good = shown(page, "intro-04")
    status = page.locator(".bedit-status .warn")
    for bad in ("坏的 $\\frac{a$。\n", "\\begin{itemize}\n"):
        replace_all(page, bad)
        status.wait_for()
        assert "预览失败" in status.inner_text() and shown(page, "intro-04") == good
        assert "500" not in status.inner_text()
    page.route("**/blocks/preview*", lambda route: route.abort())
    replace_all(page, "断网时的一版。\n")
    page.wait_for_timeout(700)
    assert "预览失败" in status.inner_text() and shown(page, "intro-04") == good
    page.unroute("**/blocks/preview*")
    replace_all(page, "修好了。\n")
    wait_live(page, "修好了")
    assert status.count() == 0
    replace_all(page, "")
    wait_live(page, "没有可见内容")  # 真的删空：说明这一块没有内容，而不是报错
    assert not errors
    ctx.close()


def test_ime_not_interrupted(browser, demo):
    """组字期间不刷新预览、不重画文档；上屏后刷新，焦点、光标与撤销都在。"""
    url, _ = demo
    ctx, page, errors = open_doc(browser, url)
    open_source(page, "intro-01")
    page.locator(".bedit .cm-content").click()
    page.keyboard.press("Control+Home")
    cdp = ctx.new_cdp_session(page)
    calls: list[str] = []
    page.on("request", lambda r: calls.append(r.url) if "blocks/preview" in r.url else None)
    for text in ("n", "ni", "ni h"):
        cdp.send("Input.imeSetComposition", {"text": text, "selectionStart": len(text), "selectionEnd": len(text)})
        page.wait_for_timeout(400)
    page.evaluate(f"window.__old = document.querySelector(\"{ROOT} > .row[data-pid='intro-01']\"); Tiling.env.reloadDoc('demo', 'main')")
    page.wait_for_timeout(800)
    assert not calls and page.locator(".live").count() == 0
    assert page.evaluate("window.__old.isConnected")  # 重新载入等组字结束
    cdp.send("Input.insertText", {"text": "你好"})
    wait_until(page, "!window.__old.isConnected")
    wait_live(page, "你好审阅者")
    assert page.evaluate("document.activeElement.closest('.bedit') !== null")
    page.keyboard.type("，")
    wait_live(page, "你好，审阅者")
    for _ in range(4):
        page.keyboard.press("Control+z")
    wait_until(page, "!document.querySelector('.live')")  # 撤销回原文：预览自动撤下
    assert shown(page, "intro-01") == ["审阅者把中文稿与英文稿并排阅读。"]
    assert not errors
    ctx.close()


def test_typing_line_stays(browser, demo):
    """上方预览变高、变矮时，编辑器在屏幕上的位置不动。"""
    url, _ = demo
    ctx, page, errors = open_doc(browser, url, viewport={"width": 1200, "height": 420})
    open_source(page, "intro-04")
    page.evaluate("(b => { b.scrollTop = b.scrollHeight })(document.querySelector('.bedit').closest('.win-body') || document.querySelector('.doc-root').parentElement)")
    page.evaluate("document.querySelector('.bedit').scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(200)
    top = "document.querySelector('.bedit-cm').getBoundingClientRect().top"
    page.locator(".bedit .cm-content").click()
    was = page.evaluate(top)
    page.keyboard.press("Control+Home")
    page.keyboard.insert_text("长" * 300)
    wait_live(page, "长长长")
    page.wait_for_timeout(200)
    assert page.locator(".live").bounding_box()["height"] > 80
    assert abs(page.evaluate(top) - was) <= 1.5
    page.keyboard.press("Control+z")
    wait_until(page, "!document.querySelector('.live')")
    page.wait_for_timeout(200)
    assert abs(page.evaluate(top) - was) <= 1.5
    assert not errors
    ctx.close()


def test_other_language_in_single_view(browser, demo):
    """中文视图里编辑英文源码：原位置换成英文，切回中文或取消后复原；标题照样原位预览。"""
    url, _ = demo
    ctx, page, errors = open_doc(browser, url)
    page.click(".win[data-id=w1] button[data-view=zh]")
    open_source(page, "intro-01")
    page.locator(".bedit-tabs button[data-tab='1']").click()
    assert shown(page, "intro-01", "zh") == [] and shown(page, "intro-01", "en")[0].startswith("Reviewers")
    type_at_start(page, "Now ")
    wait_live(page, "Now Reviewers")
    page.locator(".bedit-tabs button[data-tab='0']").click()
    assert shown(page, "intro-01", "en") == [] and len(shown(page, "intro-01", "zh")) == 1
    page.click(".win[data-id=w1] button[data-view=dual]")
    assert shown(page, "intro-01", "en")[0].startswith("Now") and len(shown(page, "intro-01", "zh")) == 1
    page.once("dialog", lambda d: d.accept())
    page.locator(".bedit-cancel").click()
    assert page.locator(".live, .has-live, .bedit-swap").count() == 0
    open_source(page, "intro-00")
    replace_all(page, "\\section{绪论}\n")
    wait_live(page, "绪论")
    assert shown(page, "intro-00") == ["1.绪论"] and page.locator("h2.live").count() == 1
    assert not errors
    ctx.close()


def test_block_spanning_rows(browser, demo):
    """标题写在上一段的源码后面：两行同属一块，各自原位预览；从标题再点“源码”回到已打开的编辑器。"""
    url, root = demo
    path = root / "zh/sections/intro.tex"
    path.write_text(path.read_text() + "\n\\subsection{小节}\n")
    ctx, page, errors = open_doc(browser, url)
    open_source(page, "intro-04")
    replace_all(page, "正文改了。\n\n\\subsection{小节}\n")
    wait_live(page, "正文改了")
    assert page.locator(".live").count() == 1  # 标题没变，不进入预览
    replace_all(page, "正文改了。\n\n\\subsection{新小节}\n")
    wait_live(page, "新小节")
    assert page.locator(".row.heading .live").count() == 1 and shown(page, "intro-04") == ["正文改了。"]
    head = page.locator(f"{ROOT} > .row.heading", has=page.locator(".live"))
    head.hover()
    head.locator(".act-source").click()
    page.wait_for_selector("text=这一处与已打开的源码是同一块")
    assert page.locator(".bedit").count() == 1
    assert not errors
    ctx.close()


def test_notes_during_preview(browser, demo):
    """预览里仍有的引文照样画线；预览文字不能当引文（只能记整段批注）；取消后引文复原。"""
    url, _ = demo
    ctx, page, errors = open_doc(browser, url)
    page.evaluate("""() => Tiling.env.api('papers/demo/annotations', { method: 'POST',
        body: { para_id: 'intro-01', lang: 'zh', quote: '并排阅读', text: '核对' } }).then(() => Tiling.env.review('demo').refreshNotes())""")
    wait_until(page, "document.querySelector('mark.qmark')")
    open_source(page, "intro-01")
    type_at_start(page, "今天")
    wait_live(page, "今天审阅者")
    assert page.locator(".live mark.qmark").inner_text() == "并排阅读"
    page.locator(".live .content").select_text()
    page.wait_for_timeout(500)
    assert page.locator("#sel-note").is_hidden()
    page.locator(f"{ROOT} > .row[data-pid='intro-01'] .act-note").click()
    assert page.locator(".note-editor .note-quote, .note-editor blockquote").count() == 0
    page.keyboard.press("Escape")
    replace_all(page, "全换掉了。\n")
    wait_live(page, "全换掉了")
    assert page.locator(".live mark").count() == 0 and page.locator(".note.no-quote-match").count() == 0
    page.once("dialog", lambda d: d.accept())
    page.locator(".bedit-cancel").click()
    assert page.locator("mark.qmark").inner_text() == "并排阅读"
    assert not errors
    ctx.close()


def test_preview_with_diff_and_reload(browser, demo):
    """“对比”开着时预览带修订标记，取消后对比还在；两段同时打开，保存一段后另一段的草稿、预览与对比都在。"""
    url, root = demo
    path = root / "zh/sections/intro.tex"
    path.write_text(path.read_text().replace("每一段都带", "每段都带"))
    ctx, page, errors = open_doc(browser, url)
    row = page.locator(f"{ROOT} > .row[data-pid='intro-04']")
    row.hover()
    row.locator(".act-diff").click()
    assert row.locator(".cell.zh ins.d, .cell.zh del.d").first.is_visible()
    open_source(page, "intro-04")
    type_at_start(page, "试试")
    wait_live(page, "试试每段")
    assert shown(page, "intro-04") == ["每一试试每段都带一个稳定的编号。"]  # 删去的“每一”与新增的“试试每”都在
    first = open_source(page, "intro-01")
    first.locator(".cm-content").click()
    page.keyboard.press("Control+Home")
    page.keyboard.type("先存")
    page.keyboard.press("Control+s")
    wait_until(page, f"document.querySelectorAll('{ROOT} .bedit').length === 1 && document.querySelector(\"{ROOT} > .row[data-pid='intro-01'] .cell.zh:not(.live)\").textContent.includes('先存')")
    assert page.locator(".live").count() == 1 and page.locator(".live :is(ins.d, del.d)").count() >= 2
    page.once("dialog", lambda d: d.accept())
    page.locator(".bedit-cancel").click()
    assert row.locator(".cell.zh .diff ins.d, .cell.zh .diff del.d").first.is_visible()
    assert "试试" not in path.read_text() and "先存" in path.read_text() and page.locator(".live").count() == 0
    assert not errors
    ctx.close()


# ---------------------------------------------------------------- 编辑区底色与语法颜色
COLORS = """() => {
  const cv = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const px = (cols) => { cv.clearRect(0, 0, 1, 1); for (const c of cols) { cv.fillStyle = c; cv.fillRect(0, 0, 1, 1); } return [...cv.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const bgs = (e) => { const a = []; for (; e; e = e.parentElement) a.unshift(getComputedStyle(e).backgroundColor); return a; };
  const L = (p) => { const v = p.map((x) => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; }); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
  return [...document.querySelectorAll('.bedit .cm-gutterElement, .bedit .cm-line, .bedit .cm-line span')].filter((e) => e.textContent.trim())
    .map((e) => { const b = bgs(e); const fg = px([...b, getComputedStyle(e).color]); const [x, y] = [L(fg), L(px(b))].sort((p, q) => q - p);
      return { cls: e.className, bg: px(b).join(), contrast: (x + .05) / (y + .05) }; });
}"""


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_editor_colors(browser, demo, scheme):
    """整个编辑区（含行号栏、光标所在行）一个底色，语法颜色对比度不低于 4.5；选区与括号匹配看得见。"""
    url, _ = demo
    ctx, page, errors = open_doc(browser, url, viewport={"width": 1400, "height": 900}, color_scheme=scheme)
    open_source(page, "intro-02")
    replace_all(page, "正文 $\\mu$ 12，见 \\cite{a}。\n% 注释\n\\begin{equation}x\\end{equation}")
    page.keyboard.press("Control+End")  # 光标停在括号后：括号匹配
    page.wait_for_selector(".cm-matchingBracket")
    marked = [c for c in page.evaluate(COLORS) if "cm-matchingBracket" not in c["cls"]]
    seen = {c["cls"] for c in marked}
    assert {"tok-typeName", "tok-atom", "tok-keyword", "tok-comment"} <= seen
    base = page.evaluate("getComputedStyle(document.querySelector('.bedit')).backgroundColor")
    plain = [c for c in marked if "tok-punctuation" not in c["cls"]]
    assert len({c["bg"] for c in plain}) == 1 and ", ".join(plain[0]["bg"].split(",")) in base
    assert min(c["contrast"] for c in marked) >= 4.5, marked
    page.keyboard.press("Control+a")
    page.wait_for_selector(".cm-selectionBackground", state="attached")
    sel = page.evaluate("getComputedStyle(document.querySelector('.cm-selectionBackground')).backgroundColor")
    assert sel not in ("rgba(0, 0, 0, 0)", base)
    assert not errors
    ctx.close()


# ---------------------------------------------------------------- 从正文点击处定位到源码
LONG = ("甲句说明背景。同一句话出现两次。乙句给出 $a+b$ 与 $c$ 的关系。\\textbf{重点}在这里。同一句话出现两次。"
        "丙句引用~\\cite{knuth1984}，见式~\\eqref{eq:none}。100\\% 的结果如此。\n% 注释。不算句子。\n末句收尾。\n")
SPOT = """() => { const v = CodeMirror6.EditorView.findFromDOM(document.querySelector('.bedit .cm-editor'));
  const src = v.state.doc.toString(); const hits = [...document.querySelectorAll('.bedit .sent-hit')].map((x) => x.getBoundingClientRect());
  const at = (r, x) => v.posAtCoords({ x, y: (r.top + r.bottom) / 2 }, false);
  return { src, pos: v.state.selection.main.head, focus: v.hasFocus,
    lit: hits.length ? src.slice(at(hits[0], hits[0].left + 3), at(hits.at(-1), hits.at(-1).right - 3)) : '' }; }"""


def click_text(page, pid, text, nth=0, lang="zh", offset=0):
    """用鼠标点这一段看得见的那一格里第 nth 处 text 的第 offset 个字（落在字的前半边）。"""
    at = page.evaluate("""([sel, text, nth, offset]) => { const cell = [...document.querySelectorAll(sel)].find((e) => e.getClientRects().length);
        const flat = Sentence.flatten([...cell.querySelectorAll(':scope > .diff, :scope > .content')].find((x) => x.getClientRects().length) || cell);
        let i = -1; for (let k = 0; k <= nth; k += 1) i = flat.text.indexOf(text, i + 1);
        i += offset; const p = flat.parts.find((x) => i >= x.start && i < x.end); const r = document.createRange();
        if (p.math) r.selectNode(p.math); else { r.setStart(p.node, i - p.start); r.setEnd(p.node, i - p.start + 1); }
        const w = cell.closest('.doc-root').parentElement.getBoundingClientRect(); let b = r.getClientRects()[0];
        if (b.top < w.top + 8 || b.bottom > w.bottom - 8) { cell.scrollIntoView({ block: 'center' }); b = r.getClientRects()[0]; }
        return [b.left + b.width * .3, (b.top + b.bottom) / 2]; }""",
                       [f"{ROOT} > .row[data-pid='{pid}'] :is(.cells, .heading-cells) > [data-lang={lang}]:not(.has-live)", text, nth, offset])
    page.mouse.click(*at)
    return page.evaluate(SPOT) if page.locator(".bedit .cm-editor").count() else None


@pytest.fixture
def long_demo(demo):
    url, root = demo
    path = root / "zh/sections/intro.tex"
    path.write_text(path.read_text().replace("每一段都带一个稳定的编号。", LONG.rstrip("\n")))
    assert "丙句引用" in path.read_text()
    return demo


def test_click_locates_source(browser, long_demo):
    """点预览：光标到对应的字、亮起那一句、焦点进源码；重复的句子按次序区分；公式落到公式开头；不改内容、不产生撤销记录。"""
    ctx, page, errors = open_doc(browser, long_demo[0])
    open_source(page, "intro-04")
    was = page.evaluate(SPOT)
    first, second = (was["src"].index("同一句话"), was["src"].rindex("同一句话"))
    for nth, start in ((0, first), (1, second)):
        got = click_text(page, "intro-04", "同一句话出现两次", nth, offset=4)
        assert got["pos"] == start + 4 and got["focus"] and got["lit"].startswith("同一句话出现两次")
    got = click_text(page, "intro-04", "$a+b$")
    assert got["src"][got["pos"]:].startswith("$a+b$") and got["lit"].startswith("乙句给出")
    got = click_text(page, "intro-04", "重点", offset=1)
    assert got["src"][got["pos"]:].startswith("点}在这里") and got["lit"].startswith("\\textbf{重点}在这里")
    got = click_text(page, "intro-04", "的结果")
    assert got["src"][got["pos"]:].startswith("的结果") and got["lit"].startswith("100\\%")
    got = click_text(page, "intro-04", "末句")
    assert got["src"][got["pos"]:].startswith("末句收尾") and got["lit"].startswith("末句")
    page.keyboard.press("Control+z")  # 没有可撤销的
    assert page.evaluate(SPOT)["src"] == was["src"] and page.locator(".live").count() == 0
    page.wait_for_timeout(2000)
    assert page.locator(".sent-hit").count() == 0
    page.keyboard.type("新")  # 直接输入，落在光标处
    assert "新末句收尾" in page.evaluate(SPOT)["src"]
    assert not errors
    ctx.close()


def test_click_after_unsaved_edit(browser, long_demo):
    """有未保存改动：按编辑器里现在的文本定位，预览还没刷新时点也对得上；拖选不动光标、选区还在；组字期间不动。"""
    ctx, page, errors = open_doc(browser, long_demo[0])
    open_source(page, "intro-04")
    type_at_start(page, "新加的一句。同一句话出现两次。")
    got = click_text(page, "intro-04", "同一句话出现两次", 1)  # 预览还是旧的
    assert got["pos"] == got["src"].rindex("同一句话")
    wait_live(page, "新加的一句")
    for nth in range(3):
        got = click_text(page, "intro-04", "同一句话出现两次", nth, offset=2)
        at = -1
        for _ in range(nth + 1):
            at = got["src"].index("同一句话", at + 1)
        assert got["pos"] == at + 2
    box = page.locator(f"{ROOT} > .row[data-pid='intro-04'] .live p").first.bounding_box()
    page.mouse.move(box["x"] + 5, box["y"] + 12)
    page.mouse.down()
    page.mouse.move(box["x"] + 160, box["y"] + 12, steps=5)
    page.mouse.up()
    now = page.evaluate(SPOT)
    assert now["pos"] == got["pos"] and not now["focus"] and page.evaluate("getSelection().toString().length") > 3
    page.locator(".bedit .cm-content").click()
    keep = page.evaluate(SPOT)["pos"]
    cdp = ctx.new_cdp_session(page)
    cdp.send("Input.imeSetComposition", {"text": "ni", "selectionStart": 2, "selectionEnd": 2})
    page.evaluate("document.querySelector('.live p').dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 60, clientY: 200 }))")
    assert page.evaluate(SPOT)["pos"] == keep + 2
    cdp.send("Input.insertText", {"text": "你"})
    assert not errors
    ctx.close()


def test_click_reference_keeps_action(browser, long_demo):
    """点引用照常弹出文献提示、不抢焦点，源码里光标落到引用命令开头；点按钮不定位。"""
    ctx, page, errors = open_doc(browser, long_demo[0])
    row = open_source(page, "intro-04")
    page.evaluate("document.activeElement.blur()")
    row.locator(".cell.zh .cite").first.click()
    got = page.evaluate(SPOT)
    assert got["src"][got["pos"]:].startswith("\\cite{") and not got["focus"] and got["lit"].startswith("丙句引用")
    row.locator(".act-note").click()
    assert page.evaluate(SPOT)["pos"] == got["pos"]
    assert not errors
    ctx.close()


def test_click_switches_language(browser, demo):
    """双语：点哪种语言就切到哪种源码再定位；另一页没保存的改动与撤销记录都在。"""
    ctx, page, errors = open_doc(browser, demo[0])
    open_source(page, "intro-01")
    type_at_start(page, "草稿")
    wait_live(page, "草稿审阅者")
    got = click_text(page, "intro-01", "read", lang="en")
    assert page.locator(".bedit-tabs button[aria-pressed=true]").inner_text() == "英文源码"
    assert got["src"][got["pos"]:].startswith("read") and got["focus"]
    got = click_text(page, "intro-01", "并排")
    assert page.locator(".bedit-tabs button[aria-pressed=true]").inner_text() == "中文源码"
    assert got["src"].startswith("草稿") and got["src"][got["pos"]:].startswith("并排")
    page.keyboard.press("Control+z")
    assert not page.evaluate(SPOT)["src"].startswith("草稿")
    assert not errors
    ctx.close()


def test_open_at_clicked_place(browser, long_demo):
    """先点或先选，再打开源码（按钮或 s）：直接到那里；没点过、或点的是别的段：光标在开头，不亮。"""
    ctx, page, errors = open_doc(browser, long_demo[0])
    open_source(page, "intro-01")
    got = page.evaluate(SPOT)
    assert got["pos"] == 0 and got["lit"] == ""
    page.keyboard.press("Escape")
    click_text(page, "intro-04", "同一句话出现两次", 1, offset=3)
    page.keyboard.press("s")
    page.wait_for_selector(".bedit .cm-content")
    wait_until(page, "document.querySelector('.bedit .sent-hit')")
    got = page.evaluate(SPOT)
    assert got["pos"] == got["src"].rindex("同一句话") + 3 and got["focus"]
    page.keyboard.press("Escape")
    open_source(page, "intro-01")
    assert page.evaluate(SPOT)["pos"] == 0 and page.locator(".sent-hit").count() == 0
    page.keyboard.press("Escape")
    click_text(page, "intro-04", "丙句")
    page.evaluate("""(sel) => { const f = Sentence.flatten(document.querySelector(sel)); const i = f.text.indexOf('乙句'); const p = f.parts.find((x) => i >= x.start && i < x.end);
        getSelection().setBaseAndExtent(p.node, i - p.start, p.node, i - p.start + 4); }""", f"{ROOT} > .row[data-pid='intro-04'] .cell.zh .content")
    page.wait_for_timeout(100)
    open_source(page, "intro-04")
    got = page.evaluate(SPOT)
    assert got["src"][got["pos"]:].startswith("乙句")
    assert not errors
    ctx.close()


def test_click_scrolls_source_into_view(browser, long_demo):
    """矮窗口：源码那一行滚进视野，页面只滚刚好够的距离；减少动态效果时照样亮、照样撤下。"""
    ctx, page, errors = open_doc(browser, long_demo[0], viewport={"width": 1000, "height": 420}, reduced_motion="reduce")
    open_source(page, "intro-04")
    click_text(page, "intro-04", "末句")
    page.wait_for_timeout(300)
    inside = page.evaluate("""() => { const c = document.querySelector('.bedit .cm-cursor-primary').getBoundingClientRect();
        const w = document.querySelector('.doc-root').parentElement.getBoundingClientRect(); return c.top >= w.top && c.bottom <= w.bottom; }""")
    assert inside and page.evaluate("getComputedStyle(document.querySelector('.bedit .sent-hit')).opacity") == "1"
    page.wait_for_timeout(2000)
    assert page.locator(".sent-hit").count() == 0
    assert not errors
    ctx.close()


def test_abstract_keywords_and_parts(browser, demo):
    """环境的开头结尾不进编辑框；一块在中间断开时分成几页，点正文到对应的那一页；没配对的环境不能保存。"""
    url, root = demo
    main, intro = root / "zh/main.tex", root / "zh/sections/intro.tex"
    for path, text, words in ((main, "本文研究它。", "甲，乙。"), (root / "main.tex", "We study it.", "alpha, beta.")):
        path.write_text(path.read_text().replace(
            "\\begin{document}\n", "\\begin{document}\n\\begin{abstract}\n%%¶ sum-01\n" + text
            + "\n\\end{abstract}\n\n\\begin{IEEEkeywords}\n\n%%¶ sum-02\n" + words + "\n\\end{IEEEkeywords}\n\n", 1))
    for path, one, two in ((intro, "先说总的情况。", "再说第一条。"), (root / "sections/intro.tex", "In general.", "First item.")):
        path.write_text(path.read_text() + f"\n%%¶ intro-90\n{one}\n\\begin{{itemize}}\n\\item {two}\n%%¶ intro-91\n\\item Z\n\\end{{itemize}}\n")
    ctx, page, errors = open_doc(browser, url)
    content = page.locator(f"{ROOT} .bedit .cm-content")
    for pid, zh, en in (("sum-01", "本文研究它。", "We study it."), ("sum-02", "甲，乙。", "alpha, beta.")):
        open_source(page, pid)
        assert content.inner_text().strip() == zh
        page.locator(".bedit-tabs button[data-tab='1']").click()
        assert content.inner_text().strip() == en
        page.locator(".bedit-cancel").click()
        wait_until(page, f"!document.querySelector('{ROOT} .bedit')")
    # 改关键词：预览在原位置，保存后只有这一行变
    open_source(page, "sum-02")
    before = main.read_text()
    type_at_start(page, "丙，")
    wait_live(page, "丙，甲")
    page.keyboard.press("Control+s")
    wait_until(page, f"!document.querySelector('{ROOT} .bedit')")
    assert main.read_text() == before.replace("甲，乙", "丙，甲，乙")
    # 中间断开的块
    page.wait_for_selector(f"{ROOT} > .row[data-pid='intro-90']")
    open_source(page, "intro-90")
    assert page.locator(".bedit-tabs button").all_inner_texts() == ["中文源码（1/2）", "中文源码（2/2）", "英文源码（1/2）", "英文源码（2/2）"]
    assert content.inner_text().strip() == "先说总的情况。"
    click_text(page, "intro-90", "第一条")
    wait_until(page, "document.querySelector('.bedit-tabs button[aria-pressed=true]').textContent === '中文源码（2/2）'")
    assert content.inner_text().strip() == "\\item 再说第一条。"
    before = intro.read_text()
    page.keyboard.press("Control+End")
    page.keyboard.type("改了。")
    wait_live(page, "改了。")
    assert "先说总的情况" in page.locator(f"{ROOT} .cell.zh.live").first.inner_text()
    page.keyboard.type("\\end{itemize}")
    page.keyboard.press("Control+s")
    wait_until(page, "document.querySelector('.bedit-status').textContent.includes('没有配对')")
    assert intro.read_text() == before
    page.keyboard.press("Control+a")
    page.keyboard.type("\\item 再说第一条。改了。")
    page.keyboard.press("Control+s")
    wait_until(page, f"!document.querySelector('{ROOT} .bedit')")
    assert intro.read_text() == before.replace("再说第一条。", "再说第一条。改了。")
    assert not errors
    ctx.close()


# ---------------------------------------------------------------- “对比”开着时，预览带修订标记
MARKS = """() => [...document.querySelectorAll('.live')].filter((e) => e.getClientRects().length)
    .flatMap((e) => [...e.querySelectorAll('ins.d, del.d')]).map((e) => (e.tagName === 'INS' ? '+' : '-') + e.textContent)"""


def wait_marks(page, want):
    wait_until(page, f"JSON.stringify(({MARKS})()) === JSON.stringify({want!r})")


def test_preview_shows_revisions(browser, long_demo):
    """没改过的段：编辑时才有“对比”按钮；开着时预览标出删改并随输入更新，关掉即干净；光标、撤销、滚动不动；
    写错时保留上一次的标记；点划掉的字回到删除发生处；取消后按钮撤走。"""
    url, root = long_demo
    import subprocess
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "base"], check=True)
    ctx, page, errors = open_doc(browser, url)
    page.evaluate("Tiling.env.instance('w1').win.setBase('HEAD')")
    wait_until(page, "Tiling.env.instance('w1').win.data.header.base.ref === 'HEAD'")
    wait_until(page, f"!!document.querySelector(\"{ROOT} > .row[data-pid='intro-04']\")")
    row = page.locator(f"{ROOT} > .row[data-pid='intro-04']")
    assert row.locator(".act-diff").count() == 0
    open_source(page, "intro-04")
    assert row.locator(".act-diff").count() == 1
    src = page.evaluate(SPOT)["src"]
    mine = src.replace("重点", "要点", 1).replace("$a+b$", "$a-b$", 1)
    replace_all(page, mine)
    wait_live(page, "要点")
    assert page.evaluate(MARKS) == []  # 对比关着：干净
    spot = page.evaluate(SPOT)
    row.locator(".act-diff").click()
    wait_until(page, f"({MARKS})().length >= 4")
    marks = page.evaluate(MARKS)
    assert [m[0] for m in marks].count("-") == 2 and any("重" in m for m in marks if m[0] == "-") and any("要" in m for m in marks if m[0] == "+")
    assert page.locator(".live del.d .katex").count() == 1 and page.locator(".live ins.d .katex").count() == 1  # 公式整体比较
    now = page.evaluate(SPOT)
    assert now["pos"] == spot["pos"] and now["src"] == mine
    # 点划掉的公式：光标到换上的公式那里
    page.locator(".live del.d .katex-html").first.click(force=True)
    page.wait_for_timeout(300)
    got = page.evaluate(SPOT)
    assert abs(got["pos"] - got["src"].index("$a-b$")) <= len("$a-b$") and got["lit"].startswith("乙句给出")
    # 随输入更新；写错时保留上一次
    page.locator(".bedit .cm-content").click()
    page.keyboard.press("Control+Home")
    page.keyboard.type("新词")
    wait_until(page, f"({MARKS})().includes('+新词')")
    before = page.evaluate(MARKS)
    good = page.evaluate(SPOT)["src"]
    replace_all(page, "坏的 $\\frac{a$。\n" + good)
    wait_until(page, "document.querySelector('.bedit-status').textContent.includes('预览失败')")
    assert page.evaluate(MARKS) == before
    row.locator(".act-diff").click()  # 写错时关掉再打开，仍是上一次可用的内容
    wait_marks(page, [])
    row.locator(".act-diff").click()
    wait_until(page, f"JSON.stringify(({MARKS})()) === JSON.stringify({before!r})")
    replace_all(page, good)
    # 关掉：马上干净，草稿不动
    draft = page.evaluate(SPOT)["src"]
    row.locator(".act-diff").click()
    wait_marks(page, [])
    assert page.evaluate(SPOT)["src"] == draft and page.locator(".live").count() == 1
    page.locator(".bedit .cm-content").focus()  # 撤销记录还在，能一直退回原文
    for _ in range(12):
        page.keyboard.press("Control+z")
    assert page.evaluate(SPOT)["src"] == src
    page.keyboard.type("丁")
    page.once("dialog", lambda d: d.accept())
    page.locator(".bedit-cancel").click()
    assert row.locator(".act-diff").count() == 0 and page.locator(".live").count() == 0
    assert not errors
    ctx.close()


def test_revisions_follow_base_and_deletion(browser, demo):
    """编辑途中换基准：草稿在、对比接着开、按新基准重标；整段删空时整段划掉；双语各比各的；标题也标。"""
    url, root = demo
    path = root / "zh/sections/intro.tex"
    path.write_text(path.read_text().replace("每一段都带", "每段都带"))
    ctx, page, errors = open_doc(browser, url)
    row = page.locator(f"{ROOT} > .row[data-pid='intro-04']")
    row.hover()
    row.locator(".act-diff").click()
    open_source(page, "intro-04")
    page.keyboard.press("Control+Home")
    page.keyboard.type("甲")
    wait_until(page, f"({MARKS})().some((m) => m[0] === '-')")
    import subprocess
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "two"], check=True)
    page.evaluate("Tiling.env.instance('w1').win.setBase('HEAD')")
    wait_marks(page, ["+甲"])
    assert page.evaluate(SPOT)["src"].startswith("甲每段")
    # 英文页各比各的
    page.locator(".bedit-tabs button[data-tab='1']").click()
    type_at_start(page, "Indeed, ")
    wait_until(page, f"(({MARKS})()).some((m) => m.startsWith('+Indeed'))")
    assert "+甲" in page.evaluate(MARKS)
    # 整段删空
    page.locator(".bedit-tabs button[data-tab='0']").click()
    replace_all(page, "")
    wait_until(page, f"({MARKS})().includes('-每段都带一个稳定的编号。')")
    page.once("dialog", lambda d: d.accept())
    page.locator(".bedit-cancel").click()
    # 标题：勾了“展开改动对比”时一样标
    heading = page.locator(f"{ROOT} > .row.heading").first
    heading.scroll_into_view_if_needed()
    heading.hover()
    heading.locator(".act-source").click()
    page.wait_for_selector(".bedit .cm-content")
    heading.locator(".act-diff").click()
    page.locator(".bedit .cm-content").click()
    page.keyboard.press("Control+Home")
    for _ in range(len("\\section{")):
        page.keyboard.press("ArrowRight")
    page.keyboard.type("新")
    wait_marks(page, ["+新"])
    assert heading.locator(".live ins.d").inner_text() == "新"
    assert not errors
    ctx.close()


def test_preview_follows_read_diff(browser, demo):
    """只是“读后有改动”的段：对比相对的是标为已读时的版本，预览也按它标。"""
    import subprocess
    url, root = demo
    git = lambda *a: subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)  # noqa: E731
    path = root / "zh/sections/intro.tex"
    ctx, page, errors = open_doc(browser, url)
    row = page.locator(f"{ROOT} > .row[data-pid='intro-04']")
    row.hover()
    row.locator(".act-read").click()
    wait_until(page, f"document.querySelector(\"{ROOT} > .row[data-pid='intro-04']\").className.includes('is-read')")
    path.write_text(path.read_text().replace("每一段都带", "每段都带"))
    git("commit", "-qam", "after read")
    page.evaluate("Tiling.env.instance('w1').win.setBase('HEAD')")
    wait_until(page, f"!!document.querySelector(\"{ROOT} > .row[data-pid='intro-04'] .act-diff[data-readdiff]:not([hidden])\")")
    open_source(page, "intro-04")
    row.locator(".act-diff").click()
    wait_until(page, f"document.querySelector(\"{ROOT} > .row[data-pid='intro-04']\").dataset.diff === 'read'")
    page.locator(".bedit .cm-content").click()
    page.keyboard.press("Control+End")
    page.keyboard.type("乙")
    wait_until(page, f"({MARKS})().some((m) => m.startsWith('+') && m.includes('乙')) && ({MARKS})().some((m) => m.startsWith('-'))")
    assert not errors
    ctx.close()


# ---------------------------------------------------------------- 与段头的其他操作并存
def test_pid_copy_while_editing(browser, demo):
    """源码开着时点段号：只复制编号，光标、草稿与预览不动；没改过的段有“对比”，双向引用默认不显示，没有对齐按钮。"""
    ctx, page, errors = open_doc(browser, demo[0], viewport={"width": 1400, "height": 900},
                                 permissions=["clipboard-read", "clipboard-write"])
    row = open_source(page, "intro-01")
    type_at_start(page, "草稿")
    wait_live(page, "草稿审阅者")
    was = page.evaluate(SPOT)
    row.locator("a.pid").click()
    wait_until(page, "document.querySelector('#toast')?.textContent.includes('已复制 intro-01')")
    now = page.evaluate(SPOT)
    assert page.evaluate("navigator.clipboard.readText()") == "intro-01"
    assert (now["src"], now["pos"], now["lit"]) == (was["src"], was["pos"], "")
    assert page.locator(".live").count() == 1 and page.locator(".row.flash").count() == 0
    row.hover()
    assert row.locator(".act-diff").is_visible() and row.locator(".act-source").is_visible()
    assert row.locator(".act-crossrefs").is_hidden() and page.locator(".act-align, .act-prefer").count() == 0
    assert click_text(page, "intro-01", "并排")["src"].startswith("草稿")  # 点完段号，点正文照常定位
    spot = page.evaluate(SPOT)
    assert spot["src"][spot["pos"]:].startswith("并排")
    assert not errors
    ctx.close()


def test_tablet_taps_while_editing(browser, demo):
    """平板上源码开着：轻点预览定位到源码、不弹操作条；轻点段号复制编号并选中这一段。"""
    ctx, page, errors = open_doc(browser, demo[0], viewport={"width": 820, "height": 1180}, screen={"width": 820, "height": 1180},
                                 is_mobile=True, has_touch=True, permissions=["clipboard-read", "clipboard-write"])
    row = page.locator(f"{ROOT} > .row[data-pid='intro-01']")
    row.locator(".row-head .badges").tap(position={"x": 1, "y": 1})
    page.locator("#pbar button[data-act='.act-source']").tap()
    page.wait_for_selector(".bedit .cm-content")
    page.wait_for_timeout(400)
    cell = row.locator(".cell.zh p, .cell.zh .content").first
    box = cell.bounding_box()
    page.touchscreen.tap(box["x"] + 60, box["y"] + 12)
    page.wait_for_timeout(200)
    assert page.evaluate(SPOT)["pos"] > 0 and page.locator("#pbar").is_hidden()
    at = page.evaluate(SPOT)["pos"]
    row.locator("a.pid").tap()
    wait_until(page, "document.querySelector('#toast')?.textContent.includes('已复制 intro-01')")
    page.wait_for_selector("#pbar:not([hidden])")
    assert row.evaluate("(e) => e.classList.contains('p-selected')") and page.evaluate(SPOT)["pos"] == at
    assert not errors
    ctx.close()
