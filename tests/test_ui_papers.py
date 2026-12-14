"""浏览器端：每个工作区绑定一篇论文（static/DESIGN.md §2.3）。两篇最小论文：
两个工作区各放一篇，批注、已读、提交计数互不串扰；切工作区时论文选择器跟随；拖窗口到别的论文的工作区被拒；
序列化往返与 URL ?paper= 打开到对应工作区；在工作区里换论文时阅读窗口原位改开。"""

from __future__ import annotations

import json
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, wait_until  # noqa: E402
from test_multiwork import mini_paper, write  # noqa: E402
from test_ui_shell import drag, js  # noqa: E402

@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """两篇最小论文：2030-a（正文 + 单语英文的 cover_letter）与 2030-b（只有正文）。"""
    from marglot import config as configmod
    from marglot.server import create_app

    root = tmp_path_factory.mktemp("multiwork-ui")
    repo = root / "repo"
    repo.mkdir()
    mini_paper(repo, "2030-a")
    mini_paper(repo, "2030-b", letter=False)
    cfg = configmod.load(write(root / "config.toml", f'repo = "{repo}"\n'))
    app = create_app(cfg, "2030-a", root / "state")
    server, thread, url = serve(app)
    yield url, repo
    server.should_exit = True
    thread.join(timeout=10)


A, B = "2030-a", "2030-b"


def post_note(url: str, paper: str, text: str) -> None:
    body = json.dumps({"para_id": "intro-01", "lang": "zh", "text": text}).encode()
    req = urllib.request.Request(url + f"api/papers/{paper}/annotations", data=body, method="POST",
                                 headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30).read()


def open_paper(browser, url: str, paper: str):
    ctx = browser.new_context(viewport={"width": 1600, "height": 960})
    single_doc_layout(ctx, paper)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + f"?paper={paper}", wait_until="networkidle")
    page.wait_for_selector(".win .doc-root > .row")
    return ctx, page, errors


def workspaces(page) -> dict:
    return page.evaluate("Object.fromEntries(Object.entries(Tiling.state.workspaces).map(([n, w]) => [n, w.paper]))")


def second_workspace_with(page, paper: str, label: str) -> None:
    """切到空的工作区 2：启动器自动弹出，列出全部论文的文档；选 paper 的 label 文档。"""
    page.click('#ws-list [data-ws="2"]')
    page.wait_for_selector("#launcher:not([hidden]) li")
    page.click(f'#launcher-list li:has-text("{label}"):has-text("{paper}")')
    page.wait_for_selector(".win[data-id=w2] .doc-root > .row")


def test_core_paper_binding_and_round_trip(core):
    out = js(core, """
      let s = C.setPaper(C.emptyState(), 1, 'a');
      s = C.openWindow(s, 'doc', {pid: 'a'}, {area}).state;               // w1：论文 a
      s = C.openWindow(s, 'help', {}, {area}).state;                      // w2：不属于论文
      s = C.setPaper(C.switchWorkspace(s, 2), 2, 'b');
      s = C.switchWorkspace(s, 1);
      const rejected = C.moveToWorkspace(s, 'w1', 2, area);
      const toEmpty = C.moveToWorkspace(s, 'w1', 3, area);
      const help = C.moveToWorkspace(s, 'w2', 2, area);
      const text = C.serialize(toEmpty);
      return {can: [C.canMoveTo(s, 'w1', 2), C.canMoveTo(s, 'w1', 3), C.canMoveTo(s, 'w2', 2)],
              rejected: rejected === s, bound: toEmpty.workspaces[3].paper, helpWs: C.workspaceOf(help, 'w2'),
              papers: [C.paperOf(s, 1), C.paperOf(s, 2), C.paperOf(s, 5)],
              back: C.deserialize(text).workspaces[3].paper, same: C.serialize(C.deserialize(text)) === text};""")
    assert out["can"] == [False, True, True]
    assert out["rejected"] and out["bound"] == "a" and out["helpWs"] == 2
    assert out["papers"] == ["a", "b", None]
    assert out["back"] == "a" and out["same"]


