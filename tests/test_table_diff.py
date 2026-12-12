"""表格的改动对比（渲染器）：按行对齐、格数变化与整行增删。浏览器端的表格对比见 test_ui_reading。"""

from __future__ import annotations

from marglot.ext.latex.diff import diff_html, tokens, whole
from marglot.ext.latex.render import Node

# demo 稿件表 intro-03 的改动（改一格、加一行），供 test_ui_reading 使用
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


def figure(image: Node, caption: str) -> list:
    return [Node("figure", {"class": "float figure"}, [Node("p", {}, [image]),
                                                       Node("div", {"class": "caption"}, [caption])])]


def test_figure_caption_only_change_keeps_image():
    """同一图文件的三种渲染（位图、PDF 占位、缺图占位）键相同：只改图注时图不显示为删去再新增。"""
    path = "figures/fig_a.pdf"
    old = tokens(figure(Node("span", {"class": "missing-fig no-assets", "data-img": path}), "时间相关集上的比值"), "zh")
    for image in (Node("span", {"class": "fig-img fig-pdf", "role": "img", "aria-label": path}),
                  Node("img", {"class": "fig-img", "alt": path})):
        out = diff_html(old, tokens(figure(image, "时间结构集上的比值"), "zh"), "zh")
        assert "<del class=\"d\"><span class=\"dimg\">" not in out and "<ins class=\"d\"><span class=\"dimg\">" not in out
        assert "<del class=\"d\">相关</del><ins class=\"d\">结构</ins>" in out
        # 图没改：对比里照常显示图本身，不是“[图] 文件名”占位
        assert "dimg" not in out and "fig-img" in out
