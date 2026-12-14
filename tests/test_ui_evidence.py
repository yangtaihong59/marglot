"""浏览器端：证据（句内标记与徽标、编号漂移后的引用忽略规则、应用“证据”的单条主张与作者确认、段落筛选、
总览分组与筛选、e 跳转）与图表位置开关。"""

from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, wait_until  # noqa: E402
from test_ui_apps import open_app  # noqa: E402
from test_ui_shell import open_shell  # noqa: E402

from marglot.document import PaperState  # noqa: E402
from marglot.ext.evidence import evidence as ev  # noqa: E402
from marglot.server import create_app  # noqa: E402

W1 = ".win[data-id=w1]"
EV = ".win .ev-pane"


@pytest.fixture(scope="module")
def ev_url(cfg, tmp_path_factory):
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
    server, thread, url = serve(app)
    yield url, store, ids, seg
    server.should_exit = True
    thread.join(timeout=5)


def test_evidence_marks_window_confirm_filter(ev_url, browser):
    """句内标记与徽标（编号漂移后仍标出）、点标记打开应用“证据”、作者确认、段落筛选“证据”、总览分组与筛选、e 跳转。"""
    url, store, ids, seg = ev_url
    ctx, page, errors = open_shell(browser, url)
    page.wait_for_selector(f'{W1} .ev-badge[data-claim="{ids[0]}"]')
    # 句内标记在中文段内，失锚的主张放在段落头。
    mark = f'{W1} .cell[data-lang="zh"] .ev-mark[data-claim="{ids[0]}"]'
    assert page.locator(mark).count() >= 1
    # 编号已漂移的引文仍标出，且标记覆盖页面上的原文（含当前编号）。
    marked = page.eval_on_selector_all(mark, "els => els.map((e) => e.textContent).join('')")
    assert re.sub(r"\s+", "", marked) == re.sub(r"\s+", "", seg)
    assert page.locator(f'{W1} .row-head .ev-badge.unanchored[data-claim="{ids[1]}"]').count() == 1
    # 徽标没有文字节点（字形由伪元素绘制），不影响批注引文匹配。
    assert page.evaluate(f"document.querySelector('{W1} .ev-badge[data-claim=\"{ids[0]}\"]').textContent") == ""
    assert page.inner_text("#ev-chip") == "证据 1" and "待作者确认 1" in page.get_attribute("#ev-chip", "title")

    # e：跳到下一条待作者确认的主张并在应用“证据”里打开它
    page.click(f"{W1} .win-title")
    page.keyboard.press("e")
    wait_until(page, f"(document.querySelector('.win-tools .ev-id') || {{}}).innerText === '{ids[0]}'")
    page.click(f'{W1} .ev-badge[data-claim="{ids[0]}"]')
    page.wait_for_selector(".win-tools .ev-id")
    assert "待作者确认" in page.inner_text(f"{EV} .ev-head")
    assert "m1" in page.inner_text(EV) and "调整权重" in page.inner_text(EV)
    page.click('.win-tools [data-act="confirm"]')
    wait_until(page, f"document.querySelector('{EV} .ev-head')?.innerText.includes('已核实')")
    assert store.attestations()[-1]["kind"] == "author"
    wait_until(page, "document.querySelector('#ev-chip').title.includes('待作者确认 0')")  # 阅读窗口异步重载后再按 e
    page.click(f"{W1} .win-title")
    page.keyboard.press("e")
    wait_until(page, "document.querySelector('#toast').textContent.includes('没有待作者确认的证据')")

    # 段落筛选“证据：失效或失锚”：只剩 res-03
    page.click(f"{W1} .win-more")
    page.select_option('#win-menu .menu-app [data-f="evidence"]', "problem")
    # 作者确认后阅读窗口重载证据，筛选随之重算
    visible = f"[...document.querySelectorAll('{W1} .doc-root > .row.block')].filter((e) => !e.hidden).map((e) => e.dataset.pid).join()"
    wait_until(page, f"{visible} === 'res-03'")
    page.mouse.click(400, 600)
    assert page.locator(f'{W1} .doc-chips .chip-f[data-filter="evidence"]').count() == 1
    page.click(f'{W1} .doc-chips .chip-f[data-filter="evidence"] button')

    page.click("#ev-chip")
    page.wait_for_selector(f"{EV}.ev-overview tr[data-claim]")
    ov = f"{EV}.ev-overview"
    assert page.locator(f"{ov} tr[data-claim]").count() == 2
    # 默认按节分组：组标题是节名与条数；切到按状态后每个状态一组；状态筛选只留一条。
    heads = page.eval_on_selector_all(f"{ov} .ev-group-head", "els => els.map((e) => e.innerText)")
    assert len(heads) == 1 and "结果" in heads[0] and "2 条" in heads[0]
    page.click('.win-tools [data-group="status"]')
    assert page.locator(f"{ov} .ev-group-head").count() == 2
    page.select_option(".win-tools .ev-filter", "unverified")
    assert page.locator(f"{ov} tr[data-claim]").count() == 1
    page.select_option(".win-tools .ev-filter", "")
    assert page.inner_text(f'{ov} tr[data-claim="{ids[0]}"] .ev-col-pdf') == "0/1"
    page.click(f'{ov} tr[data-claim="{ids[1]}"]')
    wait_until(page, f"(document.querySelector('.win-tools .ev-id') || {{}}).innerText === '{ids[1]}'")
    assert errors == []
    ctx.close()


