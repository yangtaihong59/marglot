"""文献阅读扩展。临时稿件和真实 PDF.js，网络合同单独固定以覆盖歧义和失败重试。"""
from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

import pytest

from conftest import serve, single_doc_layout, tbl, wait_until
from marglot.ext.evidence.evidence import EvidenceStore
from marglot.server import create_app


def sample_pdf() -> bytes:
    """三页 Helvetica 文字层，无外部字体或编译依赖。"""
    rows = [
        ["Field observations.", "We study errors in coastal navigation.", "Our method uses a robust estimator.", "A shared phrase."],
        ["Evaluation", "The estimator reduced", "the median error by 24 percent.",
         "We tested six coastal routes.", "Results show lower errors.", "A shared phrase."],
        ["Limits.", "The test was confined to shallow water.", "One limitation is the sample size."],
    ]
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [4 0 R 6 0 R 8 0 R] /Count 3 >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for num, lines in enumerate(rows):
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 540] /Resources << /Font << /F 3 0 R >> >>"
                    f" /Contents {num * 2 + 5} 0 R >>")
        stream = "BT /F 19 Tf 34 475 Td (" + lines[0] + ") Tj /F 15 Tf 0 -48 Td " + " ".join(
            f"({line}) Tj 0 -23 Td" for line in lines[1:]) + " ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out = b"%PDF-1.4\n"
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{i:010d} 00000 n \n" for i in offsets).encode()
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()


