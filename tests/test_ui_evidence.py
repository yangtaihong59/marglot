"""浏览器端：证据徽标与句内标记、证据抽屉、作者确认、筛选、总览与 e 跳转；图表逻辑位置开关（需要 playwright 与 chromium）。"""

from __future__ import annotations

import re
import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")
from test_ui import open_page  # noqa: E402

from marglot.ext.evidence import evidence as ev  # noqa: E402


@pytest.fixture(scope="module")
def ev_url(cfg, tmp_path_factory):
    import uvicorn

    from marglot.server import create_app, server_config

    from marglot.document import PaperState

    root = tmp_path_factory.mktemp("ev-repo")
    paper = cfg.paper("example")
    # 引文取 res-03 里带引用编号的一段，再把编号改成别的（模拟参考文献增删后的编号漂移）：仍应在句内标出。
    rows = PaperState(paper, cfg.repo, paper.state_dir(tmp_path_factory.mktemp("ev-build"))).get().doc["rows"]
    text = ev.para_texts(rows)["res-03"]["zh"]
    seg = re.search(r"[^\s\[\]]{6}\s?(?:\[[0-9?][^\]]*\][–-]?)+\s?[^\s\[\]]{6}", text).group(0)  # 如 [1]–[3]；没有构建产物时编号为 ?
    drifted = re.sub(r"\[[^\]]*\]", "[99]", seg)
    assert drifted not in text
    store = ev.EvidenceStore(root / paper.name, pdf_base=paper.dir)
    ids = store.save_claims([
        {"type": "literature", "anchor": {"para": "res-03", "quote": {"zh": drifted},
                                          "cite": ["demo-a"]},
         "evidence": [{"kind": "excerpt", "source": {"bib": "demo-a", "page": 1},
                       "original": "adapts the gain weights online", "translation": "调整权重"}],
         "sources": [{"bib": "demo-a", "title": "A Fictional Adaptive Filter for Demonstration",
                      "year": "2020", "pdf_status": "source_unavailable"}]},
        {"type": "literature", "anchor": {"para": "res-03", "quote": {"zh": "这句话不在段落里"}}, "evidence": []},
    ])
    h = ev.content_hash(store.claim(ids[0]))
    store.append([{"claim": ids[0], "kind": "ai", "model": "m1", "verdict": "support", "reason": "摘要支持", "hash": h}])
    app = create_app(cfg, "example", tmp_path_factory.mktemp("ev-state"), evidence_repo=root)
    server = uvicorn.Server(server_config(app, "127.0.0.1", 0))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/", store, ids, seg
    server.should_exit = True
    thread.join(timeout=5)


def test_evidence_marks_drawer_confirm_filter(ev_url, browser):
    url, store, ids, seg = ev_url
    ctx, page, errors = open_page(browser, url, viewport={"width": 1400, "height": 900})
    page.wait_for_selector(f'.ev-badge[data-claim="{ids[0]}"]')
    # 句内标记在中文段内，失锚的主张放在段落头。
    assert page.locator(f'.cell[data-lang="zh"] .ev-mark[data-claim="{ids[0]}"]').count() >= 1
    # 编号已漂移的引文仍标出，且标记覆盖页面上的原文（含当前编号）。
    marked = page.eval_on_selector_all(f'.cell[data-lang="zh"] .ev-mark[data-claim="{ids[0]}"]',
                                       "els => els.map((e) => e.textContent).join('')")
    assert re.sub(r"\s+", "", marked) == re.sub(r"\s+", "", seg)
    assert page.locator(f'.row-head .ev-badge.unanchored[data-claim="{ids[1]}"]').count() == 1
    # 徽标没有文字节点（字形由伪元素绘制），不影响批注引文匹配。
    assert page.evaluate(f"document.querySelector('.ev-badge[data-claim=\"{ids[0]}\"]').textContent") == ""
    assert page.inner_text("#ev-chip") == "证据 1" and "待作者确认 1" in page.get_attribute("#ev-chip", "title")

    page.click(f'.ev-badge[data-claim="{ids[0]}"]')
    page.wait_for_selector("#ev-drawer:not([hidden])")
    assert "待作者确认" in page.inner_text("#ev-drawer .ev-head")
    assert "m1" in page.inner_text("#ev-drawer") and "调整权重" in page.inner_text("#ev-drawer")
    page.click('#ev-drawer [data-act="confirm"]')
    page.wait_for_function("() => document.querySelector('#ev-drawer .ev-head').innerText.includes('已核实')")
    assert store.attestations()[-1]["kind"] == "author"

    page.keyboard.press("Escape")
    page.evaluate("""() => { const s = document.querySelector('#f-evidence'); s.value = 'problem';
        s.dispatchEvent(new Event('change')); }""")
    shown = page.eval_on_selector_all("#doc > .row.block", "els => els.filter((e) => !e.hidden).map((e) => e.dataset.pid)")
    assert shown == ["res-03"]
    assert page.locator('#filter-chips .chip-f[data-filter="evidence"]').count() == 1
    page.click('#filter-chips .chip-f[data-filter="evidence"] button')

    page.click("#ev-chip")
    page.wait_for_selector(".ev-overview tr[data-claim]")
    assert page.locator(".ev-overview tr[data-claim]").count() == 2
    # 默认按节分组：组标题是节名与条数；切到按状态后每个状态一组；状态筛选只留一条。
    heads = page.eval_on_selector_all(".ev-overview .ev-group-head", "els => els.map((e) => e.innerText)")
    assert len(heads) == 1 and "结果" in heads[0] and "2 条" in heads[0]
    page.click('.ev-overview [data-group="status"]')
    assert page.locator(".ev-overview .ev-group-head").count() == 2
    page.select_option(".ev-overview .ev-filter", "unverified")
    assert page.locator(".ev-overview tr[data-claim]").count() == 1
    page.select_option(".ev-overview .ev-filter", "")
    assert page.inner_text(f'.ev-overview tr[data-claim="{ids[0]}"] .ev-col-pdf') == "0/1"
    page.click(f'.ev-overview tr[data-claim="{ids[1]}"]')
    page.wait_for_function(f"() => document.querySelector('#ev-drawer .ev-id').innerText === '{ids[1]}'")
    assert errors == []
    ctx.close()


