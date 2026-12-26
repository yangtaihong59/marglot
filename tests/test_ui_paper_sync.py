# SPDX-License-Identifier: MPL-2.0

"""在隔离实例上验证按论文同步、阅读位置和草稿保护。"""

from __future__ import annotations

from dataclasses import replace

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, tbl, wait_until  # noqa: E402
from marglot.cli import main  # noqa: E402
from marglot.server import create_app, write_server_file  # noqa: E402
from marglot.ui_cli import call  # noqa: E402

ROW = ".doc-root > .row[data-pid=intro-04]"
POLL = "() => Tiling.env.poll()"


@pytest.fixture
def sync_app(demo_cfg, tmp_path):
    # 夹具仓库自带第二篇虚构稿件。
    cfg = replace(demo_cfg, discover=True)
    other, = [paper for paper in cfg.papers if paper.id != "demo"]
    state = tmp_path / "state"
    app = create_app(cfg, "demo", state, plugin_table=tbl())
    server, thread, url = serve(app)
    try:
        port = server.servers[0].sockets[0].getsockname()[1]
        for paper in cfg.papers:
            write_server_file(paper.state_dir(state) / "server.json", "127.0.0.1", port)
        yield cfg, state, other, url
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def open_reader(browser, url, paper, height=500):
    ctx = browser.new_context(viewport={"width": 1000, "height": height}, reduced_motion="reduce")
    single_doc_layout(ctx, paper)
    page = ctx.new_page()
    page.goto(f"{url}?paper={paper}")
    page.locator(".doc-root > .row").first.wait_for()
    return ctx, page


def rewrite(path, previous, latest):
    original = path.read_text()
    assert previous in original
    path.write_text(original.replace(previous, latest))


def test_sync_checked_batch_once_and_keep_position(browser, sync_app, capsys):
    cfg, state, other, url = sync_app
    root = cfg.paper("demo").manuscript
    english = root / "sections/intro.tex"
    chinese = root / "zh/sections/intro.tex"
    other_tex = other.manuscript / "main.tex"
    for path in (english, chinese):
        # Keep room to scroll below the anchored paragraph after it changes.
        with path.open("a") as file:
            for idx in range(30):
                file.write(f"\n%%¶ tail-{idx:02d}\nFixture paragraph {idx}.\n")
    ctx, page = open_reader(browser, url, "demo")
    other_ctx, other_page = open_reader(browser, url, other.id)
    requests = []
    page.on("request", lambda request: requests.append(request.url) if "/document?" in request.url else None)
    page.click('.win button[data-view="en"]')
    page.locator(ROW + " .cell.en").click()
    page.evaluate("""sel => {
        const row = document.querySelector(sel);
        row.closest('.win-body').scrollTop += row.getBoundingClientRect().top - 100;
    }""", ROW)
    def offset():
        return page.locator(ROW).evaluate("(el) => el.getBoundingClientRect().top")

    before = offset()
    assert page.locator(ROW).evaluate("el => el.classList.contains('read-focus')")

    rewrite(english, "Each paragraph", "Intermediate paragraph")
    page.evaluate(POLL)
    # An entire real polling interval passes before the other language is written.
    with page.expect_request("**/api/papers/demo/version*", timeout=25_000):
        pass
    rewrite(chinese, "每一段都带一个稳定的编号", "已核对的中文内容")
    rewrite(other_tex, "A second fictional paper", "An unrelated draft")
    rewrite(english, "Intermediate paragraph", "Checked paragraph")
    page.evaluate(POLL)
    other_page.evaluate(POLL)
    assert "Each paragraph" in page.locator(ROW + " .cell.en").inner_text()
    assert "A second fictional paper" in other_page.locator(".doc-root").inner_text()
    assert not requests

    args = ["--config", str(cfg.path), "--state-dir", str(state), "--paper", "demo"]
    assert main(["sync-reader", *args]) == 0
    assert "已通知阅读页同步" in capsys.readouterr().out
    page.evaluate(POLL)
    other_page.evaluate(POLL)
    assert "Checked paragraph" in page.locator(ROW + " .cell.en").inner_text()
    assert "已核对的中文内容" in page.locator(ROW + " .cell.zh").text_content()
    assert page.locator(".doc-root").evaluate("el => el.classList.contains('view-en')")
    assert page.locator(ROW).evaluate("el => el.classList.contains('read-focus')")
    assert abs(offset() - before) < 3
    assert "A second fictional paper" in other_page.locator(".doc-root").inner_text()
    assert len(requests) == 1

    assert main(["sync-reader", *args]) == 0
    assert "这批稿件已通知" in capsys.readouterr().out
    rewrite(english, "Checked paragraph", "Next private draft")
    page.evaluate(POLL)
    assert len(requests) == 1
    page.click(".win-more")
    page.get_by_role("button", name="重新载入", exact=True).click()
    page.get_by_text("Next private draft", exact=False).first.wait_for()
    assert len(requests) == 2
    other_ctx.close()
    ctx.close()


