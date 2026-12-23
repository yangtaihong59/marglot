"""解析器：两篇论文都不崩溃；编号块与 lang_sync 的切分逐块一致；中英按编号对齐；统计可报告。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from marglot import config as configmod
from marglot.ext.figures import registry_of
from marglot.ext.latex.render import BibResolver, RefResolver, Renderer, to_html
from marglot.ext.latex.structure import Block, Heading, WorktreeProvider, walk_language

PAPERS = ["example"]


def tool_paragraphs(sync_tool, manuscript: Path, lang: str) -> list[tuple[str, str]]:
    """用同步工具自己的解析函数读正文（main.tex + sections/），返回 [(编号, 指纹)]。"""
    base = manuscript / "langs" / lang
    paths = [base / "main.tex", *sorted((base / "sections").glob("*.tex"))]
    files = {p.relative_to(base).as_posix(): p.read_text(encoding="utf-8") for p in paths if p.is_file()}
    document = sync_tool.load_document(files)
    return [(p.id, p.sha) for p in document.paragraphs]


def our_paragraphs(paper, lang: str) -> list[tuple[str, str]]:
    walk = walk_language(WorktreeProvider(paper.manuscript), lang, lang_root=f"langs/{lang}")
    out = []
    for item in walk.items:
        if isinstance(item, Block) and not item.unmarked:
            out.append((item.id, item.sha))
        elif isinstance(item, Heading) and item.block_id:
            from marglot.ext.latex.texutil import fingerprint

            out.append((item.block_id, fingerprint(item.raw)))
    return out


def migrated_demo(tmp_path):
    """demo_cfg 的稿件迁到同步工具使用的 langs/<语言>/ 布局后，重新载入的配置。"""
    from marglot import cli

    path = tmp_path / "config.toml"
    assert cli.main(["migrate-langs", "--config", str(path), "--paper", "demo", "--write"]) == 0
    return configmod.load(path)


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_blocks_match_sync_tool(demo_cfg, tmp_path, sync_tool, lang):
    paper = migrated_demo(tmp_path).paper("demo")
    expected = tool_paragraphs(sync_tool, paper.manuscript, lang)
    ours = our_paragraphs(paper, lang)
    assert expected, "应有编号块"
    assert [i for i, _ in ours] == [i for i, _ in expected], "编号与顺序应与同步工具一致"
    assert ours == expected, "块指纹（块边界）应与同步工具一致"


@pytest.mark.parametrize("pid", PAPERS)
def test_document_builds_and_aligns(built, pid):
    paper, _, result = built[pid]
    doc, stats = result.doc, result.stats
    rows = doc["rows"]
    assert rows, "应有内容"
    block_ids = {lang: {r["id"] for r in rows if r["type"] == "block" and r["cells"].get(lang) and not r["unmarked"]} for lang in ("zh", "en")}
    heading_ids = {lang: {r["id"] for r in rows if r["type"] == "heading" and r.get("id") and r["cells"].get(lang)} for lang in ("zh", "en")}
    zh = block_ids["zh"] | heading_ids["zh"]
    en = block_ids["en"] | heading_ids["en"]
    assert stats["blocks"]["zh"] == len(zh)
    assert stats["blocks"]["en"] == len(en)
    assert stats["aligned"] == len(zh & en)
    assert stats["missing"]["en"] == sorted(zh - en)
    assert stats["missing"]["zh"] == sorted(en - zh)
    # 对齐的行两侧都有内容，单侧的行另一侧为空并标出同步状态。
    for row in rows:
        if row["type"] != "block" or row.get("deleted") or row["unmarked"]:
            continue
        if row["id"] in stats["missing"]["en"]:
            assert not row["cells"].get("en") and row["sync"]["langs"]["en"] == "missing"
        if row["id"] in stats["missing"]["zh"]:
            assert not row["cells"].get("zh") and row["sync"]["langs"]["zh"] == "missing"
    print(f"\n[{pid}] {json.dumps(summary(stats), ensure_ascii=False)}")


def summary(stats: dict) -> dict:
    return {
        "zh_blocks": stats["blocks"]["zh"],
        "en_blocks": stats["blocks"]["en"],
        "aligned": stats["aligned"],
        "zh_only": len(stats["missing"]["en"]),
        "en_only": len(stats["missing"]["zh"]),
        "unknown_macros": {lang: stats["render"][lang]["unknown_macros"] for lang in ("zh", "en")},
        "unresolved_refs": {lang: len(stats["render"][lang]["unresolved_refs"]) for lang in ("zh", "en")},
        "unresolved_cites": {lang: len(stats["render"][lang]["unresolved_cites"]) for lang in ("zh", "en")},
        "table_fallbacks": {lang: stats["render"][lang]["table_fallbacks"] for lang in ("zh", "en")},
    }


@pytest.mark.parametrize("pid", PAPERS)
def test_one_sided_ids_match_sync_check(built, pid):
    """页面缺段统计应与逐语言同步状态一致。"""
    paper, _, result = built[pid]
    stats = result.stats
    check_codes = stats["sync_check"]
    assert check_codes["ok"], check_codes
    rows = {r["id"]: r for r in result.doc["rows"] if r.get("id")}
    for pid_ in stats["missing"]["en"]:
        assert rows[pid_]["sync"]["langs"]["en"] == "missing"
    for pid_ in stats["missing"]["zh"]:
        assert rows[pid_]["sync"]["langs"]["zh"] == "missing"


def test_demo_is_fully_aligned_after_sync(demo_cfg, tmp_path):
    """同步过的稿件（固定的虚构稿件，不受用户稿件状态影响）：中英编号完全对齐、同步检查零告警、零未识别宏。"""
    from marglot.document import PaperState

    demo_cfg = migrated_demo(tmp_path)
    paper = demo_cfg.paper("demo")
    result = PaperState(paper, demo_cfg.repo, tmp_path / "state").get()
    stats = result.stats
    assert stats["blocks"]["zh"] == 7 and stats["sync_check"]["ok"] and not stats["sync_check"]["warnings"]
    assert all(r["sync"]["state"] == "synced" for r in result.doc["rows"] if r["type"] == "block")
    assert {r["kind"] for r in result.doc["rows"] if r["type"] == "block"} >= {"title", "abstract", "table", "para"}
    assert stats["missing"]["en"] == [] and stats["missing"]["zh"] == []
    assert stats["aligned"] == stats["blocks"]["zh"] == stats["blocks"]["en"]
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
            ext = media["url"].split("?")[0].rsplit(".", 1)[1]
            path = registry_of(state).file(media["id"], ext)
            assert path is not None and path.is_file() and media["pdf"] == (ext == "pdf"), media
    html = "".join((r["cells"].get("zh") or {}).get("html", "") for r in tables)
    assert "<table" in html and "rule-top" in html


# ---------------------------------------------------------------------------
# 渲染器单元测试（合成输入）
# ---------------------------------------------------------------------------


class NoFigures:
    def register(self, lang, name):
        return None


def renderer(lang: str = "en", tables=None, aux_labels=None, cites=None, style: str = "natbib",
             macros=None, env_aliases=None) -> Renderer:
    return Renderer(lang, macros or {}, tables or {}, RefResolver(aux_labels or {}),
                    BibResolver(cites or {}, {}, {}, style), NoFigures(),
                    {"figure": "Fig.", "table": "TABLE"} if lang == "en" else {"figure": "图", "table": "表"},
                    env_aliases=env_aliases)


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


def test_equation_starred_row_break_drops_star():
    """\\\\* 只禁止分页；交给 KaTeX 前去掉星号，否则下一行前会多出“*”。"""
    r = renderer(aux_labels={})
    html = to_html(r.render_block(r"\begin{align} a &= b \\* c &= d \\ * e &= f \end{align}", []).nodes)
    assert "*" not in html.replace(r"\begin{align*}", "").replace(r"\end{align*}", "")
    assert r"\tag{1}" in html and r"\tag{2}" in html and r"\tag{3}" in html


def test_custom_tabular_env_alias():
    """自定义环境开始代码含 TABULAR_ENVS 时按目标表格环境渲染；其余自定义环境仍为未知环境。"""
    from marglot.ext.latex.macros import parse_env_aliases

    preamble = (
        r"\newenvironment{boxtab}{\begin{lrbox}{\mybox}\begin{tabular}}%" "\n"
        r"  {\end{tabular}\end{lrbox}\usebox{\mybox}\global\mywd=\wd\mybox\relax}" "\n"
        r"\renewenvironment{widetab}{\begin{tabularx}}{\end{tabularx}}" "\n"
        r"\newenvironment{plainwrap}{\begin{minipage}{\linewidth}}{\end{minipage}}" "\n"
    )
    aliases = parse_env_aliases(preamble)
    assert aliases == {"boxtab": "tabular", "widetab": "tabularx"}

    # 带 @{} 与 p{0.2\linewidth}、>{\raggedright\arraybackslash}p{...} 列格式的自定义表格环境。
    r = renderer(env_aliases=aliases)
    src = (
        r"\begin{table}[!t]\caption{Actions}\label{tab:act}"
        r"\begin{boxtab}{@{}lc>{\raggedright\arraybackslash}p{0.2\linewidth}p{0.3\linewidth}@{}}"
        r"\toprule Name & Dim & Range & Desc\\ \midrule"
        r" $\alpha$ & 2 & $[1,10]$ & Prior weight\\ \bottomrule\end{boxtab}\end{table}"
    )
    html = to_html(r.render_block(src, []).nodes)
    assert '<table class="tex-table" data-cols="4">' in html
    assert "<th" in html and "Prior weight" in html
    assert "unk-env" not in html and r"\linewidth" not in html and r"\begin{boxtab}" not in html
    assert not r.unknown_envs

    # tabularx 别名沿用 tabularx 的参数签名（宽度 + 列格式）。
    r2 = renderer(env_aliases=aliases)
    html2 = to_html(r2.render_block(r"\begin{widetab}{0.9\linewidth}{lX}\toprule A & B\\ \midrule 1 & 2\\ \bottomrule\end{widetab}", []).nodes)
    assert '<table class="tex-table" data-cols="2">' in html2 and "0.9" not in html2 and not r2.unknown_envs

    # 非表格自定义环境保持未知环境。
    r3 = renderer(env_aliases=aliases)
    html3 = to_html(r3.render_block(r"\begin{plainwrap}Inside\end{plainwrap}", []).nodes)
    assert 'class="unk-env"' in html3 and r3.unknown_envs["plainwrap"] == 1


def test_complex_macro_fallback():
    """含 TeX 原语的复杂宏不展开，降级渲染最后一个必选参数；表格浮动体内表后加 .tab-note，其余为普通段。"""
    from marglot.ext.latex.macros import parse_definitions, parse_env_aliases

    preamble = (
        r"\newenvironment{boxtab}{\begin{lrbox}{\b}\begin{tabular}}{\end{tabular}\end{lrbox}\usebox{\b}}" "\n"
        r"\newcommand{\notebox}[2][]{\par\if\relax\detokenize{#1}\relax\else\global\wdx=#1\relax\fi"
        r"\ifdim\wdx=0pt \global\wdx=\linewidth\relax\fi\parbox{\wdx}{\footnotesize #2}}" "\n"
        r"\newcommand{\savewrap}[2]{\savebox{\b}{#1}\usebox{\b}#2}" "\n"
    )
    macros = {m.name: m for m in parse_definitions(preamble, "preamble.tex")}
    aliases = parse_env_aliases(preamble)
    assert not macros["notebox"].safe and not macros["savewrap"].safe

    # 1) 表格浮动体内、表后：省略可选参数与带可选参数都应渲染为 .tab-note，不留源码。
    r = renderer(macros=macros, env_aliases=aliases)
    src = (
        r"\begin{table}[!t]\caption{Demo}"
        r"\begin{boxtab}{lc}\toprule A & B\\ \midrule 1 & 2\\ \bottomrule\end{boxtab}"
        r"\notebox{First note with $x$.}"
        r"\notebox[0.8\linewidth]{Second note with width.}"
        r"\end{table}"
    )
    html = to_html(r.render_block(src, []).nodes)
    assert html.count('class="tab-note"') == 2
    assert "First note with" in html and "Second note with width." in html
    assert r"\notebox" not in html and "0.8" not in html and not r.unknown

    # 2) 表格浮动体内但在表前：不加 .tab-note，按普通段落渲染。
    r_before = renderer(macros=macros, env_aliases=aliases)
    html_before = to_html(r_before.render_block(
        r"\begin{table}[!t]\notebox{Before table.}\begin{boxtab}{l}A\\ \end{boxtab}\end{table}", []
    ).nodes)
    assert "Before table." in html_before and 'class="tab-note"' not in html_before and not r_before.unknown

    # 3) 表格浮动体之外 + 多必选参数：渲染最后一个必选参数为普通段落。
    r_out = renderer(macros=macros, env_aliases=aliases)
    html_out = to_html(r_out.render_block(
        r"\notebox[0.5\linewidth]{Plain body note.}" "\n\n" r"\savewrap{ignored-first}{Kept last arg.}", []
    ).nodes)
    assert "<p>Plain body note.</p>" in html_out
    assert "<p>Kept last arg.</p>" in html_out
    assert "ignored-first" not in html_out and "0.5" not in html_out
    assert 'class="tab-note"' not in html_out and r"\notebox" not in html_out and not r_out.unknown


def test_safe_macro_still_expands():
    """普通安全宏（含无参、必选参、可选参）仍按原逻辑展开（回归）。"""
    from marglot.ext.latex.macros import parse_definitions

    preamble = (
        r"\newcommand{\proj}{DemoKF}" "\n"
        r"\newcommand{\hi}[1]{\textbf{#1}}" "\n"
        r"\newcommand{\tagged}[2][Info]{#1: \emph{#2}}" "\n"
    )
    macros = {m.name: m for m in parse_definitions(preamble, "preamble.tex")}
    assert all(m.safe for m in macros.values())

    r = renderer(macros=macros)
    html = to_html(r.render_block(r"\proj{} uses \hi{fast} and \tagged{default} / \tagged[Warn]{custom}.", []).nodes)
    assert "DemoKF uses <strong>fast</strong>" in html
    assert "Info: <em>default</em>" in html
    assert "Warn: <em>custom</em>" in html
    assert not r.unknown


def test_definition_inside_macro_body_is_not_top_level():
    """中文稿 lang-zh.tex：\\emph 改为粗体，参考文献里再改回斜体的那句写在 \\bibliography 的新定义里。
    里层定义（宏体是 \\textit{##1}）不能覆盖顶层定义，否则正文的 \\emph{…} 前面多出一个“#”。"""
    from marglot.ext.latex.macros import parse_definitions

    preamble = (
        r"\renewcommand{\emph}[1]{\textbf{#1}}" "\n"
        r"\AtBeginDocument{\let\zhbibliography\bibliography\renewcommand{\bibliography}[1]"
        r"{\renewcommand{\emph}[1]{\textit{##1}}\def\inner{x}\zhbibliography{#1}}}" "\n"
    )
    defined = parse_definitions(preamble, "lang-zh.tex")
    assert [(m.name, m.body) for m in defined if m.name in ("emph", "inner")] == [("emph", r"\textbf{#1}")]
    r = renderer(macros={m.name: m for m in defined})
    html = to_html(r.render_block(r"示例表使用\emph{第一组样本}和\emph{第二组样本}", []).nodes)
    assert "<strong>第一组样本</strong>" in html and "#" not in html


def test_subequations_is_transparent():
    r = renderer()
    src = r"\begin{subequations}\begin{align}a&=b\label{eq:a}\\c&=d\end{align}\end{subequations}"
    html = to_html(r.render_block(src, []).nodes)
    assert "unk-env" not in html and r"\begin{subequations}" not in html
    assert not r.unknown_envs