def test_mobile_drawer_is_bottom_sheet(ev_url, browser):
    url, _, ids, _ = ev_url
    ctx, page, errors = open_page(browser, url, viewport={"width": 390, "height": 844})
    page.wait_for_selector(f'.ev-badge[data-claim="{ids[0]}"]')
    page.locator(f'.ev-badge[data-claim="{ids[0]}"]').first.click()
    box = page.locator("#ev-drawer").bounding_box()
    assert box["width"] >= 389 and box["y"] > 100 and abs(box["y"] + box["height"] - 844) < 2
    assert errors == []
    ctx.close()


def test_mobile_overview_cards(ev_url, browser):
    url, _, ids, _ = ev_url
    ctx, page, errors = open_page(browser, url, viewport={"width": 390, "height": 844})
    page.wait_for_selector(f'.ev-badge[data-claim="{ids[0]}"]')
    page.evaluate("document.getElementById('ev-overview-btn').click()")
    page.wait_for_selector(".ev-overview tr[data-claim]")
    scroll = page.eval_on_selector(".ev-overview .ev-scroll", "e => [e.scrollWidth, e.clientWidth]")
    assert scroll[0] <= scroll[1] + 1  # 无横向滚动
    rows = page.locator(".ev-overview tr[data-claim]")
    for i in range(rows.count()):
        box = rows.nth(i).bounding_box()
        assert box["height"] >= 44 and box["width"] <= 391
    assert page.locator(".ev-overview .ev-group-head").count() == 1
    page.locator(f'.ev-overview tr[data-claim="{ids[0]}"]').click()
    page.wait_for_function(f"() => document.querySelector('#ev-drawer .ev-id').innerText === '{ids[0]}'")
    assert "被引文献" in page.inner_text("#ev-drawer") and "没有本地 PDF" in page.inner_text("#ev-drawer")
    assert errors == []
    ctx.close()


def test_float_order_toggle(ev_url, browser):
    url, _, _, _ = ev_url
    ctx, page, errors = open_page(browser, url, viewport={"width": 1400, "height": 900})
    order = lambda: page.eval_on_selector_all("#doc > .row.block", "els => els.map((e) => e.dataset.pid)")  # noqa: E731
    logical = order()
    moved = page.eval_on_selector_all("#doc > .row .relocated-note", "els => els.length")
    page.evaluate("document.querySelector('button[data-floats=\"source\"]').click()")
    source = order()
    assert sorted(source) == sorted(logical)
    assert (source != logical) == bool(moved)
    assert page.locator(".relocated-note").count() == 0
    page.evaluate("document.querySelector('button[data-floats=\"logical\"]').click()")
    assert order() == logical
    assert errors == []
    ctx.close()