def test_float_order_toggle(ev_url, browser):
    """设置里“图表位置”切到 LaTeX 源码，行顺序改为源码顺序、搬移提示消失；切回恢复。"""
    url, _, _, _ = ev_url
    ctx, page, errors = open_shell(browser, url)
    rows = f"{W1} .doc-root > .row.block"
    order = lambda: page.eval_on_selector_all(rows, "els => els.map((e) => e.dataset.pid)")  # noqa: E731
    logical = order()
    moved = page.locator(f"{W1} .relocated-note").count()
    open_app(page, "设置")
    page.click('.win .settings-pane [data-pref=floats] [data-v=source]')
    source = order()
    assert sorted(source) == sorted(logical)
    assert (source != logical) == bool(moved)
    assert page.locator(f"{W1} .relocated-note").count() == 0
    page.click('.win .settings-pane [data-pref=floats] [data-v=logical]')
    assert order() == logical
    assert errors == []
    ctx.close()


PHONE = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}


def test_phone_evidence_is_bottom_sheet(ev_url, browser):
    """手机上点徽标，应用“证据”从底部滑出、铺满宽度、贴底。"""
    url, _, ids, _ = ev_url
    ctx, page, errors = open_shell(browser, url, **PHONE)
    badge = f'{W1} .ev-badge[data-claim="{ids[0]}"]'
    page.wait_for_selector(badge)
    page.evaluate(f"document.querySelector('{badge}').scrollIntoView({{block: 'center'}})")
    page.locator(badge).first.click()
    page.wait_for_selector(".win.sheet .win-tools .ev-id")
    page.wait_for_timeout(350)
    box = page.locator(".win.sheet").bounding_box()
    assert box["width"] >= 389 and box["y"] > 100 and abs(box["y"] + box["height"] - 844) < 2, box
    assert page.inner_text(".win.sheet .ev-id") == ids[0]
    assert errors == []
    ctx.close()


def test_phone_evidence_overview_cards(ev_url, browser):
    """手机上总览是卡片（≥ 44 px、无横向滚动），点一条看详情。"""
    url, _, ids, _ = ev_url
    ctx, page, errors = open_shell(browser, url, **PHONE)
    page.wait_for_selector(f'{W1} .ev-badge[data-claim="{ids[0]}"]')
    page.click("#m-launch")
    page.click('#launcher-list li:has(.li-label:text-is("证据"))')
    ov = ".win:not(.behind) .ev-pane.ev-overview"
    page.wait_for_selector(f"{ov} tr[data-claim]")
    scroll = page.eval_on_selector(f"{ov} .ev-scroll", "e => [e.scrollWidth, e.clientWidth]")
    assert scroll[0] <= scroll[1] + 1  # 无横向滚动
    rows = page.locator(f"{ov} tr[data-claim]")
    for i in range(rows.count()):
        box = rows.nth(i).bounding_box()
        assert box["height"] >= 44 and box["width"] <= 391
    assert page.locator(f"{ov} .ev-group-head").count() == 1
    page.locator(f'{ov} tr[data-claim="{ids[0]}"]').click()
    wait_until(page, f"(document.querySelector('.win:not(.behind) .ev-id') || {{}}).innerText === '{ids[0]}'")
    text = page.inner_text(".win:not(.behind) .ev-pane")
    assert "被引文献" in text and "没有本地 PDF" in text
    assert errors == []
    ctx.close()


