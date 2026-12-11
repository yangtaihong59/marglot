"""浏览器端：文档窗口顶部的“解析问题”提示——渲染器没认出的环境 / 宏常驻提示，“定位”依次跳到正文里的未识别标记；
没有问题时不显示；点标记弹出处理方式菜单并写入论文的 [render]。只用临时目录里的虚构最小论文。"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, single_doc_layout, wait_until  # noqa: E402
from test_multiwork import mini_paper, write  # noqa: E402

DOC = r"""
\documentclass{article}
\begin{document}
%%¶ intro-01{zh}
Plain paragraph.

%%¶ intro-02{zh}
\begin{mystery}Odd body.\end{mystery} and \weirdmacro{x}.
\end{document}
"""


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    from marglot import config as configmod
    from marglot.server import create_app

    root = tmp_path_factory.mktemp("issues-ui")
    repo = root / "repo"
    repo.mkdir()
    ms = mini_paper(repo, "2030-a", letter=False) / "manuscript-ieee"
    write(ms / "main.tex", DOC.replace("{zh}", " zh=00000000"))
    write(ms / "zh" / "main.tex", DOC.replace("{zh}", ""))
    mini_paper(repo, "2030-b", letter=False)
    ms = mini_paper(repo, "2030-c", letter=False) / "manuscript-ieee"  # 菜单测试会改它的 paper-review.toml
    write(ms / "main.tex", DOC.replace("{zh}", " zh=00000000"))
    write(ms / "zh" / "main.tex", DOC.replace("{zh}", ""))
    cfg = configmod.load(write(root / "config.toml", f'repo = "{repo}"\n'))
    app = create_app(cfg, "2030-a", root / "state")
    server, thread, url = serve(app)
    yield url, repo
    server.should_exit = True
    thread.join(timeout=10)


def open_paper(browser, url, paper):
    ctx = browser.new_context(viewport={"width": 1500, "height": 900})
    single_doc_layout(ctx, paper)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + f"?paper={paper}", wait_until="networkidle")
    page.wait_for_selector(".win .doc-root > .row")
    return ctx, page, errors


def test_parse_issues_bar_lists_and_locates(site, browser):
    ctx, page, errors = open_paper(browser, site[0], "2030-a")
    bar = ".win .doc-issues"
    page.wait_for_selector(bar, state="visible")
    text = page.inner_text(bar)
    assert r"\begin{mystery}" in text and r"\weirdmacro" in text
    page.click(bar + " .issue-next")
    wait_until(page, "document.querySelector('#toast').textContent.includes('第 1 /')")
    assert errors == []
    ctx.close()


def test_no_issues_no_bar(site, browser):
    ctx, page, errors = open_paper(browser, site[0], "2030-b")
    page.wait_for_timeout(300)
    assert not page.is_visible(".win .doc-issues")
    assert errors == []
    ctx.close()


def test_marker_menu_writes_render_rule_and_rerenders(site, browser):
    """点未识别标记弹出处理方式菜单；选“透明包装”后写入论文 paper-review.toml 的 [render]，文档重载后标记消失。"""
    url, repo = site
    ctx, page, errors = open_paper(browser, url, "2030-c")
    mark = '.win .cell.en .unk-mark[data-unk="mystery"]'
    page.wait_for_selector(mark)
    page.click(mark)
    page.wait_for_selector(".unk-menu button[data-rule]")
    assert "mystery" in page.inner_text(".unk-menu .unk-menu-head")
    assert page.eval_on_selector_all(".unk-menu button", "bs => bs.map(b => b.dataset.rule)") == [
        "wrap", "heading", "drop", "text", "box"]
    page.click('.unk-menu button[data-rule="wrap"]')
    wait_until(page, "!document.querySelector('.win .unk-mark[data-unk=\"mystery\"]') && "
                     "!!document.querySelector('.win .unk-mark[data-unk=\"weirdmacro\"]')")
    assert not page.is_visible(".unk-menu")
    assert (repo / "2030-c" / "paper-review.toml").read_text(encoding="utf-8").endswith('[render]\nwrap = ["mystery"]\n')
    assert "Odd body." in page.inner_text(".win .doc-root")
    assert errors == []
    ctx.close()
