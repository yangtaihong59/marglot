"""按语言的标题序列（/document 的 toc_langs）：标题文字清理、两侧配对、结构差异与已删行的位置。"""

from __future__ import annotations

from marglot.ext.latex.texutil import toc_title_source
from marglot.model import Item
from marglot.outline import language_outlines


def heading(level: str, title: str, label: str | None = None, pid: str | None = None, number: str = "") -> Item:
    return Item(type="heading", id=pid, file="x.tex", line=1, level=level, label=label, text=title, title=title,
                number=number)


def block(pid: str) -> Item:
    return Item(type="block", id=pid, file="x.tex", line=1)


def keys_of(items: list[Item]) -> list[str]:
    from marglot.document import item_keys
    return item_keys(items)


def outlines(zh: list[Item], en: list[Item], ghosts=()) -> dict:
    return language_outlines({"zh": zh, "en": en}, {"zh": keys_of(zh), "en": keys_of(en)}, list(ghosts))


# ---------------------------------------------------------------------------
# 标题文字


def test_toc_title_texorpdfstring_and_revision_macros():
    src = r"\texorpdfstring{\revdel{示例旧标题}\revadd{示例方法的新标题}}{示例方法的新标题}"
    assert toc_title_source(src) == "示例方法的新标题"
    assert toc_title_source(r"消融：以\revdel{旧量}\revadd{新量}代替原指标") == "消融：以新量代替原指标"
    assert toc_title_source(r"Stage One (\texorpdfstring{$G_0$}{G0})") == "Stage One (G0)"
    assert toc_title_source(r"\protect\label{sec:x} Ranking of $\xbar$") == r"Ranking of $\xbar$"
    assert toc_title_source(r"Method \revdelblk{old}") == "Method"
    assert toc_title_source(r"Broken \texorpdfstring{A") == r"Broken \texorpdfstring{A"  # 不平衡：原样返回


def test_document_titles_use_cleaned_source(built):
    """真实稿件：带修订宏与 \\texorpdfstring 的标题在目录里只显示新文；正文标题的 HTML 不受影响。"""
    for _, _, result in built.values():
        doc = result.doc
        keys = {r["key"] for r in doc["rows"]}
        for lang in ("zh", "en"):
            for entry in doc["toc_langs"][lang]["entries"]:
                assert entry["key"] in keys
                assert "revdel" not in entry["title"] and "texorpdfstring" not in entry["title"]
                assert 0 <= entry["start"] < entry["end"] <= len(doc["toc_langs"][lang]["order"])


# ---------------------------------------------------------------------------
# 配对


def test_pair_by_label_then_pid_never_forced():
    zh = [heading("section", "引言", "sec:intro"), block("i1"),
          heading("section", "相关工作", "sec:related"), block("r6"),       # 段落编号不同，靠标签配对
          heading("subsection", "小节甲", None), block("s1"),                # 无标签，靠段落编号配对
          heading("subsection", "只有中文"), block("zh-only"),
          heading("section", "方法", "sec:m"), block("m1")]
    en = [heading("section", "Introduction", "sec:intro"), block("i1"),
          heading("section", "Related Work", "sec:related"), block("r1"),
          heading("subsection", "Part A", None), block("s1"),
          heading("subsubsection", "Deeper", "sec:m"), block("m9"),       # 标签相同但层级不同：不配
          heading("section", "Method"), block("m2")]                       # 两样都对不上：不配
    out = outlines(zh, en)
    z, e = out["zh"]["entries"], out["en"]["entries"]
    assert [(x["title"], x["pair"], x["pair_by"]) for x in z] == [
        ("引言", 0, "label"), ("相关工作", 1, "label"), ("小节甲", 2, "pid"), ("只有中文", None, None), ("方法", None, None)]
    assert e[3]["pair"] is None and e[4]["pair"] is None