def test_evidence_error_and_retry(ev_url, browser):
    url, _, _, _ = ev_url
    ctx, page, errors = open_shell(browser, url)
    route = "**/api/papers/*/evidence?*"
    page.route(route, lambda r: r.fulfill(status=503, json={"detail": "测试读取失败"}))
    page.reload(wait_until="networkidle")
    page.wait_for_selector(f"{W1} .ev-error")
    assert page.is_visible(f"{W1} .row") and page.inner_text("#ev-chip") == "证据载入失败"
    page.click("#ev-chip")
    pane = page.locator(".win.focused .win-body")
    pane.locator(".ev-error").wait_for()
    assert "测试读取失败" in pane.inner_text()
    assert "0 条" not in pane.inner_text() and "没有符合" not in pane.inner_text()
    page.unroute(route)
    pane.locator(".ev-retry").click()
    pane.locator(".ev-overview").wait_for()
    assert "2 条" in pane.inner_text()
    page.wait_for_selector(f"{W1} .ev-badge")
    assert not errors
    ctx.close()


def test_evidence_decisions_lock_and_retry(ev_url, browser):
    url, _, ids, _ = ev_url
    ctx, page, errors = open_shell(browser, url)
    page.click(f'{W1} .ev-badge[data-claim="{ids[0]}"]')
    head = page.locator(".win-tools:has(.ev-id)")
    form = page.locator(".ev-reject")
    head.locator("[data-act=reject]").click()
    assert head.locator("[data-act=confirm]").is_hidden()
    assert page.locator(".ev-pane [data-act=revoke]").is_hidden()
    assert form.locator(".composer-bar").get_by_role("button", name="提交（Enter）").is_enabled()
    form.locator("textarea").fill("请复核原文")
    page.keyboard.press("Escape")
    assert form.is_hidden()
    head.locator("[data-act=reject]").click()
    assert form.locator("textarea").input_value() == "请复核原文"
    pending = []
    page.route("**/evidence/*/author", lambda r: pending.append(r))
    with page.expect_request("**/evidence/*/author"):
        form.locator("[type=submit]").click()
    assert form.locator("button:enabled, textarea:enabled").count() == 0
    assert head.locator("button:enabled").count() == 0
    form.evaluate("f => f.requestSubmit()")
    assert len(pending) == 1
    pending[0].fulfill(status=503, json={"detail": "保存失败"})
    page.wait_for_selector(".ev-reject textarea:enabled")
    assert form.locator("textarea").input_value() == "请复核原文"
    assert head.locator("[data-act=confirm]").is_hidden()
    form.get_by_role("button", name="取消").click()
    assert form.is_hidden()
    with page.expect_request("**/evidence/*/author"):
        head.locator("[data-act=confirm]").click()
    assert head.locator("[data-act=reject]").is_disabled()
    pending[1].fulfill(status=503, json={"detail": "保存失败"})
    page.wait_for_selector(".win-tools [data-act=confirm]:enabled")
    assert not errors
    ctx.close()


@pytest.mark.parametrize("context", [{"viewport": {"width": 930, "height": 840}}, PHONE])
def test_data_sources_narrow(demo_cfg, tmp_path, monkeypatch, browser, context):
    from conftest import single_doc_layout
    from test_evidence_data import bind_cell, sample

    _, _, _, call = sample(demo_cfg, tmp_path, monkeypatch)
    cid = bind_cell(call)["claim"]
    nums = call("data-list", "--para", "intro-01")["items"]
    body = [call("data-bind", "--write", spec={"bindings": [{"ref": "winsA", "position": n["id"]}]})["claim"]
            for n in nums if n["display"] == "16"]
    app = create_app(demo_cfg, "demo", tmp_path/"state", plugin_table={"enable": ["evidence", "evidence-ui"]})
    server, thread, url = serve(app)
    ctx = browser.new_context(**context)
    try:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.goto(url + "?paper=demo", wait_until="networkidle")
        mark = page.locator(f'.ev-mark[data-claim="{cid}"]')
        assert mark.inner_text() == "16"
        assert [page.locator(f'.ev-mark[data-claim="{c}"]').inner_text() for c in body] == ["16", "16"]
        mark.click()
        pane = page.locator(".win:has(.ev-data)")
        pane.locator(".ev-source").first.wait_for()
        assert "15 / 22" in pane.inner_text() and "1 / 6" in pane.inner_text()
        assert "汇总复算一致" in pane.inner_text()
        pane.locator(".ev-source summary").first.click()
        pane.locator(".ev-source .ev-params summary").first.click()
        assert "SHA-256" in pane.inner_text() and str(tmp_path) not in pane.inner_text()
        assert pane.locator(".ev-body").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        menu = pane.locator(".win-more").bounding_box()
        close = pane.locator('.win-ctl [aria-label="收起"]:visible, .win-ctl [aria-label="关闭"]:visible').bounding_box()
        assert menu["y"] == close["y"] and close["x"] > menu["x"]
        if context == PHONE:
            assert "sheet" in pane.get_attribute("class")
            assert menu["width"] >= 44 and close["height"] >= 44
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=5)
