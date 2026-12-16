"""仅用临时 demo 稿和合成 PDF 验证按引用打开文献。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from conftest import serve, single_doc_layout, tbl, wait_until
from marglot.server import create_app
from test_evidence import claim
from test_pdf_view import tiny_pdf


@pytest.fixture
def references(demo_cfg, tmp_path):
    root = demo_cfg.paper("demo").dir
    folder = root / "materials" / "references"
    folder.mkdir(parents=True)
    (folder / "one.pdf").write_bytes(tiny_pdf(3))
    (tmp_path / "outside.pdf").write_bytes(tiny_pdf(7))
    (folder / "link.pdf").symlink_to(tmp_path / "outside.pdf")
    (folder / "manifest.json").write_text(json.dumps({"entries": [
        {"key": "first", "manuscript_key": "alpha", "alias": ["alt", "A:1"], "local_file": "one.pdf"},
        {"key": "escape", "local_file": "link.pdf"},
        {"key": "bad", "local_file": "manifest.json"},
        {"key": "outside", "local_file": "../../../../outside.pdf"},
    ]}))
    local = root / "paper-session" / "evidence" / "pdfs"
    local.mkdir(parents=True)
    (local / "beta.pdf").write_bytes(tiny_pdf(2))
    (local / "external.pdf").symlink_to(tmp_path / "outside.pdf")
    return root


def test_lookup(references, demo_cfg, tmp_path):
    claims = references / "evidence" / "claims"
    claims.mkdir(parents=True)
    data = claim(id="c0001", sources=[{"bib": "cited", "pdf": "materials/references/one.pdf"}])
    record = claims / "c0001.json"
    record.write_text(json.dumps(data))
    snapshot = record.stat().st_mtime_ns
    for enabled in [False, True]:
        app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl() if enabled else {"enable": []})
        client = TestClient(app, base_url="http://127.0.0.1")
        url = "/api/papers/demo/pdf/reference"
        for key in ("first", "alpha", "alt", "A:1", "beta"):
            info = client.get(url, params={"bib": key}).json()
            assert info["version"] and info.keys() == {"bib", "version"}
            r = client.get(url + "/file", params={"bib": key})
            assert r.content == tiny_pdf(2 if key == "beta" else 3)
            assert r.headers["content-type"] == "application/pdf"
        for key in ("external", "outside", "bad", "escape", "unknown"):
            assert not client.get(url, params={"bib": key}).json()["version"]
            assert client.get(url + "/file", params={"bib": key}).status_code == 404
        for key in ("../alpha", "..", "a/b", "a\\b", "/tmp/test", "c%2Fx", "a\x00b"):
            assert client.get(url + "/file", params={"bib": key}).status_code == 400
        for pid in ("_briefs", "not-a-paper"):
            assert client.get(url.replace("demo", pid), params={"bib": "alpha"}).status_code == 404
        assert client.get(url + "/file?bib=cited").status_code == (200 if enabled else 404)
        assert record.stat().st_mtime_ns == snapshot


@pytest.fixture
def ref_url(references, demo_cfg, tmp_path):
    ms = demo_cfg.paper("demo").manuscript
    for d in (ms, ms / "zh"):
        (d / "build").mkdir(exist_ok=True)
        (d / "build" / "main.pdf").write_bytes(tiny_pdf(4))
        (d / "build" / "main.aux").write_text("".join(f"\\bibcite{{{key}}}{{{n}}}\n"
                                                        for n, key in enumerate(("alpha", "beta", "gamma"), 17)))
        (d / "build" / "main.bbl").write_text("".join(f"\\bibitem{{{key}}}\nStudy of {key}.\n"
                                                        for key in ("alpha", "beta", "gamma")))
        with (d / "sections" / "intro.tex").open("a") as stream:
            stream.write("\n%%¶ ref-01\nLiterature \\cite{alpha}, \\cite{gamma}, \\cite{alpha,beta,gamma}.\n")
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table={"enable": []})
    server, thread, url = serve(app)
    yield url + "?paper=demo"
    server.should_exit = True
    thread.join(timeout=10)


REF = ".win:has(.pdf-reference)"
SINGLE = ".cite[data-cite=alpha]:not([data-cites])"


@pytest.mark.parametrize("phone", [False, True])
def test_reference_window(ref_url, browser, phone):
    ctx = browser.new_context(viewport={"width": 390 if phone else 1600, "height": 900}, has_touch=phone)
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    page.set_default_timeout(5500)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(ref_url, wait_until="networkidle")
    single = page.locator(SINGLE).first
    if phone:
        single.tap()
        assert page.locator("#tooltip .tt-item").count() == 1
        assert not page.locator(REF).count()
        page.tap("#tooltip .tt-pdf")
        page.wait_for_selector(f"{REF} canvas")
    else:
        single.hover()
        assert "Study of alpha" in page.inner_text("#tooltip")
        page.locator(".cite[data-cite=gamma]:not([data-cites])").first.click()
        page.wait_for_selector("#toast:not([hidden])")
        assert not page.locator(REF).count()
        single.click()
        page.wait_for_selector(f"{REF} canvas")
        assert page.evaluate('Tiling.state.workspaces[1].focus') == 'w1'
        assert page.locator(REF).bounding_box()["x"] > single.bounding_box()["x"]
        assert page.inner_text(f"{REF} .pdf-npages") == "/3"
        page.fill(f"{REF} .pdf-page", "2")
        page.press(f"{REF} .pdf-page", "Enter")
        page.locator(".cite[data-cites]").first.click()
        assert page.locator("#tooltip .tt-item").count() == 3
        page.locator("#tooltip .tt-pdf").nth(1).click()
        wait_until(page, "document.querySelector('.pdf-npages').textContent === '/2'")
        assert page.locator(REF).count() == 1
        page.click(".pdf-back")
        wait_until(page, "document.querySelector('.pdf-npages').textContent === '/3' && document.querySelector('.pdf-page').value === '2'")
        single.click()
        page.keyboard.press("f")
        page.wait_for_selector(".pdf-app:not(.pdf-reference) canvas")
        assert page.locator(".pdf-app").count() == 2
        assert page.inner_text(f"{REF} .pdf-npages") == "/3"
        page.reload(wait_until="networkidle")
        page.wait_for_selector(f"{REF} canvas")
        assert page.inner_text(f"{REF} .pdf-npages") == "/3"
    assert not errors
    ctx.close()


def test_selection_and_existing_manuscript(ref_url, browser):
    """划词不能打开文献，已有稿件 PDF 不能被接管。"""
    with browser.new_context(viewport={"width": 1800, "height": 920}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(7000)
        page.goto(ref_url, wait_until="networkidle")
        single = page.locator(SINGLE).first
        single.evaluate("""el => {
          const range = document.createRange();
          range.selectNodeContents(el);
          window.getSelection().removeAllRanges();
          window.getSelection().addRange(range);
          el.click();
        }""")
        assert page.evaluate("window.getSelection().toString()") == "17"
        page.evaluate("window.getSelection().removeAllRanges()")
        page.keyboard.press("f")
        manuscript = ".win:has(.pdf-app:not(.pdf-reference))"
        page.wait_for_selector(f"{manuscript} canvas")
        assert not page.locator(REF).count()
        page.fill(f"{manuscript} .pdf-page", "3")
        page.press(f"{manuscript} .pdf-page", "Enter")
        single.dblclick()
        page.wait_for_selector(f"{REF} canvas")
        assert page.locator(REF).count() == 1
        assert page.input_value(f"{manuscript} .pdf-page") == "3"
        assert page.inner_text(f"{manuscript} .pdf-npages") == "/4"
        assert page.inner_text(f"{REF} .pdf-npages") == "/3"