def test_two_workspaces_two_papers_do_not_mix(browser, site):
    url, _ = site
    post_note(url, A, "论文 A 的第一条")
    post_note(url, A, "论文 A 的第二条")
    ctx, page, errors = open_paper(browser, url, A)
    w1, w2 = ".win[data-id=w1]", ".win[data-id=w2]"
    # 工作区 1：论文 A；编号上写论文简称，选择器显示 A，提交计数是 A 的
    assert page.text_content('#ws-list [data-ws="1"] .ws-paper') == A
    assert page.text_content("#paper-name") == A and page.input_value("#paper-select") == A
    wait_until(page, "document.querySelector('#submit-round').textContent.includes('(2)')")
    assert page.locator(f"{w1} .note").count() == 2

    # 新工作区 2：启动器列出两篇论文的文档，选 B 的正文
    page.click('#ws-list [data-ws="2"]')
    page.wait_for_selector("#launcher:not([hidden]) li")
    hints = page.locator("#launcher-list .li-hint").all_text_contents()
    assert any(A in h for h in hints) and any(B in h for h in hints)
    page.click(f'#launcher-list li:has-text("{B}")')
    page.wait_for_selector(f"{w2} .doc-root > .row")
    assert workspaces(page) == {"1": A, "2": B}
    assert page.evaluate("Tiling.state.windows.w2.state.pid") == B
    assert page.text_content("#paper-name") == B and page.input_value("#paper-select") == B
    assert page.text_content('#ws-list [data-ws="2"] .ws-paper') == B
    assert page.get_attribute('#ws-list [data-ws="2"]', "title").startswith("工作区 2：2030-b")
    wait_until(page, "document.querySelector('#submit-round').textContent.includes('(0)')")
    assert page.locator(f"{w2} .note").count() == 0

    # B 里写一条批注、标一段已读：只算 B 的
    page.click(f'{w2} .row[data-pid="intro-01"] .act-note', force=True)
    page.fill(f"{w2} .note-editor textarea", "论文 B 的批注")
    page.keyboard.press("Enter")
    page.wait_for_selector(f'{w2} .note:has-text("论文 B 的批注")')
    wait_until(page, "document.querySelector('#submit-round').textContent.includes('(1)')")
    page.click(f'{w2} .row[data-pid="intro-01"] .act-read', force=True)
    wait_until(page, "document.querySelector('#progress-text').textContent === '1/1'")

    # 回到工作区 1：选择器跟随，计数、进度、批注都是 A 的
    page.keyboard.press("Alt+1")
    wait_until(page, f"document.querySelector('#paper-name').textContent === '{A}'")
    assert page.input_value("#paper-select") == A
    wait_until(page, "document.querySelector('#submit-round').textContent.includes('(2)')")
    assert page.text_content("#progress-text") == "0/1"
    assert page.locator(f"{w1} .note").count() == 2
    assert page.locator(f'{w1} .note:has-text("论文 B 的批注")').count() == 0
    a_notes = json.loads(urllib.request.urlopen(url + f"api/papers/{A}/annotations", timeout=30).read())["annotations"]
    assert len([n for n in a_notes if "论文 B" in n["text"]]) == 0
    assert errors == []
    ctx.close()


def test_drag_to_other_paper_workspace_is_refused(browser, site):
    url, _ = site
    ctx, page, errors = open_paper(browser, url, A)
    second_workspace_with(page, B, "正文")
    page.keyboard.press("Alt+1")
    # 工作区 1 再开一个 A 的窗口（w3），拖到 B 的工作区 2：编号标“不可放”，松手不移动
    page.click("#launch-btn")
    page.wait_for_selector("#launcher:not([hidden]) li")
    hints = page.locator("#launcher-list .li-hint").all_text_contents()
    assert hints and all(B not in h for h in hints)  # 已选论文的工作区只列本论文
    page.click('#launcher-list li:has-text("正文")')
    page.wait_for_selector(".win[data-id=w3] .doc-root > .row")
    dot2 = page.locator('#ws-list [data-ws="2"]').bounding_box()
    drag(page, ".win[data-id=w3] .win-title", dot2["x"] + dot2["width"] / 2, dot2["y"] + dot2["height"] / 2)
    assert "drop-deny" in page.get_attribute('#ws-list [data-ws="2"]', "class")
    hint = page.evaluate("getComputedStyle(document.querySelector('#ws-list [data-ws=\"2\"]'), '::after').content")
    assert "不可放" in hint and B in hint
    page.mouse.up()
    assert page.evaluate("WmCore.workspaceOf(Tiling.state, 'w3')") == 1
    assert page.evaluate("Tiling.state.active") == 1

    # 快捷键 / 下拉移过去同样被拒（提示），右键菜单里该工作区不可点
    page.evaluate("Tiling.run('movetows', 2)")
    page.wait_for_selector("#toast:not([hidden])")
    assert "同一论文" in page.text_content("#toast")
    assert page.evaluate("WmCore.workspaceOf(Tiling.state, 'w3')") == 1
    page.click(".win[data-id=w3] .win-title", button="right")
    assert page.is_disabled('#win-menu [data-wm="movetows"][data-arg="2"]')
    assert not page.is_disabled('#win-menu [data-wm="movetows"][data-arg="3"]')
    page.keyboard.press("Escape")

    # 拖到空的工作区 3：可以放，工作区 3 随之绑定论文 A
    dot3 = page.locator('#ws-list [data-ws="3"]').bounding_box()
    drag(page, ".win[data-id=w3] .win-title", dot3["x"] + dot3["width"] / 2, dot3["y"] + dot3["height"] / 2)
    assert "drop-target" in page.get_attribute('#ws-list [data-ws="3"]', "class")
    page.mouse.up()
    wait_until(page, "WmCore.workspaceOf(Tiling.state, 'w3') === 3")
    assert workspaces(page)["3"] == A
    assert errors == []
    ctx.close()


