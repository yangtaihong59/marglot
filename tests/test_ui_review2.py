"""浏览器端：单侧段落折叠条、对话串（接受/再改）、改前改后、标签、跨段批注、离线草稿、页数、改动筛选。"""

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

    app = create_app(cfg, "example", tmp_path_factory.mktemp("ui-review2-state"))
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
    pid, quotes = sentence_quotes(url, 1, set())
    root = store.create(para_id=pid, lang="zh", quote=quotes[0], text="需要更精炼", tags=["措辞"])
    store.reply(root["id"], "addressed", "已精简")
    store.submit_round(commit=gitinfo.resolve(cfg.repo, tags[-2]), sync_tag=tags[-2])
    yield url, pid, root["id"], store
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def one_sided_url(demo_cfg, tmp_path):
    """demo 稿件英文多出连续两段（中文没有）：形成一段单侧折叠条，不依赖真实稿件当前是否有缺段。"""
    from conftest import tbl
    from test_ui_plugins import serve

    from marglot.server import create_app

    tex = demo_cfg.papers[0].manuscript / "sections" / "intro.tex"
    tex.write_text(tex.read_text(encoding="utf-8").replace(
        "%%¶ intro-04", "%%¶ intro-en1\nOnly the English draft has this sentence.\n"
                       "%%¶ intro-en2\nAnd this one as well.\n%%¶ intro-04", 1), encoding="utf-8")
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    yield url + "?paper=demo"
    server.should_exit = True
    thread.join(timeout=10)


