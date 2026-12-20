"""浏览器端：批注全套、批注显示筛选、提交、段落筛选、窗口单键与同一文档多窗口同步（虚构的演示稿件，
临时 state 目录）。"""

from __future__ import annotations

import io
import json
import re
import urllib.request

from PIL import Image
import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout  # noqa: E402
from playwright.sync_api import expect  # noqa: E402
from test_ui_shell import launch, open_shell, ws_state  # noqa: E402

W1 = ".win[data-id=w1]"
W2 = ".win[data-id=w2]"


def row(win: str, pid: str) -> str:
    return f'{win} .doc-root > .row[data-pid="{pid}"]'


def center(page, sel: str) -> None:
    page.evaluate(f"document.querySelector('{sel}').scrollIntoView({{block: 'center'}})")


def notes_api(url: str) -> list[dict]:
    return json.loads(urllib.request.urlopen(url + "api/papers/example/annotations", timeout=30).read())["annotations"]


def set_view(page, win: str, view: str) -> None:
    page.click(f'{win} .win-tools [data-view="{view}"]')


def open_panel(page, win: str = W1) -> str:
    page.click(f"{win} .win-more")
    page.wait_for_selector("#win-menu .menu-app")
    return "#win-menu .menu-app"


def test_note_form_enter_saves_and_ctrl_enter_edits(live, browser):
    """批注表单只有文本框，Enter 保存、Shift+Enter 换行、Ctrl+Enter 编辑保存。"""
    url, *_ = live
    ctx, page, errors = open_shell(browser, url)
    r = row(W1, "res-02")
    center(page, r)
    page.hover(f"{r} .row-head")
    page.click(f"{r} .act-note")
    form = f"{r} .note-editor"
    assert page.locator(f"{form} input, {form} select").count() == 0 and page.locator(f"{form} textarea").count() == 1
    page.type(f"{form} textarea", "第一行")
    page.keyboard.press("Shift+Enter")
    page.type(f"{form} textarea", "第二行")
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{r} .note .note-text")
    assert page.inner_text(f"{r} .note .note-text") == "第一行\n第二行"
    note = next(n for n in notes_api(url) if n["para_id"] == "res-02")
    assert note["lang"] == "auto" and note["category"] == "其他" and note["doc"] == "main"
    page.click(f'{r} .note[data-id="{note["id"]}"] .act-edit')
    page.fill(f"{form} textarea", "改过的批注")
    page.keyboard.press("Control+Enter")
    page.wait_for_selector(f"{r} .note .note-text >> text=改过的批注")
    assert page.locator(f"{r} .note-editor").count() == 0
    # 删除
    page.once("dialog", lambda d: d.accept())
    page.click(f'{r} .note[data-id="{note["id"]}"] .act-delete')
    page.wait_for_selector(f'{r} .note[data-id="{note["id"]}"]', state="detached")
    assert errors == []
    ctx.close()


def select_text(page, win: str) -> dict:
    """在窗口里找第一个没有批注的正文段，选中中文首段里 6 个纯文字字符（同 test_ui 的选区用例）。"""
    return page.evaluate("""(win) => {
      const plain = n => !n.parentElement.closest('.math, .katex, .cite, a, .chip, .unk, .todo') && /^\\s*\\S{6}/.test(n.textContent);
      for (const row of document.querySelectorAll(win + ' .doc-root > .row.block.kind-para')) {
        if (row.hidden || row.querySelector('.note')) continue;
        const p = row.querySelector('.cell.zh .content p');
        if (!p) continue;
        const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT, {acceptNode: n => plain(n) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP});
        const node = walker.nextNode();
        if (!node) continue;
        row.scrollIntoView({block: 'center'});
        const start = node.textContent.search(/\\S/);
        const range = document.createRange();
        range.setStart(node, start);
        range.setEnd(node, start + 6);
        const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
        document.dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
        return {pid: row.dataset.pid, text: range.toString()};
      }
      return null;
    }""", win)


def test_key_c_opens_note_for_current_row_or_selection(live, browser):
    """窗口键 c：没有选区时在当前段（点击的段）开批注框，键不会打进文本框；有选区时批注选区。"""
    url, *_ = live
    ctx, page, errors = open_shell(browser, url)
    set_view(page, W1, "zh")
    r = row(W1, "res-02")
    center(page, r)
    page.click(f"{r} .cell")
    page.keyboard.press("c")
    form = f"{r} .note-editor"
    page.wait_for_selector(form)
    assert page.input_value(f"{form} textarea") == ""
    page.keyboard.type("直接输入")  # 焦点已在文本框
    assert page.input_value(f"{form} textarea") == "直接输入"
    page.fill(f"{form} textarea", "")
    page.keyboard.press("Escape")
    assert page.locator(form).count() == 0
    picked = select_text(page, W1)
    page.keyboard.press("c")
    editor = f'{row(W1, picked["pid"])} .note-editor'
    page.wait_for_selector(editor)
    assert page.inner_text(f"{editor} .ed-quote") == picked["text"]
    page.keyboard.press("Escape")
    assert errors == []
    ctx.close()