def test_url_paper_and_round_trip(browser, site):
    url, _ = site
    ctx, page, errors = open_paper(browser, url, A)
    # URL 指向还没有工作区的论文：占第一个空工作区（2），默认版面左目录（w3）、右阅读（w2），焦点在阅读窗口
    page.goto(url + f"?paper={B}", wait_until="networkidle")
    page.wait_for_selector(".win[data-id=w2] .doc-root > .row")
    assert page.evaluate("Tiling.state.active") == 2 and workspaces(page) == {"1": A, "2": B}
    ws2 = page.evaluate("Tiling.state.workspaces[2]")
    assert ws2["tree"]["a"] == {"win": "w3"} and ws2["tree"]["b"] == {"win": "w2"} and ws2["focus"] == "w2"
    assert page.evaluate("Tiling.state.windows.w3.app") == "toc"
    assert page.text_content("#paper-name") == B
    # 序列化往返：刷新后工作区与论文原样；URL 指向已有工作区的论文时切过去
    page.goto(url + f"?paper={A}", wait_until="networkidle")
    page.wait_for_selector(".win[data-id=w1] .doc-root > .row")
    assert page.evaluate("Tiling.state.active") == 1 and workspaces(page) == {"1": A, "2": B}
    assert page.text_content("#paper-name") == A
    assert sorted(page.evaluate("Object.keys(Tiling.state.windows)")) == ["w1", "w2", "w3"]
    stored = page.evaluate("JSON.parse(localStorage.getItem('paper-review:tiling'))")
    assert stored["version"] == 2 and stored["workspaces"]["2"]["paper"] == B
    assert errors == []
    ctx.close()


def test_change_paper_reopens_windows_in_place(browser, site):
    url, _ = site
    ctx, page, errors = open_paper(browser, url, A)
    page.click("#launch-btn")
    page.wait_for_selector("#launcher:not([hidden]) li")
    page.click('#launcher-list li:has-text("Cover")')   # A 才有的 cover letter
    page.wait_for_selector(".win[data-id=w2] .doc-root > .row")
    tree = page.evaluate("Tiling.state.workspaces[1].tree")
    page.select_option("#paper-select", B)
    wait_until(page, f"Tiling.state.workspaces[1].paper === '{B}'")
    page.wait_for_selector(".win[data-id=w2] .doc-root > .row")
    states = page.evaluate("[Tiling.state.windows.w1.state, Tiling.state.windows.w2.state]")
    assert [s["pid"] for s in states] == [B, B]
    assert [s["doc"] for s in states] == ["main", "main"]  # B 没有 cover letter：改开正文
    assert page.evaluate("Tiling.state.workspaces[1].tree") == tree  # 布局不变
    assert page.text_content(".win[data-id=w1] .win-title") == "阅读"
    assert page.text_content("#paper-name") == B
    assert errors == []
    ctx.close()


def test_refresh_follows_paper_workspace_and_doc_picker(browser, site):
    url, _ = site
    ctx, page, errors = open_paper(browser, url, A)
    page.goto(url + f"?paper={A}&extra=keep#p-intro-01", wait_until="networkidle")
    assert page.url.endswith("#p-intro-01")
    length = page.evaluate("history.length")
    picker = ".win[data-id=w1] .doc-picker select"
    page.select_option(picker, "cover_letter")
    page.wait_for_selector(".win[data-id=w1] .doc-root.view-en > .row")
    assert page.url == url + f"?paper={A}&extra=keep&doc=cover_letter"
    assert page.evaluate("history.length") == length
    page.reload(wait_until="networkidle")
    assert page.input_value(picker) == "cover_letter"

    page.select_option("#paper-select", B)
    wait_until(page, f"Tiling.state.workspaces[1].paper === '{B}'")
    assert page.url == url + f"?paper={B}&extra=keep"
    page.reload(wait_until="networkidle")
    assert page.input_value("#paper-select") == B and page.input_value(picker) == "main"

    second_workspace_with(page, A, "Cover")
    assert page.url == url + f"?extra=keep&paper={A}&doc=cover_letter"
    page.keyboard.press("Alt+1")
    page.reload(wait_until="networkidle")
    assert page.evaluate("Tiling.state.active") == 1 and page.input_value("#paper-select") == B
    assert errors == []
    ctx.close()


