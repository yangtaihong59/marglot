"""浏览器端：批注轮次/状态筛选（默认本轮 + 待处理）、历史折叠、点高亮临时显示并滚到右栏卡片（需要 playwright 与 chromium）。"""

from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")
from test_ui import open_page, sentence_quotes  # noqa: E402


@pytest.fixture(scope="module")
def live(cfg, tmp_path_factory):
    import uvicorn

    from marglot import gitinfo
    from marglot.ext import diff_rounds
    from marglot.server import create_app, server_config

    app = create_app(cfg, "example", tmp_path_factory.mktemp("ui-filter-state"))
    store = app.state.registry.store("example")
    paper = cfg.paper("example")
    tags = [tag for tag in diff_rounds.sync_tags_for(paper.manuscript) if gitinfo.resolve(cfg.repo, tag)]
    server = uvicorn.Server(server_config(app, "127.0.0.1", 0))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/"
    pid, quotes = sentence_quotes(url, 2, set())
    old = store.create(para_id=pid, lang="zh", quote=quotes[0], text="旧轮次已处理批注")
    store.reply(old["id"], "addressed", "已改")
    store.submit_round(commit=gitinfo.resolve(cfg.repo, tags[-2]), sync_tag=tags[-2])
    new = store.create(para_id=pid, lang="zh", quote=quotes[1], text="本轮批注")
    yield url, pid, old["id"], new["id"]
    server.should_exit = True
    thread.join(timeout=10)


def test_round_filter_reveal_and_persistence(live, browser):
    url, pid, old, new = live
    ctx, page, errors = open_page(browser, url, viewport={"width": 1600, "height": 1000})
    page.click('#view-toggle [data-view="zh"]')
    row = f'[data-pid="{pid}"]'
    page.evaluate(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
    # 默认：只显示本轮批注；旧轮已处理的折叠成“历史批注 1”，高亮变淡。
    assert page.locator(f'.note[data-id="{new}"]').count() == 1
    assert page.locator(f'.note[data-id="{old}"]').count() == 0
    assert "历史批注 1" in page.inner_text(f"{row} .hist-count")
    assert page.locator(f'mark.qmark.dim[data-note="{old}"]').count() >= 1
    assert "待处理 0" in page.inner_text("#nv-chip")
    # 展开历史：折叠成一行的卡片；点它展开全文。
    page.click(f"{row} .hist-count")
    assert page.locator(f'.note.folded[data-id="{old}"]').count() == 1
    page.click(f"{row} .hist-count")
    assert page.locator(f'.note[data-id="{old}"]').count() == 0
    # 点被隐藏批注的高亮：临时显示、提示、卡片在视口内。
    page.evaluate("window.scrollTo(0, 0)")
    page.click(f'mark.qmark[data-note="{old}"]')
    page.wait_for_selector(f'.note[data-id="{old}"]')
    assert "已切换显示" in page.inner_text("#toast")
    page.wait_for_timeout(700)
    box = page.locator(f'.note[data-id="{old}"]').bounding_box()
    assert 0 <= box["y"] and box["y"] + box["height"] <= 1000, box
    # 反向：点卡片，高亮进入视口。
    page.evaluate("window.scrollTo(0, 0)")
    page.locator(f'.note[data-id="{new}"] .note-text').click(force=True)
    page.wait_for_timeout(900)
    mark = page.locator(f'mark.qmark[data-note="{new}"]').first.bounding_box()
    assert 0 <= mark["y"] <= 1000, mark
    # 筛选：全部轮次后无折叠；选择记在 localStorage，重载后保持。
    page.evaluate("document.querySelector('#settings-btn').click()")
    page.select_option("#nv-round", "all")
    assert page.locator(f'.note[data-id="{old}"]').count() == 1
    assert page.locator(f'{row} .hist-count:not([hidden])').count() == 0
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    assert page.evaluate("document.querySelector('#nv-round').value") == "all"
    assert errors == []
    ctx.close()


def test_jump_to_pending_note_shortcut(live, browser):
    url, pid, old, new = live
    ctx, page, errors = open_page(browser, url, viewport={"width": 1600, "height": 1000})
    page.mouse.move(600, 500)
    page.keyboard.press("j")  # 没有待处理（已提交且 open）批注时只提示
    page.wait_for_timeout(200)
    assert "没有待处理" in page.inner_text("#toast")
    assert errors == []
    ctx.close()


def test_submit_dialog_lists_round_notes_and_jumps(live, browser):
    url, pid, old, new = live
    ctx, page, errors = open_page(browser, url, viewport={"width": 1600, "height": 1000})
    page.click("#submit-round")
    page.wait_for_selector("#submit-dialog[open]")
    assert "（1 条）" in page.inner_text("#submit-title")
    groups = page.locator("#submit-list .sl-group")
    assert groups.count() == 1
    text = page.inner_text("#submit-list")
    assert "本轮批注" in text and f"#{new}" in text and "待处理" in text and pid in text
    page.click("#submit-list .sl-jump")  # 关闭对话框并跳到该段
    assert page.evaluate("document.querySelector('#submit-dialog').open") is False
    page.wait_for_timeout(300)
    box = page.locator(f'[data-pid="{pid}"]').first.bounding_box()
    assert box is not None and -50 <= box["y"] <= 1000
    assert errors == []
    ctx.close()


def test_save_retries_with_same_request_id(live, browser):
    """首个 POST 被丢弃（模拟网络卡死）后前端重试，两次请求带同一个 client_request_id，库里只有一条。"""
    url, pid, old, new = live
    ctx, page, errors = open_page(browser, url, viewport={"width": 1600, "height": 1000})
    seen = []

    def handle(route):
        req = route.request
        if req.method == "POST" and req.url.endswith("/annotations"):
            seen.append(req.post_data_json["client_request_id"])
            if len(seen) == 1:
                route.abort()  # 第一次失败
                return
        route.continue_()

    page.route("**/api/papers/*/annotations", handle)
    row = f'[data-pid="{pid}"]'
    page.evaluate(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
    page.hover(row)
    page.click(f"{row} .act-note")
    page.fill(f"{row} textarea[name=text]", "重试测试批注")
    page.keyboard.press("Enter")
    page.wait_for_selector(".note:has-text('重试测试批注')")
    assert len(seen) == 2 and seen[0] == seen[1]
    page.wait_for_timeout(500)
    assert page.locator(".note:has-text('重试测试批注')").count() == 1
    ctx.close()