def test_selection_note_live_mark_and_two_windows_sync(live, browser):
    """选中文字 →“＋ 批注”→ 编辑时引文实时高亮，
    Esc 取消后移除。同一文档两个窗口，一处新建 / 标已读，另一处同步刷新（段落 DOM id 重复也不串窗口）。"""
    url, *_ = live
    ctx, page, errors = open_shell(browser, url)
    set_view(page, W1, "zh")
    picked = select_text(page, W1)
    assert picked
    page.wait_for_selector("#sel-note:not([hidden])")
    page.click("#sel-note")
    live_mark = f'{row(W1, picked["pid"])} mark.qmark.live'
    page.wait_for_selector(live_mark)
    assert page.inner_text(f'{row(W1, picked["pid"])} .note-editor .ed-quote') == picked["text"]
    page.keyboard.press("Escape")
    assert page.locator("mark.qmark.live").count() == 0

    # 再开一个同一文档的窗口：两窗里同一段的 DOM id 相同
    launch(page, "正文")
    page.wait_for_selector(f"{W2} .doc-root > .row")
    assert page.locator(f'[id="{page.get_attribute(row(W1, picked["pid"]), "id")}"]').count() == 2
    # 在 w1 选区新建批注并保存：w2 的同一段也出现卡片与高亮
    select_text(page, W1)
    page.wait_for_selector("#sel-note:not([hidden])")
    page.click("#sel-note")
    page.fill(f'{row(W1, picked["pid"])} .note-editor textarea', "两窗同步的批注")
    page.keyboard.press("Enter")
    page.wait_for_selector(f'{row(W2, picked["pid"])} .note:has-text("两窗同步的批注")')
    assert page.locator(f'{row(W2, picked["pid"])} mark.qmark').count() >= 1
    assert page.locator(f'{row(W1, picked["pid"])} .note:has-text("两窗同步的批注")').count() == 1
    # 在 w2 标为已读：w1 同一段也变为已读
    r2 = row(W2, picked["pid"])
    center(page, r2)
    page.hover(f"{r2} .row-head")
    page.click(f"{r2} .act-read")
    page.wait_for_selector(f'{row(W1, picked["pid"])}.is-read')
    assert "取消已读" in page.inner_text(f'{row(W1, picked["pid"])} .act-read')
    assert errors == []
    ctx.close()


def test_round_filter_history_reveal_and_persistence(live, browser):
    """批注显示按轮次 / 状态筛选，被筛掉的留一行“历史批注 n”可展开；
    点被隐藏批注的高亮时临时显示卡片，点卡片时高亮进入可见区；筛选记在本浏览器。"""
    url, pid, old, new, _ = live
    ctx, page, errors = open_shell(browser, url)
    set_view(page, W1, "zh")
    r = row(W1, pid)
    center(page, r)
    assert page.locator(f'{W1} .note[data-id="{new}"]').count() == 1
    assert page.locator(f'{W1} .note[data-id="{old}"]').count() == 0
    assert "历史批注 1" in page.inner_text(f"{r} .hist-count")
    assert page.locator(f'{W1} mark.qmark.dim[data-note="{old}"]').count() >= 1
    assert page.is_hidden("#pending-group"), "没有已提交的待处理批注时顶栏不显示"
    page.click(f"{r} .hist-count")
    assert page.locator(f'{W1} .note.hist[data-id="{old}"]').count() == 1
    page.click(f"{r} .hist-count")
    assert page.locator(f'{W1} .note[data-id="{old}"]').count() == 0
    # 点被隐藏批注的高亮：临时显示、提示、卡片在窗口可见区内
    page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop = 0")
    page.click(f'{W1} mark.qmark[data-note="{old}"]')
    page.wait_for_selector(f'{W1} .note[data-id="{old}"]')
    assert "已切换显示" in page.inner_text("#toast")
    page.wait_for_timeout(700)
    body = page.locator(f"{W1} .win-body").bounding_box()
    box = page.locator(f'{W1} .note[data-id="{old}"]').bounding_box()
    assert body["y"] <= box["y"] and box["y"] + box["height"] <= body["y"] + body["height"], (box, body)
    # 反向：点卡片，高亮进入可见区
    page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop = 0")
    page.locator(f'{W1} .note[data-id="{new}"] .note-text').click(force=True)
    page.wait_for_timeout(900)
    mark = page.locator(f'{W1} mark.qmark[data-note="{new}"]').first.bounding_box()
    assert body["y"] <= mark["y"] <= body["y"] + body["height"], mark
    # 面板：全部轮次后无折叠；选择记在 localStorage，重载后保持
    panel = open_panel(page)
    page.select_option(f"{panel} .nv-round", "all")
    assert page.locator(f'{W1} .note[data-id="{old}"]').count() == 1
    assert page.locator(f"{r} .hist-count:not([hidden])").count() == 0
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{W1} .doc-root > .row")
    panel = open_panel(page)
    assert page.eval_on_selector(f"{panel} .nv-round", "el => el.value") == "all"
    assert errors == []
    ctx.close()


def test_thread_followup_accept_and_note_diff(live, browser):
    """对话串：改前 / 改后、再改（追问）、接受。"""
    url, pid, old, new, store = live
    ctx, page, errors = open_shell(browser, url)
    set_view(page, W1, "zh")
    panel = open_panel(page)
    page.select_option(f"{panel} .nv-round", "all")
    page.click(f"{W1} .win-more")
    card = f'{row(W1, pid)} .note[data-id="{old}"]'
    center(page, card)
    assert "措辞" in page.inner_text(card)
    page.click(f"{card} .act-ndiff")
    page.wait_for_selector(f"{card} .note-diff .diff, {card} .note-diff .muted", timeout=60000)
    page.click(f"{card} .act-redo")
    page.fill(f"{card} .followup-form textarea", "还是太长，再压一半")
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{card} .note-child")
    assert "还是太长" in page.inner_text(f"{card} .note-child")
    assert store.get(old)["status"] == "open"
    child = store.list(para_id=pid)[-1]
    assert child["parent_id"] == old
    store.reply(child["id"], "replied", "保留原句", declined=True)
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{W1} .doc-root > .row")
    center(page, card)
    expect(page.locator(f"{card} .note-meta .st-replied")).to_have_text("待确认")
    expect(page.locator(f"{card} .note-child .note-reply .tagchip")).to_have_text("未采纳")
    page.wait_for_selector(f"{card} .act-accept")
    page.click(f"{card} .act-accept")
    page.wait_for_selector(f"{card}.st-closed")
    expect(page.locator(f"{card} .note-child .note-reply .tagchip")).to_have_text("未采纳")
    assert store.get(old)["status"] == "closed" and "已完结" in page.inner_text(card)
    page.locator(card).get_by_role("button", name="撤回完结").click()
    expect(page.locator(f"{card} .note-meta .st-replied")).to_have_text("待确认")
    expect(page.locator(f"{card} .note-child .st-replied")).to_have_text("待确认")
    expect(page.locator(f"{card} .note-child .note-reply .tagchip")).to_have_text("未采纳")
    expect(page.locator(f"{card} .act-edit")).to_have_count(0)
    page.click(f"{card} .act-accept")
    expect(page.locator(f"{card} .act-reopen")).to_be_visible()
    assert errors == []
    ctx.close()