@pytest.fixture
def site(demo_cfg, tmp_path):
    paper = demo_cfg.paper("demo")
    folder = paper.dir / "materials" / "references"
    folder.mkdir(parents=True)
    pdf = folder / "field.pdf"
    pdf.write_bytes(sample_pdf())
    (folder / "manifest.json").write_text(json.dumps({"entries": [{"key": "Field", "local_file": pdf.name}]}))
    for lang in (paper.manuscript, paper.manuscript / "zh"):
        build = lang / "build"
        build.mkdir(exist_ok=True)
        (build / "main.aux").write_text(r"\bibcite{Field}{17}" + "\n" + r"\bibcite{Missing}{18}" + "\n")
        (build / "main.bbl").write_text("\\bibitem{Field}\nField observations.\n")
        with (lang / "sections" / "intro.tex").open("a") as f:
            f.write(r"""
%%¶ field-01
The trial reduced the error \cite{Field}.
%%¶ field-02
Depth was limited \cite{Field}.
%%¶ field-03
A related work \cite{Missing}.
""")
    excerpts = [("The estimator reduced the median error by 24 percent.", "估计器使中位误差降低了 24%。"),
                ("We tested six coastal routes.", "试验覆盖六条近岸航线。"),
                ("The test was confined to shallow water.", "试验仅在浅水中进行。")]
    store = EvidenceStore(tmp_path / "evidence" / paper.name, pdf_base=paper.dir)
    ids = store.save_claims([{
        "type": "literature", "statement": statement,
        "anchor": {"para": f"field-0{i}", "quote": {"zh": quote}, "cite": ["Field"]},
        "evidence": [{"kind": "excerpt", "source": {"bib": "Field", "page": i + 1, "pdf": "materials/references/field.pdf"},
                      "original": orig, "translation": trans} for orig, trans in section],
    } for i, statement, quote, section in [(1, "近岸航行试验中误差有所降低。", "The trial reduced the error [17].", excerpts[:2]),
                                            (2, "研究仅覆盖浅水区域。", "Depth was limited [17].", excerpts[2:])]])
    store.save_claims([{
        "type": "literature", "statement": "另有研究。",
        "anchor": {"para": "field-03", "quote": {"zh": "A related work [18]."}, "cite": ["Missing"]},
        "evidence": [{"kind": "excerpt", "source": {"bib": "Missing", "page": 3},
                      "original": "Earlier studies.", "translation": "早期研究。"}],
    }])
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl(), evidence_repo=tmp_path / "evidence")
    server, thread, url = serve(app)
    try:
        with urlopen(url + "api/papers/demo/pdf/reference?bib=Field", timeout=10) as r:
            meta = json.load(r)
        yield url + "?paper=demo", meta["version"], ids, excerpts
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def stub(page, site):
    _, stamp, ids, excerpts = site
    posts = []
    items = [dict(id=f"x{index}", kind="evidence", doc="main", para=f"field-0{1 if index < 2 else 2}",
                  claim=ids[index // 2], original=original, translation=translation, page=2 + index // 2,
                  statement="本文试验中的误差降低。", overall={"status_name": "待作者确认"}, location="matched",
                  verdict="partial", reason="覆盖近岸航线。", suggestion="注明试验范围。")
             for index, (original, translation) in enumerate(excerpts)]
    items.append(dict(id="amb", kind="note", original="A shared phrase.", location="ambiguous", page=None))

    def respond(route):
        q = parse_qs(urlsplit(route.request.url).query)
        if route.request.method == "POST":
            body = route.request.post_data_json
            posts.append(body)
            if body["action"] == "create":
                items.append({**body, "id": "mine", "kind": "note", "location": "manual", "notes": body["text"]})
            if body["action"] == "request":
                items[0]["history"] = [{"author": "user", "action": "request", "text": body["text"]}]
        route.fulfill(json=dict(bib=q["bib"][0], version=stamp, fingerprint="fp", items=items, tasks=[],
                                summary={"kind": "agent", "method": "测试近岸航行", "question": "估计是否准确？"}))

    page.route("**/pdf/reference/evidence?*", respond)
    return posts


def start(page, site):
    page.set_default_timeout(6000)
    page.goto(site[0], wait_until="networkidle")
    page.locator("[data-pid=field-01] .ev-badge").first.click()
    page.wait_for_selector(".pdf-reference canvas")
    page.wait_for_selector(".pe-mark[data-id=x0]")


def test_reader(site, browser):
    with browser.new_context(viewport={"width": 1800, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        posts = stub(page, site)
        start(page, site)
        assert not page.locator(".ev-pane").count()
        assert page.locator(".pe-card").count() == 2
        wait_until(page, "document.querySelectorAll('.pe-mark[data-id=x0]').length >= 2")
        assert page.locator('.page[data-page-number="2"] .pe-mark.active').count()
        assert "部分支持" in page.inner_text(".pe-card.active")
        assert "整条主张" in page.inner_text(".pe-card.active")
        assert not page.locator(".pe-summary").evaluate("el => el.open")
        page.click(".pe-summary summary")
        assert "测试近岸航行" in page.inner_text(".pe-summary")
        page.click(".pe-summary summary")
        page.wait_for_selector(".pe-lines path", state="attached")
        boxes = page.locator(".pe-card").evaluate_all("els=>els.map(x=>x.getBoundingClientRect())")
        assert boxes[1]["top"] >= boxes[0]["bottom"] + 8
        page.select_option(".pe-scope", "all")
        assert "待定位" in page.inner_text(".pe-card[data-id=amb]")
        assert not page.locator(".pe-mark[data-id=amb]").count()
        page.locator(".pe-card[data-id=x0] .pe-card-more").click()
        page.click(".ui-popover [data-act=request]")
        page.fill(".pe-compose textarea", "说明适用范围")
        page.click(".pe-compose [type=submit]")
        page.get_by_text("说明适用范围", exact=False).last.wait_for()
        assert posts[-1] == {"action": "request", "id": "x0", "text": "说明适用范围", "fingerprint": "fp"}
        page.locator("[data-pid=field-02] .cite").first.click()
        page.wait_for_selector(".pe-card[data-id=x2].active")
        assert page.locator(".pdf-reference").count() == 1
        page.wait_for_selector('.page[data-page-number="3"] .pe-mark.active')
        assert not errors


def test_selection(site, browser):
    with browser.new_context(viewport={"width": 1800, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        posts = stub(page, site)
        start(page, site)
        page.locator('.page[data-page-number="2"] .textLayer span').filter(has_text="six coastal").first.scroll_into_view_if_needed()
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        page.locator('.page[data-page-number="2"] .textLayer span').filter(has_text="six coastal").first.evaluate(
            """el => { const range = document.createRange(); range.selectNodeContents(el);
            getSelection().removeAllRanges(); getSelection().addRange(range); }""")
        page.click(".pe-quick")
        page.fill(".pe-compose textarea", "选字测试")
        page.click(".pe-compose [type=submit]")
        page.wait_for_selector(".pe-card[data-id=mine]")
        body = posts[-1]
        assert body["kind"] == "note" and "six coastal" in body["original"]
        assert body["page"] == 2 and body["rects"][0]["w"] > 0
        assert body["text"] == "选字测试"
        page.set_viewport_size({"width": 1150, "height": 820})
        page.wait_for_selector(".pe-narrow")
        page.click(".pe-toggle")
        page.wait_for_selector(".pe-card[data-id=mine]")
        page.click(".pe-toggle")
        assert not page.locator(".pe-rail").is_visible()


def test_extension_lifecycle(site, browser):
    with browser.new_page() as page:
        page.goto(site[0], wait_until="networkidle")
        out = page.evaluate("""() => {
          const { readerExt, env } = Tiling;
          const seen = [];
          const spec = {attach: () => ({provides:{hi:'ok'},destroy:()=>seen.push('disposed')})};
          const off = readerExt('test', 'pdf-view', spec);
          readerExt('test', 'not-installed', {...spec, name:'off'});
          try { readerExt('test', 'pdf-view', spec); } catch (e) { seen.push('duplicate'); }
          let ext = env.attachReader('test', {});
          seen.push(ext.part('hi')); ext.destroy(); ext.destroy();
          const off2 = readerExt('test', 'pdf-view', {...spec, name:'other'});
          try { env.attachReader('test', {}); } catch (e) { seen.push('service'); }
          off(); off2();
          seen.push(env.attachReader('test', {}).part('hi'));
          return seen;
        }""")
        assert out == ["duplicate", "ok", "disposed", "disposed", "disposed", "service", None]


def test_pointer_selection_zoom_and_retry(site, browser):
    """拖选中工具栏不得推动文字。选字服务失败后保留同一份草稿，缩放后仍定位原句。"""
    with browser.new_context(viewport={"width": 1800, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        posts = stub(page, site)
        start(page, site)
        line = page.locator('.page[data-page-number="2"] .textLayer span').filter(has_text="six coastal").first
        line.scroll_into_view_if_needed()
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        line.evaluate("el => { const s = el.closest('.pdf-scroll'); s.scrollTop += el.getBoundingClientRect().top - s.getBoundingClientRect().top - s.clientHeight / 2; }")
        page.evaluate("() => new Promise(r => requestAnimationFrame(r))")
        box = line.bounding_box()
        x, y = box["x"], box["y"] + box["height"] / 2
        page.mouse.move(x + 1, y)
        page.mouse.down()
        page.mouse.move(x + 32, y, steps=5)
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        assert line.bounding_box()["y"] == box["y"]
        assert not page.locator(".pe-quick").is_visible()
        page.mouse.move(x + box["width"] - 1, y, steps=15)
        page.mouse.up()
        page.click(".pe-card[data-id=x0] .pe-card-more")
        page.click(".ui-popover [data-act=excerpt]")
        page.fill(".pe-compose textarea", "核实范围")
        page.route("**/pdf/reference/evidence?*", lambda route: route.fulfill(status=409, json={"detail": "稍后重试"}), times=1)
        page.click(".pe-compose [type=submit]")
        page.wait_for_selector(".pe-compose [type=submit]:enabled")
        assert page.input_value(".pe-compose textarea") == "核实范围"
        page.click(".pe-compose [type=submit]")
        page.wait_for_selector(".pe-card[data-id=mine]")
        assert posts[-1]["original"] == "We tested six coastal routes."
        assert posts[-1]["kind"] == "judge" and posts[-1]["claim"] == site[2][0]
        assert posts[-1]["statement"] == "本文试验中的误差降低。"
        mark = page.locator(".pe-mark[data-id=mine]").first
        width = mark.bounding_box()["width"]
        page.locator(".pdf-zoom select").select_option("1.5")
        # PDF.js 会移除旧文字层再完成缩放，等待新一帧而不持有旧节点。
        wait_until(page, """(async w => {
            const mark = document.querySelector('.pe-mark[data-id=mine]');
            if (!mark || mark.getBoundingClientRect().width <= w) return false;
            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            return mark.isConnected && mark.getBoundingClientRect().width > w;
        })(%s)""" % json.dumps(width))
        page.wait_for_selector(".pe-lines path.active", state="attached")
        mark.scroll_into_view_if_needed()
        box = mark.bounding_box()
        page.mouse.click(box["x"] + 15, box["y"] + box["height"] / 2)
        page.wait_for_selector(".pe-card[data-id=x1].active")
        page.click(".pe-card[data-id=x1] .pe-card-more")
        page.click(".ui-popover [data-act=paper]")
        wait_until(page, "location.hash === '#field-01'")


def test_missing_pdf_distinguishes_claim_and_citation(site, browser):
    with browser.new_context(viewport={"width": 1800, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(5000)
        page.goto(site[0], wait_until="networkidle")
        page.locator("[data-pid=field-03] .cite").first.click()
        page.locator("#toast").filter(has_text="暂无本地 PDF").wait_for(state="visible")
        assert not page.locator(".pdf-reference, .ev-pane").count()
        page.locator("[data-pid=field-03] .ev-badge").first.click()
        page.wait_for_selector(".ev-claim-pane")
        assert "早期研究。" in page.inner_text(".ev-claim-pane")
        assert not page.locator(".pdf-reference").count()


def test_late_missing_pdf_does_not_reopen_claim(site, browser):
    with browser.new_context(viewport={"width": 1800, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(5000)
        page.goto(site[0], wait_until="networkidle")
        pattern = "**/pdf/reference?bib=Missing"
        held = []
        page.route(pattern, lambda route: held.append(route))
        with page.expect_request(pattern):
            page.locator("[data-pid=field-03] .ev-badge").first.click()
        page.locator("[data-pid=field-01] .cite").first.click()
        page.wait_for_selector(".pdf-reference canvas")
        with page.expect_response(pattern) as pending:
            held[0].continue_()
        pending.value.finished()
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        assert not page.locator(".ev-pane").count()


def test_shared_reference_card(site, browser):
    """真实摘录，而非手工新增的 PDF 批注，也能独立完结和重开。"""
    with browser.new_context(viewport={"width": 1800, "height": 980}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(7000)
        page.goto(site[0], wait_until="networkidle")
        page.locator("[data-pid=field-01] .ev-badge").first.click()
        card = page.locator(".pdf-reference article.review-card[data-source=pdf]").first
        card.wait_for()
        title = card.locator("blockquote").inner_text()
        with page.expect_response("**/papers/demo/notes") as response:
            assert not card.locator("[data-note-action=delete]").count()
            card.locator(".pe-card-more").click()
            page.click(".ui-popover [data-note-action=close]")
        assert response.value.ok
        target = response.value.request.post_data_json["target"]
        assert target["bib"] == "Field" and target["fingerprint"] and target["claim"] == site[2][0]
        card.locator(".review-closed").wait_for()
        card.locator(".pe-card-more").click()
        page.click(".ui-popover [data-note-action=reopen]")
        card.locator(".review-closed").wait_for(state="detached")
        card.locator(".pe-card-more").click()
        page.wait_for_selector(".ui-popover [data-note-action=close]")
        assert card.locator("blockquote").inner_text() == title
        assert not card.locator(".review-closed").count()
