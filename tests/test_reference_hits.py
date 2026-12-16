"""用临时示例稿、文献 PDF 和证据库覆盖同一段中的多个点击目标。"""
from __future__ import annotations

import pytest

from conftest import serve, single_doc_layout, tbl, wait_until
from marglot.ext.evidence.evidence import EvidenceStore
from marglot.server import create_app
from marglot.store import Store
from test_reference_pdf import REF, references  # noqa: F401


@pytest.fixture
def hit_site(references, demo_cfg, tmp_path):  # noqa: F811 - references 是导入的夹具
    paper = demo_cfg.paper("demo")
    for folder in (paper.manuscript, paper.manuscript / "zh"):
        build = folder / "build"
        build.mkdir(exist_ok=True)
        keys = ("alpha", "beta", "gamma")
        (build / "main.aux").write_text("".join(f"\\bibcite{{{k}}}{{{n}}}\n" for n, k in enumerate(keys, 17))
                                       + "\\newlabel{sec:demo}{{23}{1}{Demo}{section.23}{}}\n")
        (build / "main.bbl").write_text("".join(f"\\bibitem{{{k}}}\nStudy of {k}.\n" for k in keys))
        with (folder / "sections" / "intro.tex").open("a") as f:
            f.write(r"""
%%¶ target-01
\section{Demo}\label{sec:demo}
%%¶ hit-01
Result \cite{alpha} holds.
%%¶ hit-02
See \cite{alpha,beta,gamma} here.
%%¶ hit-03
Section \ref{sec:demo}.
%%¶ hit-04
Only \citenum{alpha}.
%%¶ hit-05
Unavailable \cite{gamma} here.
""")
    repo = tmp_path / "evidence"
    store = EvidenceStore(repo / paper.name, pdf_base=paper.dir)
    ids = store.save_claims([
        {"type": "literature", "anchor": {"para": f"hit-0{i}", "quote": {"zh": text}}, "evidence": []}
        for i, text in enumerate(("Result [17] holds.", "See [17]–[19] here.", "Section 23", "17",
                                  "Unavailable [19] here."), 1)
    ])
    state = tmp_path / "state"
    Store(state / "demo" / "annotations.sqlite", paper.name).create(
        doc="main", para_id="hit-03", text="章节编号", lang="zh", quote="Section 23")
    app = create_app(demo_cfg, "demo", state, plugin_table=tbl(), evidence_repo=repo)
    server, thread, url = serve(app)
    try:
        yield url + "?paper=demo", ids
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def row(i):
    return f'.win[data-id=w1] [data-pid=hit-0{i}] .cell[data-lang=zh]'


@pytest.mark.parametrize("touch", [False, True])
def test_citation_and_evidence(hit_site, browser, touch):
    url, ids = hit_site
    with browser.new_context(viewport={"width": 390 if touch else 1600, "height": 980}, has_touch=touch) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(4000)
        page.goto(url, wait_until="networkidle")
        cite = page.locator(row(1) + " .cite .ev-mark")
        if touch:
            cite.tap()
            assert not page.locator(".ev-pane").count()
            page.tap("#tooltip .tt-pdf")
        else:
            cite.scroll_into_view_if_needed()
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            cite.hover()
            assert page.locator("#tooltip").is_visible()
            assert "Study of alpha" in page.inner_text("#tooltip")
            cite.click()
        page.wait_for_selector(REF + " canvas")
        assert not page.locator(".ev-pane").count()
        if touch:
            return
        page.locator(row(2) + " .citegroup > .ev-mark").nth(1).click()
        assert page.locator("#tooltip .tt-item").count() == 3
        page.locator("#tooltip .tt-pdf").nth(1).click()
        wait_until(page, "document.querySelector('.pdf-npages').textContent === '/2'")
        page.locator(row(5) + " .cite .ev-mark").click()
        wait_until(page, "document.querySelector('#toast').textContent.includes('暂无本地 PDF')")
        assert not page.locator(".ev-pane").count()
        page.locator(row(1) + " .ev-mark").first.click()
        wait_until(page, f"document.querySelector('.ev-id')?.innerText === '{ids[0]}'")


def test_xref_badges(hit_site, browser):
    url, ids = hit_site
    with browser.new_context(viewport={"width": 1600, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(4000)
        page.goto(url, wait_until="networkidle")
        xref = page.locator(row(3) + " a.xref")
        assert xref.locator(".ev-mark").count() and xref.locator("mark.qmark").count()
        assert page.locator(row(4) + " .cite .ev-mark").count() == 1
        assert not page.locator(".xref .ev-badge, .citegroup .ev-badge, .cite .ev-badge").count()
        xref.click(modifiers=["Shift"])
        page.wait_for_selector('.win:not([data-id=w1]) [data-pid=target-01]')
        assert not page.locator(".ev-pane").count()
        for i in (3, 4):
            badge = page.locator(f'.win[data-id=w1] [data-pid=hit-0{i}] .ev-badge')
            if i == 3:
                badge.click()
            else:
                badge.press("Enter")
            wait_until(page, f"document.querySelector('.ev-id')?.innerText === '{ids[i-1]}'")
        assert not page.locator(REF).count()


def test_select_then_change_target(hit_site, browser):
    """选字不触发导航。慢请求完成前已改点证据时，保留后一次操作。"""
    url, ids = hit_site
    with browser.new_context(viewport={"width": 1600, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(4000)
        page.goto(url, wait_until="networkidle")
        cite = page.locator(row(1) + " .cite .ev-mark")
        cite.evaluate("""el => {
            const range = document.createRange();
            range.selectNodeContents(el);
            getSelection().removeAllRanges();
            getSelection().addRange(range);
            el.click();
        }""")
        assert page.evaluate("getSelection().toString()") == "17"
        assert not page.locator(".ev-pane, .pdf-reference").count()
        page.evaluate("getSelection().removeAllRanges()")
        held = []
        pattern = "**/pdf/reference?*"
        page.route(pattern, lambda route: held.append(route))
        with page.expect_request(pattern):
            page.locator(row(1) + " .citegroup > .ev-mark").first.click()
        page.locator(row(1) + " .ev-badge").click()
        wait_until(page, f"document.querySelector('.ev-id')?.innerText === '{ids[0]}'")
        with page.expect_response(pattern) as pending:
            held[0].continue_()
        pending.value.finished()
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        assert not page.locator(REF).count()