def test_ai_notes_badges_filters_and_awaiting_human_jump(demo_cfg, tmp_path, browser):
    from marglot.server import create_app

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    store = app.state.registry.store("demo")
    first = store.create(para_id="intro-01", text="请确认实验对照组", author="Model A")
    human = store.create(para_id="intro-02", text="请精简这段")
    store.submit_round()
    second = store.create(para_id="intro-03", text="请确认数字口径", author="Model B")
    store.create(para_id="intro-03", text="补充说明", parent_id=second["id"], author="Model C")

    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1600, "height": 960}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url)
        first_card = page.locator(f'{W1} .note[data-id="{first["id"]}"]')
        second_card = page.locator(f'{W1} .note[data-id="{second["id"]}"]')
        awaiting = page.locator("#replied-next")
        expect(first_card.locator(".note-meta .ai-author")).to_have_text("AI · Model A")
        expect(first_card.locator(".note-meta .st-replied")).to_have_text("待确认")
        expect(first_card.get_by_role("button", name="再改")).to_be_visible()
        expect(second_card.locator(".note-child .ai-author")).to_have_text("AI · Model C")
        expect(page.locator("#nv-chip")).to_have_text("待处理 1")
        expect(page.locator(f'{row(W1, "intro-01")} .note-count')).to_have_attribute(
            "title", "1 条批注（待处理 0）；点击展开或收起本段批注",
        )
        expect(awaiting).to_have_text("待确认 2")

        page.click("#pending-next")
        expect(page.locator(f'{W1} .note.active')).to_have_attribute("data-id", str(human["id"]))
        first_card.locator(".note-text").click()
        for note in (second, first, second):
            awaiting.click()
            expect(page.locator(f'{W1} .note.active')).to_have_attribute("data-id", str(note["id"]))

        second_card.get_by_role("button", name="接受").click()
        expect(awaiting).to_have_text("待确认 1")
        expect(second_card.locator(".note-child.st-closed")).to_be_visible()
        expect(page.locator("#nv-chip")).to_have_text("待处理 1")

        launch(page, "批注列表", keyboard=False)
        expect(page.locator('.nl-status option:not([value=""])')).to_have_text(["待处理", "待确认", "已完结"])
        page.select_option(".nl-round", "all")
        for label in ("待处理", "已完结", "待确认"):
            page.select_option(".nl-status", label=label)
            expect(page.locator(".nl-count")).to_have_text("1 条")
            expect(page.locator(".nl-item .chip").first).to_have_text(label)
        expect(page.locator(".nl-item")).to_have_count(1)
        expect(page.locator(".nl-item .ai-author")).to_have_text("AI · Model A")
        page.locator(".nl-item").click()
        first_card.get_by_role("button", name="接受").click()
        expect(awaiting).to_be_hidden()
        expect(page.locator("#nv-chip")).to_have_text("待处理 1")
        assert store.get(first["id"])["status"] == "closed"
        page.select_option(".nl-status", "closed")
        expect(page.locator(".nl-count")).to_have_text("2 条")
        page.locator(f'.nl-reopen[data-id="{first["id"]}"]').click()
        expect(page.locator(".nl-count")).to_have_text("1 条")
        expect(awaiting).to_have_text("待确认 1")
        expect(first_card.locator(".note-meta .st-replied")).to_have_text("待确认")
        assert store.get(first["id"])["status"] == "open"
        expect(first_card.locator(".act-edit")).to_have_count(0)
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)


def test_deleted_heading_note_can_be_reached_and_accepted(demo_cfg, tmp_path, browser):
    """标题删除后，历史、列表和待办导航仍能打开原串。跨段批注只挂在保留的段落。"""
    from marglot.server import create_app

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    store = app.state.registry.store("demo")
    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1440, "height": 720}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url)
        heading = page.locator(row(W1, "intro-00"))
        heading.hover()
        heading.locator(".act-note").click()
        heading.locator("textarea").fill("去掉引言标题")
        page.keyboard.press("Enter")
        expect(heading.locator(".note-text")).to_have_text("去掉引言标题")
        aid = int(heading.locator(".note").get_attribute("data-id"))
        store.update(aid, quote="引言")
        cross = store.create(para_id="intro-00", para_ids=["intro-01"], text="保留首段")
        store.submit_round()
        store.reply(aid, "replied", "已去掉标题", reply_by="AI")
        expect(page.locator(".orphan-notes")).to_have_count(0)
        manuscript = demo_cfg.paper("demo").manuscript
        for base in (manuscript, manuscript / "zh"):
            path = base / "sections/intro.tex"
            source = path.read_text()
            path.write_text(source[source.index("%%¶ intro-01"):])
        page.reload()
        section = page.locator(f"{W1} .orphan-notes")
        expect(section.locator("h3")).to_have_text("原段落已删除的批注（1）")
        expect(section.locator(".hist-count")).to_contain_text("历史批注 1")
        expect(page.locator(f'{row(W1, "intro-01")} .note')).to_have_attribute("data-id", str(cross["id"]))
        expect(page.locator("#replied-next")).to_have_text("待确认 1")
        page.click("#replied-next")
        card = section.locator(f'.note[data-id="{aid}"]')
        expect(card.locator(".note-origin")).to_contain_text("原段落已删除 · intro-00")
        expect(card.locator("blockquote")).to_have_text("引言")
        expect(card.locator(".note-reply")).to_contain_text("已去掉标题")
        expect(card).to_be_in_viewport()

        page.keyboard.press("n")
        expect(card).to_be_hidden()
        launch(page, "批注列表", keyboard=False)
        page.select_option(".nl-round", "prev")
        item = page.locator(f'.nl-item[data-id="{aid}"]')
        expect(item).to_contain_text("原段落已删除")
        item.click()
        expect(section.locator(".note.active.flash")).to_have_attribute("data-id", str(aid))
        expect(card).to_be_in_viewport()
        card.locator(".act-redo").click()
        card.locator("textarea").fill("首段还在吗？")
        page.keyboard.press("Enter")
        expect(page.locator("#nv-chip")).to_have_text("待处理 2")
        expect(card.locator(".note-child")).to_contain_text("首段还在吗？")
        page.click("#pending-next")
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(cross["id"]))
        page.keyboard.press("Shift+KeyK")
        expect(section.locator(".note.active")).to_be_visible()
        page.keyboard.press("Shift+KeyJ")
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(cross["id"]))
        page.click("#submit-round")
        page.click("#submit-list .sl-jump")
        expect(section.locator(".note.active.flash")).to_be_in_viewport()
        store.reply(store.thread(aid)[-1]["id"], "replied", "首段已保留")
        page.reload()
        page.click("#replied-next")
        expect(card.locator(".note-child .note-reply")).to_contain_text("首段已保留")
        card.locator(".act-accept").click()
        expect(page.locator("#replied-next")).to_be_hidden()
        assert {n["status"] for n in store.thread(aid)} == {"closed"}
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)


