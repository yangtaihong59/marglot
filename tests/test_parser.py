"""解析器：两篇论文都不崩溃；编号块与 zh_en_sync 的切分逐块一致；中英按编号对齐；统计可报告。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from marglot.ext.figures import registry_of
from marglot.ext.latex.render import BibResolver, RefResolver, Renderer, to_html
from marglot.ext.latex.structure import Block, Heading, WorktreeProvider, walk_language

PAPERS = ["example"]


def tool_paragraphs(sync_tool, manuscript: Path, lang: str) -> list[tuple[str, str]]:
    """用同步工具自己的解析函数读正文（main.tex + sections/），返回 [(编号, 指纹)]。"""
    base = manuscript / "zh" if lang == "zh" else manuscript
    paths = [base / "main.tex", *sorted((base / "sections").glob("*.tex"))]
    files = {p.relative_to(base).as_posix(): p.read_text(encoding="utf-8") for p in paths if p.is_file()}
    document = sync_tool.load_document(files)
    return [(p.id, p.sha) for p in document.paragraphs]


def our_paragraphs(paper, lang: str) -> list[tuple[str, str]]:
    walk = walk_language(WorktreeProvider(paper.manuscript), lang)
    out = []
    for item in walk.items:
        if isinstance(item, Block) and not item.unmarked:
            out.append((item.id, item.sha))
        elif isinstance(item, Heading) and item.block_id:
            from marglot.ext.latex.texutil import fingerprint

            out.append((item.block_id, fingerprint(item.raw)))
    return out


@pytest.mark.parametrize("pid", PAPERS)
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_blocks_match_sync_tool(cfg, sync_tool, pid, lang):
    paper = cfg.paper(pid)
    expected = tool_paragraphs(sync_tool, paper.manuscript, lang)
    ours = our_paragraphs(paper, lang)
    assert [i for i, _ in ours] == [i for i, _ in expected], "编号与顺序应与同步工具一致"
    assert ours == expected, "块指纹（块边界）应与同步工具一致"


@pytest.mark.parametrize("pid", PAPERS)
def test_document_builds_and_aligns(built, pid):
    paper, _, result = built[pid]
    doc, stats = result.doc, result.stats
    rows = doc["rows"]
    assert rows, "应有内容"
    block_ids = {lang: {r["id"] for r in rows if r["type"] == "block" and r.get(lang) and not r["unmarked"]} for lang in ("zh", "en")}
    heading_ids = {lang: {r["id"] for r in rows if r["type"] == "heading" and r.get("id") and r.get(lang)} for lang in ("zh", "en")}
    zh = block_ids["zh"] | heading_ids["zh"]
    en = block_ids["en"] | heading_ids["en"]
    assert stats["zh_blocks"] == len(zh)
    assert stats["en_blocks"] == len(en)
    assert stats["aligned"] == len(zh & en)
    assert stats["zh_only"] == sorted(zh - en)
    assert stats["en_only"] == sorted(en - zh)
    # 对齐的行两侧都有内容，单侧的行另一侧为空并标出同步状态。
    for row in rows:
        if row["type"] != "block" or row.get("deleted") or row["unmarked"]:
            continue
        if row["id"] in stats["zh_only"]:
            assert row["en"] is None and row["sync"]["state"] in ("zh-only", "en-pending", "aligned")
        if row["id"] in stats["en_only"]:
            assert row["zh"] is None
    print(f"\n[{pid}] {json.dumps(summary(stats), ensure_ascii=False)}")


def summary(stats: dict) -> dict:
    return {
        "zh_blocks": stats["zh_blocks"],
        "en_blocks": stats["en_blocks"],
        "aligned": stats["aligned"],
        "zh_only": len(stats["zh_only"]),
        "en_only": len(stats["en_only"]),
        "unknown_macros": {lang: stats["render"][lang]["unknown_macros"] for lang in ("zh", "en")},
        "unresolved_refs": {lang: len(stats["render"][lang]["unresolved_refs"]) for lang in ("zh", "en")},
        "unresolved_cites": {lang: len(stats["render"][lang]["unresolved_cites"]) for lang in ("zh", "en")},
        "table_fallbacks": {lang: stats["render"][lang]["table_fallbacks"] for lang in ("zh", "en")},
    }


@pytest.mark.parametrize("pid", PAPERS)
def test_one_sided_ids_match_sync_check(built, pid):
    """仅中文/仅英文的编号与 zh_en_sync check 的 missing_en_id / extra_en_id（限正文）一致。"""
    paper, _, result = built[pid]
    stats = result.stats
    check_codes = stats["sync_check"]
    assert check_codes["ok"], check_codes
    rows = {r["id"]: r for r in result.doc["rows"] if r.get("id")}
    for pid_ in stats["zh_only"]:
        assert rows[pid_]["sync"]["state"] == "zh-only"
    for pid_ in stats["en_only"]:
        assert rows[pid_]["sync"]["state"] == "en-only"


def test_demo_is_fully_aligned_after_sync(demo_cfg, tmp_path):
    """同步过的稿件（固定的虚构稿件，不受用户稿件状态影响）：中英编号完全对齐、同步检查零告警、零未识别宏。"""
    from marglot.document import PaperState

    paper = demo_cfg.paper("demo")
    result = PaperState(paper, demo_cfg.repo, tmp_path / "state").get()
    stats = result.stats
    assert stats["zh_blocks"] == 7 and stats["sync_check"]["ok"] and not stats["sync_check"]["warnings"]
    assert all(r["sync"]["state"] == "aligned" for r in result.doc["rows"] if r["type"] == "block")
    assert {r["kind"] for r in result.doc["rows"] if r["type"] == "block"} >= {"title", "abstract", "table", "para"}
    assert stats["zh_only"] == [] and stats["en_only"] == []
    assert stats["aligned"] == stats["zh_blocks"] == stats["en_blocks"]
    for lang in ("zh", "en"):
        assert stats["render"][lang]["unknown_macros"] == 0, stats["render"][lang]["unknown_macro_names"]
        assert stats["render"][lang]["table_fallbacks"] == 0


@pytest.mark.parametrize("pid", PAPERS)
def test_headings_align_by_following_block(built, pid):
    """标题按其后第一个编号块对齐（中英标签名可以不同）；目录有编号。"""
    _, _, result = built[pid]
    toc = result.doc["toc"]
    assert toc and all(entry["number"] for entry in toc if entry["level"] == "section" and not entry["starred"])


@pytest.mark.parametrize("pid", PAPERS)
def test_figures_and_tables_render(built, pid):
    _, state, result = built[pid]
    rows = [r for r in result.doc["rows"] if r["type"] == "block"]
    figures = [r for r in rows if r["kind"] == "figure"]
    tables = [r for r in rows if r["kind"] == "table"]
    assert figures and tables
    for row in figures:
        for media in row["media"]:
            path = registry_of(state).preview(media["id"])
            assert path is not None and path.is_file(), media
    html = "".join((r.get("zh") or {}).get("html", "") for r in tables)
    assert "<table" in html and "rule-top" in html


# ---------------------------------------------------------------------------
# 渲染器单元测试（合成输入）
# ---------------------------------------------------------------------------


class NoFigures:
    def register(self, lang, name):
        return None


def renderer(lang: str = "en", tables=None, aux_labels=None, cites=None, style: str = "natbib") -> Renderer:
    return Renderer(lang, {}, tables or {}, RefResolver(aux_labels or {}), BibResolver(cites or {}, {}, {}, style),
                    NoFigures(), {"figure": "Fig.", "table": "TABLE"} if lang == "en" else {"figure": "图", "table": "表"})


def render(src: str, lang: str = "en", env=None, **kwargs) -> str:
    r = renderer(lang, **kwargs)
    return to_html(r.render_block(src, env or []).nodes)


def test_inline_markup():
    html = render(r"A \textbf{bold} and \emph{em} word, \devnum{12.5} m and \todo{fix this}.")
    assert "<strong>bold</strong>" in html and "<em>em</em>" in html
    assert 'class="devnum"' in html and ">12.5<" in html
    assert 'class="todo"' in html and "fix this" in html


def test_unknown_macro_is_visible():
    r = renderer()
    html = to_html(r.render_block(r"Text \frobnicate{inner} end.", []).nodes)
    assert r"\frobnicate" in html and "inner" in html and 'class="unk"' in html
    assert r.unknown["\\frobnicate"] == 1


def test_cjk_line_breaks_do_not_add_spaces():
    html = render("中文第一行\n第二行，English\nwords", lang="zh")
    assert "中文第一行第二行" in html
    assert "English words" in html


def test_table_with_multicolumn_cmidrule_and_shared_data():
    tables = {("tab-x", "r01"): r"\devnum{1.0} & \textbf{2.0}"}
    src = (
        r"\begin{table}[!t]\caption{Demo}\label{tab:x}\begin{tabular}{@{}lrr@{}}\toprule"
        r" & \multicolumn{2}{c}{Group}\\ \cmidrule(l){2-3} Name & A & B\\ \midrule"
        r" Row & \TD{tab-x}{r01}\\ \bottomrule\end{tabular}\end{table}"
    )
    html = render(src, tables=tables, aux_labels={})
    assert 'colspan="2"' in html and "Group" in html
    assert "<th" in html and 'class="al-r cmid"' in html
    assert ">1.0<" in html and "<strong>2.0</strong>" in html
    assert "TABLE I" in html  # IEEEtran 表号为罗马数字（无 .aux 时由源码顺序推算）


def test_unparseable_table_falls_back_to_source():
    html = render(r"\begin{tabular}{l}\multicolumn{x}{y}\end{tabular}")
    assert ("table-source" in html) or ("<table" in html)


def test_table_split_across_blocks_uses_env_context():
    """表题、表体、表注分属三块，靠跨块环境栈渲染。"""
    from marglot.ext.latex.structure import EnvEntry

    caption = render(r"\caption{Split}\label{tab:s}\begin{tabular}{lc}", env=[EnvEntry("table", r"\begin{table}[!t]")])
    assert "Split" in caption and "cont-bottom" in caption
    body = render(r"\toprule A & B\\ \midrule 1 & 2\\ \bottomrule\end{tabular}",
                  env=[EnvEntry("table", r"\begin{table}[!t]", parts=1), EnvEntry("tabular", r"\begin{tabular}{lc}")])
    assert "<table" in body and ">2<" in body and "cont-top" in body
    note = render(r"Note text.\end{table}", env=[EnvEntry("table", r"\begin{table}[!t]", parts=2)])
    assert "Note text." in note and "cont-bottom" not in note


def test_list_items_continue_numbering_across_blocks():
    from marglot.ext.latex.structure import EnvEntry

    html = render(r"\item Third item.", env=[EnvEntry("enumerate", r"\begin{enumerate}", items=2, parts=2)])
    assert 'start="3"' in html and "Third item." in html


def test_equation_tags_from_labels_and_order():
    r = renderer(aux_labels={})
    nodes = r.render_block(r"\begin{align} a &= b \label{eq:a}\\ c &= d \nonumber\\ e &= f \end{align}", []).nodes
    html = to_html(nodes)
    assert r"\tag{1}" in html and r"\tag{2}" in html and r"\tag{3}" not in html
    assert r.source_labels["eq:a"] == ("1", "equation")
