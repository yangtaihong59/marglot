"""浏览器端：文档窗口的批注旁注（doc-rail.js）。宽窗口下卡片在正文右侧、与引文同高、连线两端落在引文与卡片上，
多张卡片不重叠；窄窗口退回段后；设置里切换“批注位置”生效并被记住；旁注里回复（再改）、接受照常。
只用 tests/fixtures/demo-repo 的虚构稿件与临时 state 里的虚构批注。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, tbl, wait_until  # noqa: E402

from marglot.server import create_app  # noqa: E402

W1 = ".win[data-id=w1]"
ROOT = f"{W1} .doc-root"


@pytest.fixture
def demo(demo_cfg, tmp_path):
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    ids = {
        "quoted": store.create(para_id="intro-04", lang="zh", quote="稳定的编号", text="引文批注")["id"],
        "a": store.create(para_id="intro-01", text="同段第一条")["id"],
        "b": store.create(para_id="intro-01", lang="zh", quote="并排阅读", text="同段第二条")["id"],
    }
    store.reply(ids["a"], "replied", "已改")
    server, thread, url = serve(app)
    yield url, ids
    server.should_exit = True
    thread.join(timeout=10)


def open_doc(browser, url, width=1600, ctx=None):
    ctx = ctx or browser.new_context(viewport={"width": width, "height": 900})
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + "?paper=demo", wait_until="networkidle")
    page.wait_for_selector(f"{ROOT} .note")
    return ctx, page, errors


def card_geometry(page, nid: int) -> dict:
    """卡片、所在段正文、引文与连线的位置（视口坐标）。"""
    return page.evaluate("""([root, id]) => {
        const r = document.querySelector(root);
        const card = r.querySelector(`.note[data-id="${id}"]`);
        const row = card.closest('.row');
        const rect = (el) => { const b = el.getBoundingClientRect(); return { left: b.left, right: b.right, top: b.top, bottom: b.bottom }; };
        const mark = r.querySelector(`mark.qmark[data-note="${id}"]`);
        const path = r.querySelector(`.rail-lines path[data-key="${id}"]:not(.leg)`);
        const leg = r.querySelector(`.rail-lines path.leg[data-key="${id}"]`);
        const pt = (el, len) => { const p = el.getPointAtLength(len); const svg = el.ownerSVGElement.getBoundingClientRect(); return { x: p.x + svg.left, y: p.y + svg.top }; };
        const line = mark && mark.getClientRects()[0];
        return { card: rect(card), cells: rect(row.querySelector('.cells, .heading-cells')),
                 markLine: line && { right: line.right, bottom: line.bottom, top: line.top },
                 start: path && pt(path, 0), end: path && pt(path, path.getTotalLength()),
                 quoteEnd: path && pt(leg || path, 0), strong: !!path && path.classList.contains('strong') };
    }""", [ROOT, nid])


def wait_side(page, on: bool) -> None:
    wait_until(page, f"document.querySelector('{ROOT}').classList.contains('notes-side') === {str(on).lower()}")
    page.wait_for_timeout(120)  # 等一帧排版


def test_side_cards_align_and_connect(demo, browser):
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    for view in ("dual", "zh"):
        page.click(f'{W1} .win-tools [data-view="{view}"]')
        wait_side(page, True)
        quoted = card_geometry(page, ids["quoted"])
        # 卡片在正文右侧（整行之外），与引文同高；线从引文第一行末端到卡片左缘
        assert quoted["card"]["left"] > quoted["cells"]["right"] + 20
        assert abs(quoted["card"]["top"] - quoted["markLine"]["top"]) < 2
        # 双栏的中文引文：平时线从段落右缘起，引文到右缘的一段只在焦点时显示
        assert abs(quoted["quoteEnd"]["x"] - quoted["markLine"]["right"]) < 1.5
        assert abs(quoted["quoteEnd"]["y"] - quoted["markLine"]["bottom"]) < 1.5
        assert abs(quoted["start"]["y"] - quoted["markLine"]["bottom"]) < 1.5
        if view == "zh":
            assert abs(quoted["start"]["x"] - quoted["markLine"]["right"]) < 1.5
        assert quoted["card"]["left"] - 8 < quoted["end"]["x"] <= quoted["card"]["left"]
        assert quoted["card"]["top"] < quoted["end"]["y"] < quoted["card"]["bottom"]
        # 同段两张卡片不重叠：后一张依次下推；无引文的那张连到段落右缘
        a, b = card_geometry(page, ids["a"]), card_geometry(page, ids["b"])
        first, second = sorted([a, b], key=lambda g: g["card"]["top"])
        assert second["card"]["top"] >= first["card"]["bottom"] + 8
        assert abs(a["start"]["x"] - (a["cells"]["right"] + 6)) < 1.5
        assert a["cells"]["top"] <= a["start"]["y"] <= a["cells"]["bottom"]
    # 悬停卡片：这条线加强；点选粘住
    page.hover(f'{ROOT} .note[data-id="{ids["quoted"]}"] .note-text')
    wait_until(page, f"document.querySelector('{ROOT} .rail-lines path[data-key=\"{ids['quoted']}\"]').classList.contains('strong')")
    assert not card_geometry(page, ids["a"])["strong"]
    # 双栏里中文引文到段落右缘的一段只在焦点时显示
    page.click(f'{W1} .win-tools [data-view="dual"]')
    wait_side(page, True)
    leg = f'{ROOT} .rail-lines path.leg[data-key="{ids["quoted"]}"]'
    page.hover(f'{ROOT} .note[data-id="{ids["a"]}"] .note-text')
    wait_until(page, f"getComputedStyle(document.querySelector('{leg}')).display === 'none'")
    page.hover(f'{ROOT} .note[data-id="{ids["quoted"]}"] .note-text')
    wait_until(page, f"getComputedStyle(document.querySelector('{leg}')).display !== 'none'")
    assert errors == []
    ctx.close()


def test_narrow_window_falls_back_below(demo, browser):
    url, ids = demo
    ctx, page, errors = open_doc(browser, url, width=1100)
    wait_side(page, False)  # 双栏放不下旁注栏
    g = card_geometry(page, ids["quoted"])
    assert g["card"]["top"] >= g["cells"]["bottom"]
    assert not page.is_visible(f"{ROOT} .rail-lines path")
    page.click(f'{W1} .win-tools [data-view="zh"]')
    wait_side(page, True)   # 单语放得下
    page.set_viewport_size({"width": 760, "height": 900})
    wait_side(page, False)
    assert errors == []
    ctx.close()


def test_setting_switches_and_is_remembered(demo, browser):
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    wait_side(page, True)
    def choose(value):
        page.click("#settings-btn")
        group = page.locator('.settings-pane [data-pref="notesPlace"]')
        button = group.locator(f'[data-v="{value}"]')
        button.click()
        assert button.get_attribute("aria-pressed") == "true"
        assert page.evaluate("localStorage.getItem('paper-review:notesPlace')") == f'"{value}"'
        page.click('.win:has(.settings-pane) [data-wm="close"]')

    choose("below")
    wait_side(page, False)
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{ROOT} .note")
    wait_side(page, False)
    g = card_geometry(page, ids["quoted"])
    assert g["card"]["top"] >= g["cells"]["bottom"]
    choose("side")
    wait_side(page, True)
    page.set_viewport_size({"width": 1100, "height": 900})
    wait_side(page, False)
    assert errors == []
    ctx.close()


def test_rail_interactions(demo, browser):
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    wait_side(page, True)
    card = f'{ROOT} .note[data-id="{ids["a"]}"]'
    # 再改：追问框在旁注卡片里打开，发送后卡片回到待处理，仍在旁注栏且不与同段卡片重叠
    page.click(card + " .act-redo")
    page.fill(card + " .followup-form textarea", "旁注里的追问")
    page.keyboard.press("Enter")
    page.wait_for_selector(card + " .note-child")
    page.wait_for_selector(card + " .chip.st-open")
    page.wait_for_timeout(150)
    a, b = card_geometry(page, ids["a"]), card_geometry(page, ids["b"])
    assert a["card"]["left"] > a["cells"]["right"]
    first, second = sorted([a, b], key=lambda g: g["card"]["top"])
    assert second["card"]["top"] >= first["card"]["bottom"] + 8
    # 点选被下推的卡片：它对齐自己的引文，线加强
    pushed = ids["b"] if b["card"]["top"] > a["card"]["top"] else ids["a"]
    page.click(f'{ROOT} .note[data-id="{pushed}"] .note-text')
    page.wait_for_timeout(150)
    g = card_geometry(page, pushed)
    anchor = g["markLine"]["top"] if g["markLine"] else g["cells"]["top"]
    assert abs(g["card"]["top"] - anchor) < 2
    assert g["strong"]
    # 新建批注：编辑框也在旁注栏里
    row = f'{ROOT} > .row[data-pid="intro-04"]'
    page.hover(row + " .row-head")
    page.click(row + " .act-note")
    page.wait_for_selector(row + " .note-editor")
    ed = page.evaluate(f"document.querySelector('{row} .note-editor').getBoundingClientRect().left")
    cells = page.evaluate(f"document.querySelector('{row} .cells').getBoundingClientRect().right")
    assert ed > cells
    page.fill(row + " .note-editor textarea", "旁注里新建")
    page.keyboard.press("Enter")
    wait_until(page, f"document.querySelectorAll('{row} .note').length === 2")
    assert errors == []
    ctx.close()


def test_collapsed_notes_release_rail(demo, browser):
    """全部收起后正文占满（不再预留旁注栏）；单段展开时旁注栏回来；再全部展开恢复。"""
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    wait_side(page, True)
    narrow = card_geometry(page, ids["quoted"])["cells"]["right"]
    page.click(f"{ROOT} .row-head")  # 焦点给文档窗口，快捷键才归它
    page.keyboard.press("n")
    wait_until(page, "document.body.classList.contains('notes-collapsed')")
    wait_side(page, False)
    wide = page.evaluate(f"document.querySelector('{ROOT} .row[data-pid=\"intro-04\"] .cells').getBoundingClientRect().right")
    assert wide > narrow + 100
    page.click(f'{ROOT} > .row[data-pid="intro-04"] .note-count')
    wait_side(page, True)
    page.click(f'{ROOT} > .row[data-pid="intro-04"] .note-count')
    wait_side(page, False)
    page.keyboard.press("n")
    wait_side(page, True)
    assert errors == []
    ctx.close()


def test_history_expands_while_collapsed(demo, browser):
    """全部收起时点“历史批注”，历史卡片照样展开、旁注栏让出；按 n 时历史与单段展开一并复位。"""
    url, _ = demo
    ctx = browser.new_context(viewport={"width": 1600, "height": 900})
    ctx.add_init_script("try { localStorage.setItem('paper-review:noteFilter', JSON.stringify({round: 'all', status: 'open'})); } catch {}")
    ctx, page, errors = open_doc(browser, url, ctx=ctx)
    page.click(f"{ROOT} .row-head")
    page.keyboard.press("n")
    wait_until(page, "document.body.classList.contains('notes-collapsed')")
    row = f'{ROOT} > .row[data-pid="intro-01"]'
    page.click(row + " .hist-count")
    page.wait_for_selector(row + " .note.hist", state="visible")
    wait_side(page, True)
    # 历史卡片就是普通卡片：同样的回复 / 操作区，按 n 时与其他批注一起复位
    assert page.locator(row + " .note.hist .note-actions").count() >= 1
    page.keyboard.press("n")
    wait_until(page, "!document.body.classList.contains('notes-collapsed')")
    assert page.locator(row + " .note.hist").count() == 0
    page.click(row + " .hist-count")
    page.wait_for_selector(row + " .note.hist", state="visible")
    page.keyboard.press("n")
    wait_until(page, "document.body.classList.contains('notes-collapsed')")
    assert page.locator(row + " .note.hist").count() == 0
    assert not page.evaluate(f"document.querySelector('{row}').classList.contains('notes-open')")
    assert errors == []
    ctx.close()


def test_composer_layout_and_auto_height(demo, browser):
    """新建批注与追问共用卡片。旁注、窄格和再放宽时，提示和按钮始终在同一行。"""
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    page.click(f'{W1} .win-tools [data-view="zh"]')
    wait_side(page, True)
    row = page.locator(f'{ROOT} > .row[data-pid="intro-01"]')
    for action in ("保存", "发送"):
        if action == "保存":
            row.locator(".row-head").hover()
            row.locator(".act-note").click()
        else:
            row.locator(f'.note[data-id="{ids["a"]}"] .act-redo').click()
        card = row.locator(".composer")
        field = card.locator("textarea")
        bar = card.locator(".composer-bar")
        submit = bar.get_by_role("button", name=f"{action}（Enter）")
        assert submit.get_attribute("title") == f"{action}（Enter）"
        assert submit.is_disabled() and field.evaluate("t => t === document.activeElement")
        assert field.evaluate("t => getComputedStyle(t).boxShadow === 'none' && getComputedStyle(t).borderWidth === '0px'")
        assert bar.locator(".composer-hint").is_visible()
        start = field.bounding_box()["height"]
        field.fill("换行\n" * 6)
        grown = field.bounding_box()["height"]
        field.fill("长文\n" * 80)
        assert start < grown < field.bounding_box()["height"]
        assert field.evaluate("t => t.scrollHeight > t.clientHeight")
        field.fill("草稿")
        assert field.bounding_box()["height"] == start
        for width in (360, 240, 1580):
            page.locator(W1).evaluate("(w, width) => w.style.width = width + 'px'", width)
            wait_side(page, width == 1580)
            assert card.evaluate("""el => {
              const rect = sel => el.querySelector(sel).getBoundingClientRect();
              const hint = rect('.composer-hint'), cancel = rect('.composer-cancel'), submit = rect('[type=submit]');
              const box = el.getBoundingClientRect();
              return el.scrollWidth <= el.clientWidth && box.left <= cancel.left && cancel.right <= submit.left &&
                submit.right <= box.right && submit.bottom <= box.bottom && cancel.top === submit.top &&
                (!hint.width || (hint.top >= submit.top && hint.bottom <= submit.bottom && hint.right <= cancel.left));
            }""")
            assert field.input_value() == "草稿"
        field.press("Escape")
        assert card.count() == 0
    assert errors == []
    ctx.close()


def test_composer_ime_and_retry(demo, browser):
    """输入法确认不提交，⌘+Enter 发送。请求期间防连发，失败后原文和请求 ID 都保留。"""
    url, ids = demo
    ctx, page, errors = open_doc(browser, url)
    note = page.locator(f'{ROOT} .note[data-id="{ids["a"]}"]')
    note.locator(".act-redo").click()
    field = note.locator(".composer textarea")
    field.fill("第一行")
    field.press("Shift+Enter")
    page.keyboard.insert_text("第二行")
    pending = []
    route = "**/annotations/*/followup"
    page.route(route, lambda r: pending.append(r))
    for ime in ({"isComposing": True}, {"keyCode": 229}):
        field.dispatch_event("keydown", {"key": "Enter", "code": "Enter", **ime})
    assert note.locator("[type=submit]").is_enabled()
    with page.expect_request(route):
        field.press("Meta+Enter")
    field.press("Enter")
    assert len(pending) == 1 and note.locator(".composer button:enabled").count() == 0
    pending[0].fulfill(status=400, json={"detail": "发送失败"})
    note.locator("[type=submit]:enabled").wait_for()
    assert field.input_value() == "第一行\n第二行"
    with page.expect_request(route):
        note.get_by_role("button", name="发送（Enter）").click()
    assert pending[0].request.post_data_json == pending[1].request.post_data_json
    pending[1].continue_()
    note.locator(".note-child").wait_for()
    assert errors == []
    ctx.close()