def test_cross_paragraph_selection_and_no_tag_picker(live, browser):
    """跨段引文；批注框只有文本框，没有分类标签选项（离线草稿见 test_ui_apps）。"""
    url, *_, store = live
    ctx, page, errors = open_shell(browser, url)
    set_view(page, W1, "zh")
    pids = page.evaluate(f"""(() => {{ const rows = [...document.querySelectorAll('{W1} .doc-root > .row.kind-para:not([hidden])')];
        for (let i = 0; i + 1 < rows.length; i++) if (rows[i].nextElementSibling === rows[i+1] && !rows[i].querySelector('.note') &&
          rows[i].querySelector('.cell.zh .content') && rows[i+1].querySelector('.cell.zh .content')) return [rows[i].dataset.pid, rows[i+1].dataset.pid];
        return null; }})()""")
    a, b = pids
    page.evaluate(f"""(() => {{ const x = document.querySelector('{row(W1, a)} .cell.zh .content');
        const y = document.querySelector('{row(W1, b)} .cell.zh .content');
        x.scrollIntoView({{block: 'center'}});
        getSelection().setBaseAndExtent(x.firstChild || x, 0, y, y.childNodes.length);
        document.dispatchEvent(new Event('selectionchange')); }})()""")
    page.wait_for_selector("#sel-note:not([hidden])", timeout=3000)
    page.click("#sel-note")
    form = f"{row(W1, a)} .note-editor"
    page.wait_for_selector(form)
    assert "跨 2 段" in page.inner_text(f"{form} .ed-span")
    assert page.locator(f"{form} button[data-tag]").count() == 0
    page.fill(f"{form} textarea", "跨段批注")
    page.keyboard.press("Enter")
    page.wait_for_selector(f'{row(W1, a)} .note:has-text("跨段批注") .chip.span')
    sent = [n for n in store.list() if n["text"] == "跨段批注"]
    assert len(sent) == 1 and sent[0]["para_ids"] == [a, b] and not sent[0]["tags"]
    assert errors == []
    ctx.close()


def test_save_retries_with_same_request_id(live, browser):
    """保存遇到网络失败时用同一个请求 ID 重试，服务端不重复建批注。"""
    url, pid, *_ = live
    ctx, page, errors = open_shell(browser, url)
    seen = []

    def handle(route):
        req = route.request
        if req.method == "POST" and req.url.endswith("/annotations"):
            seen.append(req.post_data_json["client_request_id"])
            if len(seen) == 1:
                route.abort()
                return
        route.continue_()

    page.route("**/api/papers/*/annotations", handle)
    r = row(W1, pid)
    center(page, r)
    page.hover(f"{r} .row-head")
    page.click(f"{r} .act-note")
    page.fill(f"{r} textarea[name=text]", "重试测试批注")
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{W1} .note:has-text('重试测试批注')")
    assert len(seen) == 2 and seen[0] == seen[1]
    page.wait_for_timeout(500)
    assert page.locator(f"{W1} .note:has-text('重试测试批注')").count() == 1
    ctx.close()


def test_changed_filter_chips_and_clear(live, browser):
    """段落筛选的小标签与“本轮修改”。"""
    url, *_ = live
    ctx, page, errors = open_shell(browser, url)
    total = page.locator(f"{W1} .doc-root > .row.block").count()
    panel = open_panel(page)
    page.select_option(f'{panel} [data-f="changed"]', "zh")
    shown_zh = page.locator(f"{W1} .doc-root > .row.block:not([hidden])").count()
    page.select_option(f'{panel} [data-f="changed"]', "any")
    shown_any = page.locator(f"{W1} .doc-root > .row.block:not([hidden])").count()
    assert shown_zh <= shown_any < total
    page.select_option(f'{panel} [data-f="notes"]', "any")
    page.mouse.click(400, 600)  # 点面板外关闭
    assert page.locator("#win-menu .menu-app").count() == 0
    chips = page.locator(f"{W1} .doc-chips .chip-f").all_inner_texts()
    assert chips[0].startswith("本轮修改") and chips[1].startswith("有批注")
    assert "显示" in page.inner_text(f"{W1} .doc-chips .f-summary")
    assert page.is_visible(f"{W1} .win-more.filtered")
    assert "已筛选" in page.get_attribute(f"{W1} .win-more", "aria-label")
    page.click(f'{W1} .doc-chips .chip-f[data-filter="changed"] button')
    assert page.locator(f"{W1} .doc-chips .chip-f").count() == 1
    panel = open_panel(page)
    assert page.eval_on_selector(f'{panel} [data-f="changed"]', "el => el.value") == ""
    page.click(f"{panel} .f-clear")
    assert page.is_visible(panel) and page.is_disabled(f"{panel} .f-clear")
    assert not page.locator(".win-more.filtered").count()
    assert page.is_hidden(f"{W1} .doc-chips") and page.locator(f"{W1} .doc-root > .row.block[hidden]").count() == 0
    assert errors == []
    ctx.close()