def test_url_doc_and_paragraph_target(browser, site):
    """URL ?paper=…&doc=…#锚点（段落 p-…、L-… 等元素 id）：在该论文的工作区里打开（或改用已开着的）那篇文档并跳过去。"""
    url, _ = site
    ctx, page, errors = open_paper(browser, url, A)
    page.goto(url + f"?paper={A}&doc=cover_letter", wait_until="networkidle")
    wait_until(page, "Object.values(Tiling.state.windows).some((w) => w.state && w.state.doc === 'cover_letter')")
    page.wait_for_selector(".win .doc-root > .row")
    page.goto(url + f"?paper={A}#p-intro-01", wait_until="networkidle")
    wait_until(page, "!!document.querySelector('.win .doc-root > .row[data-pid=\"intro-01\"].flash')")
    assert page.evaluate("Tiling.state.active") == 1 and workspaces(page) == {"1": A}
    assert sorted(page.evaluate("Object.keys(Tiling.state.windows)")) == ["w1", "w2"], "改用已开着的阅读窗口，不再新开"
    assert errors == []
    ctx.close()


def add_note(page, win: str, text: str) -> None:
    row = f"{win} .doc-root > .row.block"
    page.hover(f"{row} .row-head")
    page.locator(f"{row} .act-note").first.click()
    page.fill(f"{win} .note-editor textarea", text)
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{win} .note:has-text('{text}')")


def test_single_language_doc_notes_and_submit_by_doc(browser, site):
    """单语文档（只有英文的 cover letter）固定为英文视图、“中”“双”不可选；批注按文档分开，提交对话框按文档分组；
    新增一篇论文后刷新即出现在论文选择器里，不用重启服务。（改了共用的稿件仓库，放在本文件最后。）"""
    url, repo = site
    ctx, page, errors = open_paper(browser, url, A)
    w1 = ".win[data-id=w1]"
    add_note(page, w1, "正文里的批注")
    page.select_option(f"{w1} .doc-picker select", "cover_letter")
    page.wait_for_selector(f"{w1} .doc-root.view-en > .row")
    assert page.is_disabled(f'{w1} .win-tools [data-view="zh"]') and page.is_disabled(f'{w1} .win-tools [data-view="dual"]')
    assert page.locator(f"{w1} .note:has-text('正文里的批注')").count() == 0
    add_note(page, w1, "信里的批注")
    page.click("#submit-round")
    page.wait_for_selector("#submit-dialog[open]")
    listing = page.inner_text("#submit-list")
    assert "Cover letter（1 条）" in listing and "正文（" in listing
    page.click("#submit-dialog button[value=cancel]")

    mini_paper(repo, "2030-c", letter=False)
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{w1} .doc-root > .row")
    assert page.eval_on_selector_all("#paper-select option", "os => os.map((o) => o.value)")[-3:] == [A, B, "2030-c"]
    assert errors == []
    ctx.close()


def test_drag_workspace_number_reorders(browser, site):
    """拖动工作区编号调整顺序：内容（论文、窗口）随编号挪动，窗口不重开；简称显示在编号旁。"""
    url, _ = site
    ctx, page, errors = open_paper(browser, url, A)
    page.click('#ws-list [data-ws="2"]')
    page.wait_for_selector("#launcher:not([hidden]) li")
    page.click(f'#launcher-list li:has-text("{B}")')
    page.wait_for_selector(".win[data-id=w2] .doc-root > .row")
    assert workspaces(page) == {"1": A, "2": B}
    page.evaluate("document.querySelector('.win[data-id=w2]').dataset.probe = 'kept'")
    d2 = page.locator('#ws-list [data-ws="2"]').bounding_box()
    d1 = page.locator('#ws-list [data-ws="1"]').bounding_box()
    page.mouse.move(d2["x"] + d2["width"] / 2, d2["y"] + d2["height"] / 2)
    page.mouse.down()
    page.mouse.move(d1["x"] + 4, d1["y"] + d1["height"] / 2, steps=6)
    assert "ws-drag-to" in page.get_attribute('#ws-list [data-ws="1"]', "class")
    page.mouse.up()
    wait_until(page, "Tiling.state.active === 1")
    assert workspaces(page) == {"1": B, "2": A}
    assert page.text_content('#ws-list [data-ws="1"] .ws-paper') == B
    # 窗口元素原样保留（没有重建），并在编号 1 的图层里可见
    assert page.evaluate("document.querySelector('.win[data-id=w2]').dataset.probe") == "kept"
    assert page.evaluate("document.querySelector('.win[data-id=w2]').closest('.ws').dataset.ws") == "1"
    assert page.is_visible(".win[data-id=w2] .doc-root")
    # 拖完不触发切换；单击照常切换
    page.click('#ws-list [data-ws="2"]')
    wait_until(page, "Tiling.state.active === 2")
    assert page.is_visible(".win[data-id=w1] .doc-root")
    assert errors == []
    ctx.close()