def test_sync_defers_drafts_and_preserves_source_conflicts(browser, sync_app):
    cfg, _, _, url = sync_app
    path = cfg.paper("demo").manuscript / "zh/sections/intro.tex"
    ctx, page = open_reader(browser, url, "demo", height=900)
    row = page.locator(ROW)
    row.hover()
    row.locator(".act-source").click()
    editor = row.locator(".bedit .cm-content").first
    editor.click()
    page.keyboard.press("Control+Home")
    page.keyboard.insert_text("我的源码草稿。")

    rewrite(path, "每一段都带一个稳定的编号", "对方改完的中文")
    first = call(url, "papers/demo/sync", {})
    page.evaluate(POLL)
    assert "草稿已保留" in page.locator(".doc-banner").text_content()
    assert "我的源码草稿" in editor.inner_text()
    page.keyboard.press("Control+s")
    page.locator(".bedit-conflict:not([hidden])").wait_for()
    assert "对方改完的中文" in page.locator(".bedit-conflict").inner_text()
    assert "我的源码草稿" in editor.inner_text()
    assert "我的源码草稿" not in path.read_text()
    page.once("dialog", lambda dialog: dialog.accept())
    row.locator(".bedit-cancel").click()
    page.evaluate(POLL)
    assert "对方改完的中文" in row.locator(".cell.zh").inner_text()

    # 在刷新请求发出之后才开始批注，覆盖重画前必须再次检查的时序。
    page.evaluate("""() => {
        const refresh = Tiling.env.refreshDocument;
        const pause = new Promise(resolve => { window.resumeRefresh = resolve; });
        Tiling.env.refreshDocument = async (...args) => {
            const payload = await refresh(...args);
            window.refreshWaiting = true;
            await pause;
            return payload;
        };
    }""")
    rewrite(path, "对方改完的中文", "下一批已检查")
    second = call(url, "papers/demo/sync", {})
    assert first["publication"] != second["publication"]
    page.evaluate("() => { Tiling.env.poll(); }")
    wait_until(page, "window.refreshWaiting === true")
    row.hover()
    row.locator(".act-note").click()
    note = row.locator(".note-editor textarea")
    note.fill("留着这条批注草稿")
    page.evaluate("() => { window.resumeRefresh(); return Tiling.env.poll(); }")
    assert note.input_value() == "留着这条批注草稿"
    assert "对方改完的中文" in row.locator(".cell.zh").inner_text()
    assert "草稿已保留" in page.locator(".doc-banner").text_content()
    row.locator(".note-editor button[type=submit]").click()
    row.get_by_text("留着这条批注草稿", exact=True).wait_for()
    page.evaluate(POLL)
    assert "下一批已检查" in row.locator(".cell.zh").inner_text()
    assert "留着这条批注草稿" in row.inner_text()
    ctx.close()


def test_sync_skips_intermediate_text_if_next_batch_already_started(browser, sync_app):
    cfg, _, _, url = sync_app
    path = cfg.paper("demo").manuscript / "sections/intro.tex"
    ctx, page = open_reader(browser, url, "demo")
    rewrite(path, "Each paragraph", "First checked batch")
    call(url, "papers/demo/sync", {})
    rewrite(path, "First checked batch", "Second unfinished batch")
    page.evaluate(POLL)
    assert "Each paragraph" in page.locator(ROW + " .cell.en").text_content()
    assert "Second unfinished batch" not in page.locator(".doc-root").text_content()
    call(url, "papers/demo/sync", {})
    page.evaluate(POLL)
    assert "Second unfinished batch" in page.locator(ROW + " .cell.en").text_content()
    ctx.close()