def test_submit_dialog_lists_round_and_jumps(live, browser):
    """“提交批注 (n)”：对话框列出本轮批注，点一条跳过去。"""
    url, pid, old, new, store = live
    ctx, page, errors = open_shell(browser, url)
    count = len([n for n in store.list() if n["round"] == store.rounds()[-1]["round"]])
    assert page.inner_text("#submit-round") == f"提交批注 ({count})"
    page.click("#submit-round")
    page.wait_for_selector("#submit-dialog[open]")
    assert f"（{count} 条）" in page.inner_text("#submit-title")
    text = page.inner_text("#submit-list")
    assert "本轮批注" in text and f"#{new}" in text and "待处理" in text and pid in text
    page.evaluate(f"document.querySelector('{W1} .win-body').scrollTop = 0")
    page.click(f'#submit-list .sl-jump[data-dom="p-{pid}"]')
    assert page.evaluate("document.querySelector('#submit-dialog').open") is False
    page.wait_for_selector(f"{row(W1, pid)}.flash")
    body = page.locator(f"{W1} .win-body").bounding_box()
    box = page.locator(row(W1, pid)).bounding_box()
    assert body["y"] - 50 <= box["y"] <= body["y"] + body["height"]
    assert errors == []
    ctx.close()


def test_window_keys_only_reach_focused_window(live, browser):
    """j 没有待确认、Shift+J 没有待处理时提示；输入框里不触发快捷键；单键只发给焦点窗口，mainMod 组合不被当成单键。"""
    url, pid, old, _, store = live
    if store.get(old)["status"] == "replied":
        store.accept(old)
    ctx, page, errors = open_shell(browser, url)
    page.keyboard.press("j")
    page.wait_for_timeout(200)
    assert "没有待确认" in page.inner_text("#toast")
    page.evaluate("document.querySelector('#toast').hidden = true")
    page.keyboard.press("Shift+KeyJ")
    page.wait_for_timeout(200)
    assert "没有待处理" in page.inner_text("#toast")
    launch(page, "正文")
    page.wait_for_selector(f"{W2} .doc-root > .row")
    assert ws_state(page)["focus"] == "w2"
    page.evaluate("document.querySelectorAll('.row.flash').forEach(e => e.classList.remove('flash'))")
    page.keyboard.press("u")
    page.wait_for_selector(f"{W2} .doc-root > .row.flash")
    assert page.locator(f"{W1} .doc-root > .row.flash").count() == 0
    # Alt+J 是窗口管理（焦点向下：这里没有下方窗口），不触发窗口单键 j
    page.evaluate("document.querySelector('#toast').hidden = true")
    page.keyboard.press("Alt+KeyJ")
    page.wait_for_timeout(200)
    assert page.is_hidden("#toast")
    # 输入框里不拦截：在批注框里打 u、j 照常输入
    r = row(W2, pid)
    center(page, r)
    page.hover(f"{r} .row-head")
    page.click(f"{r} .act-note")
    page.type(f"{r} .note-editor textarea", "ujkp")
    assert page.input_value(f"{r} .note-editor textarea") == "ujkp"
    page.keyboard.press("Escape")
    # n：收起全部批注，段落旁显示“批注 n”，点它单独展开
    page.click(f"{W2} .win-title")
    page.keyboard.press("n")
    assert page.evaluate("document.body.classList.contains('notes-collapsed')")
    assert page.is_visible(f"{r} .note-count") and not page.is_visible(f"{r} .note")
    page.click(f"{r} .note-count")
    assert page.is_visible(f"{r} .note")
    page.keyboard.press("n")
    assert errors == []
    ctx.close()


def test_title_drag_clears_and_blocks_text_selection(rich_url, browser):
    """拖标题栏时正文不出现选区：拖动开始时清掉已有选区，拖动期间不产生新选区。"""
    ctx, page, errors = open_shell(browser, rich_url, paper="demo")
    launch(page, "补充材料")
    page.wait_for_selector(f"{W2} .doc-root > .row")
    select_text(page, W1)
    assert page.evaluate("getSelection().toString().length") > 0
    page.wait_for_timeout(300)
    head = page.locator(f"{W2} .win-title").bounding_box()
    t = page.locator(W1).bounding_box()
    page.mouse.move(head["x"] + 8, head["y"] + head["height"] / 2)
    page.mouse.down()
    page.mouse.move(t["x"] + 60, t["y"] + 300, steps=12)
    page.mouse.move(t["x"] + 300, t["y"] + 500, steps=12)
    assert page.evaluate("getSelection().toString()") == ""
    page.mouse.up()
    assert page.evaluate("getSelection().toString()") == ""
    assert errors == []
    ctx.close()