def test_duplicate_keys_do_not_pair():
    """同层级里重复的标签或编号不唯一，宁可不配。"""
    zh = [heading("section", "甲", "dup"), block("a"), heading("section", "乙", "dup"), block("b")]
    en = [heading("section", "A", "dup"), block("x"), heading("section", "B"), block("y")]
    out = outlines(zh, en)
    assert all(x["pair"] is None for x in out["zh"]["entries"])


def test_section_then_subsection_share_pid_but_pair_by_level():
    zh = [heading("section", "节"), heading("subsection", "小节"), block("p1")]
    en = [heading("section", "Sec"), heading("subsection", "Sub"), block("p1")]
    out = outlines(zh, en)
    assert [x["pair"] for x in out["zh"]["entries"]] == [0, 1]


# ---------------------------------------------------------------------------
# 结构差异


def test_structure_diff_marks_only_top_level_sections():
    zh = [heading("section", "一", "s1"), block("a"), heading("subsection", "一甲", "s1a"), block("b"),
          heading("subsection", "一乙（只有中文）"), block("c"),
          heading("section", "二", "s2"), block("d"), heading("subsection", "二甲", "s2a"), block("e"),
          heading("section", "三（只有中文）"), block("f")]
    en = [heading("section", "One", "s1"), block("a"), heading("subsection", "One A", "s1a"), block("b"),
          heading("section", "Two", "s2"), block("d"), heading("subsection", "Two A", "s2a"), block("e"),
          heading("subsection", "Two B (English only)"), block("g")]
    out = outlines(zh, en)
    z = {x["title"]: x for x in out["zh"]["entries"]}
    assert z["一"]["struct"] == {"unpaired": False, "extra": ["一乙（只有中文）"], "missing": []}
    assert z["二"]["struct"] == {"unpaired": False, "extra": [], "missing": ["Two B (English only)"]}
    assert z["三（只有中文）"]["struct"]["unpaired"] is True
    assert "struct" not in z["一甲"] and "struct" not in z["二甲"]
    e = {x["title"]: x for x in out["en"]["entries"]}
    assert e["Two"]["struct"]["extra"] == ["Two B (English only)"] and e["One"]["struct"]["missing"] == ["一乙（只有中文）"]


def test_subsection_moved_to_another_section_is_a_difference():
    zh = [heading("section", "设置", "set"), block("a"), heading("subsection", "对照", "base"), block("b"),
          heading("section", "方法", "m"), block("c")]
    en = [heading("section", "Setup", "set"), block("a"),
          heading("section", "Method", "m"), block("c"), heading("subsection", "Baselines", "base"), block("b")]
    z = {x["title"]: x for x in outlines(zh, en)["zh"]["entries"]}
    assert z["对照"]["pair"] is not None
    assert z["设置"]["struct"]["extra"] == ["对照"] and z["方法"]["struct"]["missing"] == ["Baselines"]


def test_no_struct_for_monolingual():
    out = outlines([heading("section", "一"), block("a")], [])
    assert "struct" not in out["zh"]["entries"][0] and out["en"]["entries"] == []


# ---------------------------------------------------------------------------
# 覆盖范围与已删行


def test_scope_in_language_order_and_ghost_rows():
    zh = [block("front"), heading("section", "一", "s1"), block("a"), heading("subsection", "一甲"), block("b"),
          heading("section", "二", "s2"), block("c")]
    en = [block("front"), heading("section", "One", "s1"), block("a"), heading("section", "Two", "s2"), block("c"),
          block("b")]  # 英文稿里 b 挪到了第二节
    out = outlines(zh, en, ghosts=[("b:gone", {"zh": "b:b", "en": "b:b"})])
    zo, eo = out["zh"], out["en"]

    def span(data: dict, title: str) -> list[str]:
        entry = next(x for x in data["entries"] if x["title"] == title)
        return data["order"][entry["start"]:entry["end"]]

    assert span(zo, "一") == ["h:section:a", "b:a", "h:subsection:b", "b:b", "b:gone"]
    assert span(zo, "二") == ["h:section:c", "b:c"]
    assert span(eo, "One") == ["h:section:a", "b:a"]
    assert span(eo, "Two") == ["h:section:c", "b:c", "b:b", "b:gone"]
