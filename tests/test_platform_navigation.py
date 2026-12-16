"""在真实工作区跨对象导航，未保存的草稿必须留在其来源。"""
from __future__ import annotations

import pytest

from conftest import single_doc_layout, wait_until
from marglot.briefs import BriefsStore, briefs_dir
from test_reference_hits import hit_site, references  # noqa: F401


@pytest.fixture
def linked_demo(demo_cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    BriefsStore(briefs_dir(demo_cfg)).set(
        "demo-brief", dict(title="核查", state="waiting", summary="总结",
                           decisions=[dict(id="result", question="补一张图吗？", type="text")]),
        session="example",
    )
    root = demo_cfg.paper("demo").manuscript
    intro = root / "sections/intro.tex"
    intro.write_text(
        intro.read_text()
        .replace(r"\begin{equation}", r"\begin{equation}\label{eq:loss}")
        .replace("Demo numbers}", r"Demo numbers}\label{tab:results}")
        + "\n%%¶ extra-01\n"
        + r"\begin{figure}\caption{View}\label{fig:view}\end{figure}"
        + "\n"
    )
    (root / "skeleton.yaml").write_text(
        "sections:\n- title: 结果\n  paras:\n  - {id: intro-01, claim: 现象}\n"
    )


def test_navigation(linked_demo, hit_site, browser):
    url, ids = hit_site
    with browser.new_context(viewport={"width": 1650, "height": 940}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(5000)
        page.goto(url, wait_until="networkidle")

        def visit(link):
            obj = page.evaluate("link=>Tiling.env.objects.resolve(link)", link)
            assert obj["ok"], obj
            assert page.evaluate("ref=>Tiling.env.objects.open(ref)", obj["ref"]), obj
            assert page.locator(".note-editor textarea").first.input_value() == "尚未保存"

        row = page.locator('.doc-root .row[data-pid="intro-01"]')
        row.locator(".row-head").hover()
        row.locator(".act-note").click()
        row.locator(".note-editor textarea").fill("尚未保存")
        visit("marglot:doc/demo/main")
        for label in ["eq:loss", "tab:results", "fig:view"]:
            visit("?paper=demo#L-en-" + label)
            page.locator(f'.row.flash:has([id="L-en-{label}"])').first.wait_for()
        visit("marglot:skeleton/demo/main#intro-01")
        page.locator(".skel-flash").first.wait_for()
        visit("marglot:evidence/demo/main/" + ids[0])
        page.locator(".ev-claim-pane").first.wait_for()
        visit("marglot:brief/demo-brief#field-summary")
        page.locator('.row.flash[data-pid="field-summary"]').first.wait_for()
        visit("marglot:brief/demo-brief#dec-result")
        page.locator('.row.flash[data-pid="dec-result"]').first.wait_for()
        visit("marglot:paper/demo/main#intro-01")
        wait_until(page, "document.querySelector('.note-editor textarea').value==='尚未保存'")