def test_far_note_jump_lands_on_quote_after_lazy_render(live, browser):
    """从文档顶部点很远处的批注：沿途公式与图渲染后变高，引文仍要落在窗口里（落地后跟着版面校正）。"""
    url, *_, store = live
    doc = json.loads(urllib.request.urlopen(url + "api/papers/example/document", timeout=60).read())
    for r in reversed(doc["rows"]):
        if r.get("type") == "block" and r.get("kind") == "para" and r["cells"].get("zh") and 'class="math' not in r["cells"]["zh"]["html"]:
            text = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", r["cells"]["zh"]["html"]))
            if len(text) > 30:
                break
    note = store.create(para_id=r["id"], lang="zh", quote=text[:10], text="远处的批注")
    ctx, page, errors = open_shell(browser, url)
    try:
        card = f'{W1} .note[data-id="{note["id"]}"] .note-text'
        page.wait_for_selector(card, state="attached")
        page.evaluate(f"document.querySelector('{W1} .doc-root').parentElement.scrollTop = 0")
        page.wait_for_timeout(500)
        page.evaluate(f"document.querySelector('{card}').click()")
        page.wait_for_timeout(2500)
        box = page.evaluate(f"""() => {{
            const s = document.querySelector('{W1} .doc-root').parentElement.getBoundingClientRect();
            const m = document.querySelector('{W1} .qmark.active').getBoundingClientRect();
            return [m.top - s.top, s.height];
        }}""")
        assert 0 <= box[0] <= box[1] - 20, box
        assert not errors
    finally:
        store.delete(note["id"])
        ctx.close()


def test_doc_menu_keyboard_and_independent_filters(fresh_review, browser):
    url, pid, *_ = fresh_review
    ctx, page, errors = open_shell(browser, url, reduced_motion="reduce")
    page.evaluate("Tiling.open({app:'doc',state:{pid:'example',doc:'main'}})")
    page.wait_for_selector(f"{W2} .doc-root > .row")
    page.click(f"{W1} .win-head", button="right")
    menu = page.locator("#win-menu")
    assert menu.locator(".menu-app h4").all_inner_texts() == ["显示", "筛选"]
    assert not menu.locator("[data-pref], .rail-place, .ev-overview-btn, .doc-display [data-f]").count()
    assert menu.locator(".doc-filters [data-f]").evaluate_all("els => els.map(e => e.dataset.f)") == [
        "unread", "changed", "notes", "evidence",
    ]
    menu.locator(".nv-round").select_option("all")
    menu.locator(".nv-status").select_option("closed")
    assert not page.locator(f"{W1} .row.block[hidden]").count()
    assert not page.locator(".win-more.filtered").count()
    menu.locator(".base-select").focus()
    page.keyboard.press("ArrowDown")
    assert menu.locator(".f-diff:focus").count() == 1
    page.keyboard.press("Space")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Space")
    assert menu.locator(".f-diff").is_checked() and not menu.locator(".skel-margin-on").is_checked()
    assert page.locator(f"{W1} .skel-margin-off").count() and not page.locator(f"{W2} .skel-margin-off").count()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Space")
    assert menu.locator('[data-f="unread"]').is_checked()
    menu.locator('[data-f="notes"]').select_option("replied")
    assert page.is_visible(row(W1, pid)) and page.locator(f"{W1} .row.block[hidden]").count()
    assert "有待确认批注" in page.inner_text(f"{W1} .doc-chips")
    assert page.is_visible(f"{W1} .win-more.filtered") and not page.locator(f"{W2} .win-more.filtered").count()
    assert menu.is_visible()
    menu.locator(".f-clear").press("Space")
    assert menu.is_visible() and not page.locator(".win-more.filtered").count()
    assert menu.locator(".nv-round").input_value() == "all" and menu.locator(".nv-status").input_value() == "closed"
    assert menu.locator(".f-diff").is_checked() and not menu.locator(".skel-margin-on").is_checked()
    menu.locator(".nv-reset").click()
    assert menu.locator(".nv-round").input_value() == "focus" and menu.locator(".nv-status").input_value() == ""
    page.keyboard.press("Escape")
    assert menu.is_hidden() and page.locator(f"{W1} .win-more:focus").count() == 1
    assert not errors
    ctx.close()


def test_reopen_busy_failure_and_retry(demo_cfg, tmp_path, browser):
    """两窗重复点击只发一次请求。失败后保留原卡，重试后两窗和刷新结果一致。"""
    from marglot.server import create_app

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    store = app.state.registry.store("demo")
    nid = store.create(para_id="intro-01", quote="并排阅读", text="请解释如何对齐")["id"]
    store.reply(nid, "replied", "按编号对应")
    store.accept(nid)
    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1600, "height": 900})
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url, wait_until="networkidle")
        page.evaluate("Tiling.open({app:'doc',state:{pid:'demo',doc:'main'}})")
        first = page.locator(f"{W1} .act-reopen")
        second = page.locator(f"{W2} .act-reopen")
        expect(second).to_be_visible()
        requests = []
        route = "**/papers/demo/notes"
        page.route(route, lambda r: requests.append(r))
        with page.expect_request(route):
            first.click()
        expect(first).to_be_disabled()
        second.click()
        assert len(requests) == 1
        assert requests[0].request.post_data_json == {"action": "reopen", "id": nid, "source": "doc", "target": {}}
        requests[0].fulfill(status=409, json={"detail": "暂时不能撤回"})
        expect(page.locator("#toast")).to_contain_text("暂时不能撤回")
        expect(first).to_be_enabled()
        assert store.get(nid)["status"] == "closed"
        with page.expect_request(route):
            second.click()
        assert len(requests) == 2
        requests[1].continue_()
        for window in (W1, W2):
            expect(page.locator(f"{window} .act-accept")).to_be_visible()
            expect(page.locator(f"{window} .note-reply")).to_contain_text("按编号对应")
        page.reload(wait_until="networkidle")
        expect(page.locator(f"{W1} .note-meta .st-replied")).to_have_text("待确认")
        assert store.get(nid)["status"] == "replied"
        assert not errors
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)


def _count_red_caret_pixels(locator) -> int:
    img = Image.open(io.BytesIO(locator.screenshot(caret="initial"))).convert("RGB")
    pixels = img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata()
    return sum(1 for r, g, b in pixels if r >= 200 and g <= 60 and b <= 60)


def _assert_visible_caret(page, editor, typed: str, *, expected_value: str | None = None) -> int:
    expect(editor).to_be_focused()
    assert editor.evaluate("el => document.activeElement === el")
    sel_type = page.evaluate("() => window.getSelection()?.type || ''")
    assert sel_type != "None", f"Expected active FrameSelection, got {sel_type!r}"
    red_pixels = _count_red_caret_pixels(editor)
    assert red_pixels > 0, f"Expected visible red caret pixels > 0, got {red_pixels}"
    page.keyboard.type(typed)
    expect(editor).to_have_value(typed if expected_value is None else expected_value)
    return red_pixels


