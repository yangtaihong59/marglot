"""表格的改动对比：对比视图里表格仍按表格显示，按行对齐、改动的单元格内做逐字差分，整行增删用底色标出。

浏览器端用 demo 稿件（表 intro-03 改一格、加一行）；格数变化与整行删除用渲染器直接测。"""

from __future__ import annotations

import pytest
from conftest import tbl

from marglot.ext.latex.diff import diff_html, tokens, whole
from marglot.ext.latex.render import Node
from marglot.server import create_app

OLD_ROWS = "A & B \\\\\n1 & 2 \\\\\n"
NEW_ROWS = "A & B \\\\\n1 & 3 \\\\\n5 & 6 \\\\\n"


def table(*rows: list[str]) -> list:
    trs = [Node("tr", {}, [Node("td", {"class": "al-c"}, [text]) for text in row]) for row in rows]
    return [Node("div", {"class": "table-wrap"}, [Node("table", {"class": "tex-table"}, [Node("tbody", {}, trs)])])]


def test_table_diff_rows_and_columns():
    old = tokens(table(["名称", "值"], ["甲", "1"], ["乙", "2"]), "zh")
    new = tokens(table(["名称", "值", "备注"], ["甲", "1", "新"]), "zh")
    out = diff_html(old, new, "zh")
    assert out.count("<table") == 1 and "dcell" not in out
    # 表头行加了一列：原有两格不变，多出的格标为新增
    assert '<td class="al-c dc-add"><ins class="d">备注</ins></td>' in out
    # “乙”那一行整行删去，仍是表格的一行
    assert '<tr class="dr-del"><td class="al-c dc-del"><del class="d">乙</del></td>' in out
    # 整张表新增：每格都标成新增
    added = whole(new, "added")
    assert "<table" in added and added.count("dc-add") == 6 and "<ins class=\"d\"><div" not in added


@pytest.fixture
def demo(demo_cfg, tmp_path):
    from test_ui_plugins import serve

    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()))
    yield demo_cfg, url
    server.should_exit = True
    thread.join(timeout=10)


def test_table_diff_view(demo, browser):
    cfg, url = demo
    tex = cfg.papers[0].manuscript / "zh" / "sections" / "intro.tex"
    text = tex.read_text(encoding="utf-8")
    assert OLD_ROWS in text
    tex.write_text(text.replace(OLD_ROWS, NEW_ROWS), encoding="utf-8")

    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + "?paper=demo", wait_until="networkidle")
    row = '#doc .row[data-pid="intro-03"]'
    page.wait_for_selector(row)
    page.hover(row + " .row-head")
    page.click(row + " .act-diff")
    diff = row + ' .cell[data-lang="zh"] .diff'
    page.wait_for_selector(diff + " table.dtable")
    assert page.locator(diff + " table").count() == 1, "对比视图里仍是一张表"
    assert page.locator(diff + " .dcell").count() == 0, "不再拍平成竖线分隔的文字"
    assert page.locator(diff + " tr").count() == 3
    # 改了一格：只有这一格带差分，内容是删去 2、新增 3
    mod = page.locator(diff + " td.dc-mod")
    assert mod.count() == 1
    assert mod.locator("del.d").inner_text() == "2" and mod.locator("ins.d").inner_text() == "3"
    # 加了一行：整行新增，用新增的底色
    added = page.locator(diff + " tr.dr-add")
    assert added.count() == 1 and added.locator("td.dc-add").all_inner_texts() == ["5", "6"]
    bg = added.locator("td").first.evaluate("(el) => getComputedStyle(el).backgroundColor")
    ins_bg = page.locator(diff + " ins.d").first.evaluate("(el) => getComputedStyle(el).backgroundColor")
    assert bg == ins_bg, (bg, ins_bg)
    # 没改的格原样显示
    assert page.locator(diff + " tr").first.locator("td, th").all_inner_texts() == ["A", "B"]
    # 英文侧未改：没有对比内容里的表格差分标记
    assert page.locator(row + ' .cell[data-lang="en"] .diff .dc-mod, ' + row + ' .cell[data-lang="en"] .diff .dr-add').count() == 0
    assert not errors, errors
    ctx.close()