def test_one_sided_runs_fold(one_sided_url, browser):
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000})
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(one_sided_url, wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    bars = page.locator("#doc > .fold-bar")
    assert bars.count() >= 1
    label = bars.first.inner_text()
    assert "缺" in label and "段" in label and "点击展开" in label
    run = page.evaluate("document.querySelector('.fold-bar').dataset.run")
    rows = page.locator(f'#doc > .row[data-run="{run}"]')
    assert rows.count() == 2
    # 折叠时缺失一侧不占位，存在的一侧占满整行
    assert page.evaluate(f"""(() => {{ const r = document.querySelector('#doc > .row[data-run="{run}"]');
        const m = r.querySelector('.cell.missing, .heading-cells > .missing'); return m ? getComputedStyle(m).display : 'none'; }})()""") == "none"
    bars.first.locator(".fold-toggle").click()
    assert "点击收起" in bars.first.inner_text()
    shown = page.evaluate(f"""(() => {{ const r = document.querySelector('#doc > .row[data-run="{run}"]');
        const m = r.querySelector('.cell.missing, .heading-cells > .missing'); return m ? getComputedStyle(m).display : 'none'; }})()""")
    assert shown != "none"
    assert errors == []
    ctx.close()


def test_thread_followup_accept_and_diff(live, browser):
    url, pid, root, store = live
    ctx, page, errors = open_page(browser, url, viewport={"width": 1600, "height": 1000})
    page.click('#view-toggle [data-view="zh"]')
    page.evaluate("document.querySelector('#settings-btn').click()")
    page.select_option("#nv-round", "all")  # 旧轮次已处理的批注默认折叠
    page.evaluate("document.querySelector('#settings-btn').click()")
    row = f'[data-pid="{pid}"]'
    page.evaluate(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
    card = f'{row} .note[data-id="{root}"]'
    page.wait_for_selector(card)
    assert "措辞" in page.inner_text(card)
    # 改前 / 改后
    page.click(f"{card} .act-ndiff")
    page.wait_for_selector(f"{card} .note-diff .nd-head, {card} .note-diff .muted", timeout=60000)
    # 再改：追问挂在原批注下，状态回到待处理
    page.click(f"{card} .act-redo")
    page.fill(f"{card} .followup-form textarea", "还是太长，再压一半")
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{card} .note-child")
    assert "还是太长" in page.inner_text(f"{card} .note-child")
    assert store.get(root)["status"] == "open"
    child = store.list(para_id=pid)[-1]
    assert child["parent_id"] == root
    # 统筹回复追问后，用户接受
    store.reply(child["id"], "addressed", "已压缩")
    page.reload(wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    page.click('#view-toggle [data-view="zh"]')
    page.evaluate(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
    page.wait_for_selector(f"{card} .act-accept")
    page.click(f"{card} .act-accept")
    page.wait_for_selector(f"{card}.st-closed")
    assert store.get(root)["status"] == "closed"
    assert "已接受" in page.inner_text(card)
    assert errors == []
    ctx.close()


def test_tags_cross_paragraph_and_offline_drafts(live, browser):
    url, pid, root, store = live
    ctx, page, errors = open_page(browser, url, viewport={"width": 1600, "height": 1000})
    page.click('#view-toggle [data-view="zh"]')
    pids = page.evaluate("""(() => { const rows = [...document.querySelectorAll('#doc > .row.kind-para:not([hidden])')];
        const out = []; for (let i = 0; i + 1 < rows.length; i++) { if (rows[i].nextElementSibling === rows[i+1] &&
        rows[i].querySelector('.cell.zh .content') && rows[i+1].querySelector('.cell.zh .content')) out.push([rows[i].dataset.pid, rows[i+1].dataset.pid]); }
        return out[0]; })()""")
    assert pids
    a, b = pids
    page.evaluate(f"""(() => {{ const x = document.querySelector('[data-pid="{a}"] .cell.zh .content');
        const y = document.querySelector('[data-pid="{b}"] .cell.zh .content');
        x.scrollIntoView({{block: 'center'}});
        const s = window.getSelection(); s.setBaseAndExtent(x.firstChild || x, 0, y, y.childNodes.length);
        document.dispatchEvent(new Event('selectionchange')); }})()""")
    page.wait_for_selector("#sel-note:not([hidden])", timeout=3000)
    page.click("#sel-note")
    form = f'[data-pid="{a}"] .note-editor'
    page.wait_for_selector(form)
    assert "跨 2 段" in page.inner_text(f"{form} .ed-span")
    page.click(f'{form} .tag-pick[data-tag="逻辑"]')
    page.click(f'{form} .tag-pick[data-tag="数据核对"]')
    # 离线：所有 POST 都失败 -> 暂存草稿
    page.route("**/api/papers/*/annotations", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    page.fill(f"{form} textarea[name=text]", "离线写的跨段批注")
    page.keyboard.press("Enter")
    page.wait_for_selector("#draft-chip:not([hidden])", timeout=60000)
    assert "待发送 1 条" in page.inner_text("#draft-chip")
    assert not [n for n in store.list() if n["text"] == "离线写的跨段批注"]
    # 恢复：补发，原请求 ID 保证只有一条
    page.unroute("**/api/papers/*/annotations")
    page.click("#draft-chip")
    page.wait_for_selector("#draft-chip", state="hidden", timeout=20000)
    sent = [n for n in store.list() if n["text"] == "离线写的跨段批注"]
    assert len(sent) == 1 and sent[0]["para_ids"] == [a, b] and set(sent[0]["tags"]) == {"逻辑", "数据核对"}
    assert errors == []
    ctx.close()


def test_pages_chip_sync_badges_and_changed_filter(live, browser):
    url, pid, root, store = live
    ctx, page, errors = open_page(browser, url, viewport={"width": 1600, "height": 1000})
    assert "页" in page.inner_text("#pages-chip") and "/12" in page.inner_text("#pages-chip")
    assert page.locator(".badge.synced:visible").count() >= 1  # 已同步标记默认显示
    page.evaluate("document.querySelector('#settings-btn').click()")
    total = page.locator("#doc > .row.block").count()
    page.check("#f-changed")
    page.select_option("#f-changed-side", "zh")
    shown_zh = page.locator("#doc > .row.block:not([hidden])").count()
    page.select_option("#f-changed-side", "")
    shown_any = page.locator("#doc > .row.block:not([hidden])").count()
    assert shown_zh <= shown_any < total
    assert errors == []
    ctx.close()