def _drag_select_zh(page, pid: str, start: int = 1, length: int = 5) -> str:
    r = row(W1, pid)
    center(page, r)
    info = page.evaluate(
        """([sel, start, length]) => {
            const p = document.querySelector(sel + ' .cell.zh .content p');
            const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
            const node = walker.nextNode();
            const range = document.createRange();
            range.setStart(node, start);
            range.setEnd(node, start + length);
            const rect = range.getBoundingClientRect();
            return {
                x1: rect.left + 1,
                x2: rect.right - 1,
                y: rect.top + rect.height / 2,
                text: range.toString(),
            };
        }""",
        [r, start, length],
    )
    page.mouse.move(info["x1"], info["y"])
    page.mouse.down()
    page.mouse.move(info["x2"], info["y"], steps=10)
    page.mouse.up()
    page.wait_for_selector("#sel-note:not([hidden])")
    picked = page.evaluate("() => window.getSelection().toString().trim()")
    assert picked, info
    return picked


def test_note_entrypoints_place_visible_caret_in_textarea(demo_cfg, tmp_path, browser):
    """划词按钮、KeyC、段头 + 批注、编辑与再改均应把可见输入光标置入目标文本框。"""
    from marglot.server import create_app

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    store = app.state.registry.store("demo")
    editable_note = store.create(para_id="intro-04", text="原文内容")
    replied_note = store.create(para_id="intro-04", text="待确认的旧批注")
    store.reply(replied_note["id"], "replied", "已修改，请确认")

    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1600, "height": 960}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url, wait_until="networkidle")
        page.wait_for_selector(f"{W1} .doc-root > .row")
        page.add_style_tag(content="textarea { caret-color: #ff0000 !important; }")
        launch(page, "目录", keyboard=False)
        page.wait_for_selector(W2)
        page.evaluate("Tiling.run('select', 'w1')")
        set_view(page, W1, "zh")

        r1 = row(W1, "intro-01")
        r4 = row(W1, "intro-04")
        editor1 = page.locator(f"{r1} .note-editor textarea")

        # 1. 真实鼠标拖选正文 → 先切 WM 焦点到目录窗 w2 → 点悬浮 #sel-note
        picked = _drag_select_zh(page, "intro-01")
        page.evaluate("Tiling.run('select', 'w2')")
        expect(page.locator(W2)).to_have_class(re.compile(r"\bfocused\b"))
        page.click("#sel-note")
        expect(page.locator(W1)).to_have_class(re.compile(r"\bfocused\b"))
        expect(page.locator("#sel-note")).to_be_hidden()
        expect(page.locator(f"{r1} .note-editor .ed-quote")).to_contain_text(picked)
        _assert_visible_caret(page, editor1, "悬浮按钮输入")
        page.locator(f"{r1} .note-editor").get_by_role("button", name="取消").click()
        expect(page.locator(f"{r1} .note-editor")).to_have_count(0)

        # 2. 真实鼠标拖选文字 → 按 KeyC
        picked = _drag_select_zh(page, "intro-01")
        page.keyboard.press("c")
        expect(page.locator("#sel-note")).to_be_hidden()
        expect(page.locator(f"{r1} .note-editor .ed-quote")).to_contain_text(picked)
        _assert_visible_caret(page, editor1, "快捷键输入")
        page.locator(f"{r1} .note-editor").get_by_role("button", name="取消").click()
        expect(page.locator(f"{r1} .note-editor")).to_have_count(0)

        # 3. 真实鼠标拖选文字 → 点击段头 + 批注（.act-note）
        picked = _drag_select_zh(page, "intro-01")
        page.hover(f"{r1} .row-head")
        page.click(f"{r1} .act-note")
        expect(page.locator("#sel-note")).to_be_hidden()
        expect(page.locator(f"{r1} .note-editor .ed-quote")).to_contain_text(picked)
        _assert_visible_caret(page, editor1, "选区段头输入")
        page.locator(f"{r1} .note-editor").get_by_role("button", name="取消").click()
        expect(page.locator(f"{r1} .note-editor")).to_have_count(0)

        # 4. 无选区点击段头 + 批注（.act-note）
        page.evaluate("() => window.getSelection().removeAllRanges()")
        page.hover(f"{r1} .row-head")
        page.click(f"{r1} .act-note")
        _assert_visible_caret(page, editor1, "无选区段头输入")
        page.locator(f"{r1} .note-editor").get_by_role("button", name="取消").click()
        expect(page.locator(f"{r1} .note-editor")).to_have_count(0)

        # 5. 点击已有批注的编辑（.act-edit），校验光标在末尾且可接着末尾追加打字
        center(page, r4)
        page.click(f'{r4} .note[data-id="{editable_note["id"]}"] .act-edit')
        editor4 = page.locator(f"{r4} .note-editor textarea")
        expect(editor4).to_be_focused()
        assert editor4.evaluate("el => [el.selectionStart, el.selectionEnd, el.value.length]") == [4, 4, 4]
        _assert_visible_caret(page, editor4, "追加", expected_value="原文内容追加")
        page.locator(f"{r4} .note-editor").get_by_role("button", name="取消").click()
        expect(page.locator(f"{r4} .note-editor")).to_have_count(0)

        # 6. 点击待确认批注的再改（.act-redo）
        page.click(f'{r4} .note[data-id="{replied_note["id"]}"] .act-redo')
        followup = page.locator(f'{r4} .note[data-id="{replied_note["id"]}"] .followup-form textarea')
        _assert_visible_caret(page, followup, "追问输入")
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)


def test_replied_notes_prev_next_shortcuts_bar_and_remap(demo_cfg, tmp_path, browser):
    """待确认（j/k）与待处理（Shift+J/K）批注：前后循环、顶栏双向按钮、输入框不误触发、帮助列出与改键、全部接受后隐藏并提示。"""
    from marglot.server import create_app

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    store = app.state.registry.store("demo")
    r1 = store.create(para_id="intro-01", text="第一条待确认")
    r2 = store.create(para_id="intro-02", text="第二条待确认")
    open_note = store.create(para_id="intro-03", text="已提交待处理")
    r3 = store.create(para_id="intro-04", text="第三条待确认")
    store.submit_round()
    for note, reply in ((r1, "已改第一条"), (r2, "已改第二条"), (r3, "已改第三条")):
        store.reply(note["id"], "replied", reply)

    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1600, "height": 960}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(url, wait_until="networkidle")
        page.wait_for_selector(f"{W1} .doc-root > .row")

        expect(page.locator("#replied-group")).to_be_visible()
        expect(page.locator("#replied-next")).to_have_text("待确认 3")
        expect(page.locator("#nv-chip")).to_have_text("待处理 1")

        # j（KeyJ）向下循环 1 -> 2 -> 3 -> 1（跳过 open 批注）
        for idx, note in ((1, r1), (2, r2), (3, r3), (1, r1)):
            page.keyboard.press("KeyJ")
            expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(note["id"]))
            expect(page.locator("#toast")).to_have_text(f"待确认 {idx}/3：#{note['id']}")

        # k（KeyK）向上循环 1 -> 3 -> 2 -> 1
        for idx, note in ((3, r3), (2, r2), (1, r1)):
            page.keyboard.press("KeyK")
            expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(note["id"]))
            expect(page.locator("#toast")).to_have_text(f"待确认 {idx}/3：#{note['id']}")

        # 顶栏待确认按钮：#replied-down 下一条、#replied-prev 上一条、#replied-next 下一条
        page.click("#replied-down")
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(r2["id"]))
        expect(page.locator("#toast")).to_have_text(f"待确认 2/3：#{r2['id']}")
        page.click("#replied-prev")
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(r1["id"]))
        expect(page.locator("#toast")).to_have_text(f"待确认 1/3：#{r1['id']}")
        page.click("#replied-next")
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(r2["id"]))
        expect(page.locator("#toast")).to_have_text(f"待确认 2/3：#{r2['id']}")

        # Shift+J / Shift+K 与顶栏 #pending-next / #pending-prev 跳转到已提交的待处理批注
        for trigger in (
            lambda: page.keyboard.press("Shift+KeyJ"),
            lambda: page.keyboard.press("Shift+KeyK"),
            lambda: page.click("#pending-next"),
            lambda: page.click("#pending-prev"),
        ):
            page.evaluate("document.querySelector('#toast').hidden = true")
            trigger()
            expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(open_note["id"]))
            expect(page.locator("#toast")).to_have_text(f"待处理 1/1：#{open_note['id']}")

        # 切回待确认 r2，便于后续验证输入框不触发与改键
        page.click(f'{W1} .note[data-id="{r2["id"]}"] .note-text')
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(r2["id"]))

        # 批注输入框内输入 j / k / Shift+J / Shift+K 正常录入 "jkJK" 且不触发跳转
        para1 = row(W1, "intro-01")
        center(page, para1)
        page.hover(f"{para1} .row-head")
        page.click(f"{para1} .act-note")
        editor = page.locator(f"{para1} .note-editor textarea")
        expect(editor).to_be_focused()
        page.keyboard.press("KeyJ")
        page.keyboard.press("KeyK")
        page.keyboard.press("Shift+KeyJ")
        page.keyboard.press("Shift+KeyK")
        expect(editor).to_have_value("jkJK")
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(r2["id"]))
        page.locator(f"{para1} .note-editor").get_by_role("button", name="取消").click()
        expect(page.locator(f"{para1} .note-editor")).to_have_count(0)

        # 打开帮助窗口（?）核对 app:KeyJ/KeyK 与 app:Shift+KeyJ/Shift+KeyK，并验证自定义改键
        page.keyboard.press("Shift+Slash")
        help_pane = page.locator(".help-pane")
        expect(help_pane).to_be_visible()
        expect(help_pane.locator('dt[data-id="app:KeyJ"]')).to_be_visible()
        expect(help_pane.locator('dt[data-id="app:KeyK"]')).to_be_visible()
        expect(help_pane.locator('dt[data-id="app:Shift+KeyJ"]')).to_be_visible()
        expect(help_pane.locator('dt[data-id="app:Shift+KeyK"]')).to_be_visible()
        page.click('.win:has(.help-pane) [data-wm="close"]')
        expect(help_pane).to_have_count(0)

        page.evaluate("Tiling.env.keymap.set('app:KeyK', ['KeyM'])")
        page.keyboard.press("KeyK")
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(r2["id"]))
        page.keyboard.press("KeyM")
        expect(page.locator(f"{W1} .note.active")).to_have_attribute("data-id", str(r1["id"]))
        expect(page.locator("#toast")).to_have_text(f"待确认 1/3：#{r1['id']}")
        page.evaluate("Tiling.env.keymap.set('app:KeyK', ['KeyK'])")

        # 接受全部 3 条待确认批注后，#replied-group 与 #replied-next 隐藏，按 j / k 给出提示
        for note in (r1, r2, r3):
            card = page.locator(f'{W1} .note[data-id="{note["id"]}"]')
            card.locator(".act-accept").click()
            expect(card).to_have_class(re.compile(r"\bst-closed\b"))
        expect(page.locator("#replied-group")).to_be_hidden()
        expect(page.locator("#replied-next")).to_be_hidden()

        page.keyboard.press("KeyJ")
        expect(page.locator("#toast")).to_have_text("没有待确认的批注")
        page.evaluate("document.querySelector('#toast').hidden = true")
        page.keyboard.press("KeyK")
        expect(page.locator("#toast")).to_have_text("没有待确认的批注")
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=10)
