"""未识别宏与环境的四层处理：书籍类结构内置、类文件自动归类、兜底只显示文字、论文 [render] 用户指定（含写入接口）。
只用临时目录里的虚构最小稿件。"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marglot import config as configmod
from marglot.ext.latex.auxdata import AuxData
from marglot.ext.latex.pipeline import lang_env, render_language
from marglot.ext.latex.render import to_html
from marglot.ext.latex.rules import user_rules
from marglot.providers import WorktreeProvider
from marglot.server import create_app
from test_parser import NoFigures, renderer

H = {"X-Paper-Review": "1"}


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


def build(root: Path, render: dict | None = None):
    env = lang_env(WorktreeProvider(root), "en", False, rules=user_rules(render or {}))
    rendered = render_language(env, AuxData(), {}, {}, NoFigures())
    return env, rendered


def headings(rendered) -> list[tuple[str, str, str]]:
    return [(i.level, i.number, i.text) for i in rendered.items if i.type == "heading"]


def html_of(rendered) -> str:
    return "\n".join(i.html for i in rendered.items)


@pytest.mark.parametrize(("source", "expected"), [
    (r"\hl{new \emph{words}}", '<mark class="hl">new <em>words</em></mark>'),
    (r"\sout{old}", "<s>old</s>"),
    (r"\st{old}", "<s>old</s>"),
    (r"\ul{line}", "<u>line</u>"),
    (r"\uline{line}", "<u>line</u>"),
    (r"\textcolor{red}{text}", '<span style="color:#c0392b">text</span>'),
    (r"\colorbox{yellow}{text}", '<span class="colorbox">text</span>'),
    (r"\MakeLowercase{AbC}", '<span class="lower">AbC</span>'),
    (r"\MakeUppercase{AbC}", '<span class="upper">AbC</span>'),
    (r"\romannumeral 14, \romannumeral{9}", "xiv, ix"),
    (r"A\hrulefill{}B", "AB"),
    (r"\expandafter\textbf{kept}", "<strong>kept</strong>"),
])
def test_builtin_revision_commands(source, expected):
    r = renderer()
    assert to_html(r.render_block(source, []).nodes) == f"<p>{expected}</p>"
    assert not r.unknown and not r.unknown_envs


def test_algorithm_floats_and_render_overrides(tmp_path):
    write(tmp_path / "main.tex", r"""
        \documentclass{article}
        \begin{document}
        %%¶ a
        \begin{algorithm}[H]\caption{First}\label{alg:a}\hl{Step one}\end{algorithm}
        %%¶ b
        \begin{algorithm*}[t]\caption{Next}\label{alg:b}Step two\end{algorithm*}
        %%¶ c
        \begin{figure}\caption{Result}\end{figure}
        \end{document}
        """)
    _, rendered = build(tmp_path)
    html = html_of(rendered)
    assert '<figure class="float algorithm">' in html and '<figure class="float algorithm wide">' in html
    assert "Algorithm 1</span> First" in html and "Algorithm 2</span> Next" in html
    assert "Figure 1</span> Result" in html and "[H]" not in html
    assert rendered.renderer.source_labels["alg:b"] == ("2", "algorithm")
    assert not rendered.renderer.unknown and not rendered.renderer.unknown_envs

    _, custom = build(tmp_path, {"wrap": ["hl"], "box": ["algorithm"], "drop": ["algorithm*"]})
    html = html_of(custom)
    assert 'class="r-box"' in html and "Step one" in html and "<mark" not in html and "Step two" not in html
    assert not custom.renderer.unknown and not custom.renderer.unknown_envs


# ---------------------------------------------------------------------------
# 第一层：书籍类结构
# ---------------------------------------------------------------------------


def test_book_structure_chapters_number_sections_and_generated_commands_vanish(tmp_path):
    write(tmp_path / "main.tex", r"""
        \documentclass{book}
        \begin{document}
        \frontmatter
        \tableofcontents
        \listoffigures
        \listoftables
        \chapter*{Preface}
        Opening words.
        \mainmatter
        \chapter{Intro}\label{chap:intro}
        \input{ch1}
        \chapter{Method}
        \section{Model}
        \begin{equation}x=1\label{eq:m}\end{equation}
        \backmatter
        \printindex
        \end{document}
        """)
    write(tmp_path / "ch1.tex", r"""
        \section{Background}
        First paragraph.
        \subsection{Detail}
        \begin{equation}a=b\end{equation}
        """)
    _, rendered = build(tmp_path)
    assert headings(rendered) == [
        ("chapter", "", "Preface"), ("chapter", "1", "Intro"), ("section", "1.1", "Background"),
        ("subsection", "1.1.1", "Detail"), ("chapter", "2", "Method"), ("section", "2.1", "Model")]
    html = html_of(rendered)
    assert r"\tag{1.1}" in html and r"\tag{2.1}" in html  # 公式按章编号，换章归零
    assert not rendered.renderer.unknown and not rendered.renderer.unknown_envs
    assert "tableofcontents" not in html and "printindex" not in html


def test_article_sections_keep_plain_numbers(tmp_path):
    write(tmp_path / "main.tex", r"""
        \documentclass{article}
        \begin{document}
        \section{A}
        \subsection{B}
        \begin{equation}x\end{equation}
        \end{document}
        """)
    _, rendered = build(tmp_path)
    assert headings(rendered) == [("section", "1", "A"), ("subsection", "1.1", "B")]
    assert r"\tag{1}" in html_of(rendered)


# ---------------------------------------------------------------------------
# 第二层：论文目录内类文件的自动归类
# ---------------------------------------------------------------------------

CLS = r"""
\LoadClass{book}
\InputIfFileExists{thesis.cfg}{}{}
\newcommand{\@advisor}{}
\newcommand{\advisor}[2]{\renewcommand{\@advisor}{#1}\renewcommand{\@advisortitle}{#2}}
\newcommand{\song}{\CJKfamily{zhsong}}
\newcommand{\school}{Southeast University}
\newcommand{\hang}[1]{\hangindent=2em #1}
\newenvironment{Main}{\pagestyle{main}\mainmatter\song}{\par\backmatter}
\newenvironment{Thanks}[1][\@thankstitle]{\cleardoublepage\chapter*{#1}\song}{\par}
\newenvironment{Glossary}{\ifdraft\chapter*{Draft}\else\chapter*{\@glossarytitle}\fi}{}
"""
CFG = r"""
\newcommand{\@thankstitle}{Thanks\quad all}
\newcommand{\@glossarytitle}{Glossary}
\newcommand{\advisorpre}{Advisor}
"""


def thesis(tmp_path: Path, body: str) -> Path:
    write(tmp_path / "thesis.cls", CLS)
    write(tmp_path / "thesis.cfg", CFG)
    write(tmp_path / "main.tex", r"""
        \documentclass{thesis}
        \begin{document}
        """ + textwrap.dedent(body) + "\n\\end{document}\n")
    return tmp_path


def test_class_definitions_are_classified_not_expanded(tmp_path):
    thesis(tmp_path, r"""
        \advisor{Zhang}{Prof.}

        \song At \school, \hang{hanging text}.

        \begin{Main}
        \chapter{One}
        Body of chapter one.

        Second paragraph.
        \end{Main}
        \begin{Thanks}
        Thank you.
        \end{Thanks}
        \begin{Glossary}
        Terms.
        \end{Glossary}
        """)
    env, rendered = build(tmp_path)
    assert env.walk.rules.envs["Main"].kind == "wrap"
    html = html_of(rendered)
    assert "Main" not in html  # 透明包装：各段不再带环境名
    assert '<span class="meta-k">Advisor</span> Zhang Prof.' in html  # 封面元数据：键名取 \advisorpre
    assert "At Southeast University, hanging text." in html  # 文字宏照常展开，版式命令丢掉，带版式的取文字参数
    assert headings(rendered) == [("chapter", "1", "One"), ("chapter", "", "Thanks all"),
                                  ("chapter", "", "Glossary")]
    assert not rendered.renderer.unknown and not rendered.renderer.unknown_envs


def test_class_files_outside_paper_are_not_read(tmp_path):
    write(tmp_path / "outside.cls", CLS)
    paper = tmp_path / "paper"
    write(paper / "main.tex", r"""
        \documentclass{../outside}
        \begin{document}
        \begin{Main}Text.\end{Main}
        \end{document}
        """)
    _, rendered = build(paper)
    assert rendered.renderer.unknown_envs == {"Main": 1}


# ---------------------------------------------------------------------------
# 第三层：兜底
# ---------------------------------------------------------------------------


def test_unknown_macro_shows_text_argument_and_faint_marker():
    r = renderer()
    html = to_html(r.render_block(r"See \frobnicate[opt]{key}{shown text} and \bare here.", []).nodes)
    assert "shown text" in html and "key" not in html and "opt" not in html and "\\frobnicate{" not in html
    assert 'data-unk="frobnicate"' in html and 'data-unk="bare"' in html and 'title="未识别的宏 \\bare' in html
    assert r.unknown == {"\\frobnicate": 1, "\\bare": 1}


def test_unknown_environment_is_transparent_and_labelled_once(tmp_path):
    write(tmp_path / "main.tex", r"""
        \documentclass{article}
        \begin{document}
        \begin{mystery}{Caption text}
        First paragraph.

        Second paragraph.
        \end{mystery}
        \end{document}
        """)
    _, rendered = build(tmp_path)
    blocks = [i.html for i in rendered.items if i.type == "block" and "paragraph" in i.html]
    assert len(blocks) == 1 and "Caption text" in blocks[0]  # 不在顶层空行处切开：同一块
    html = html_of(rendered)
    assert html.count('data-unk="mystery"') == 1 and "<code" not in html  # 不再显示环境源码
    assert rendered.renderer.unknown_envs == {"mystery": 1}


def test_unknown_environment_label_only_on_first_block(tmp_path):
    write(tmp_path / "main.tex", r"""
        \documentclass{article}
        \begin{document}
        %%¶ a-01
        \begin{mystery}
        First.
        %%¶ a-02
        Second.
        %%¶ a-03
        Third.
        \end{mystery}
        \end{document}
        """)
    _, rendered = build(tmp_path)
    marks = [i.id for i in rendered.items if 'data-unk="mystery"' in i.html]
    assert marks == ["a-01"] and rendered.renderer.unknown_envs == {"mystery": 1}


# ---------------------------------------------------------------------------
# 第四层：论文 [render]
# ---------------------------------------------------------------------------


def test_user_rules_override_class_and_builtin(tmp_path):
    thesis(tmp_path, r"""
        \begin{Main}
        Kept \sep{a}{b} \gone{x} \fancy{y} \emph{z} \tagged{v} \twice{q}.
        \end{Main}
        \begin{Thanks}
        Thank you.
        \end{Thanks}
        \begin{boxed}
        Boxed body.
        \end{boxed}
        \begin{Hidden}
        Secret.
        \end{Hidden}
        \mypart{Part title}
        """)
    render = {"box": ["Main", "boxed"], "drop": ["gone", "Hidden"], "text": ["sep", "emph"], "wrap": ["fancy"],
              "heading": {"Thanks": {"title": "Acknowledgements", "level": "section"}, "mypart": "Second part"},
              "expand": {"twice": "#1#1", "tagged": r"[\textbf{#1}]"}}
    _, rendered = build(tmp_path, render)
    html = html_of(rendered)
    assert "Kept b y z [<strong>v</strong>] qq." in html  # text：最后一个参数；drop；wrap；内建 \emph 也可覆盖
    assert '<div class="r-box"><div class="r-box-label">boxed</div><p>Boxed body.</p></div>' in html
    assert "Secret." not in html
    assert headings(rendered) == [("section", "", "Acknowledgements"), ("section", "", "Second part")]
    assert not rendered.renderer.unknown and not rendered.renderer.unknown_envs


def test_menu_heading_choice_keeps_class_title(tmp_path):
    thesis(tmp_path, r"""
        \begin{Thanks}[Merci]
        Thank you.
        \end{Thanks}
        """)
    _, rendered = build(tmp_path, {"heading": ["Thanks"]})
    assert headings(rendered) == [("chapter", "", "Merci")]


def test_set_render_rule_edits_minimally(tmp_path):
    path = write(tmp_path / "paper-review.toml", """
        # 文档清单
        [[docs]]
        id = "main"  # 正文
        zh = "main.tex"

        [render]  # 我的规则
        wrap = ["Main", "Other"]  # 保留注释
        drop = ["printindex"]

        [render.heading]
        Resume = "简历"
        """)
    paper = configmod.PaperConfig("t", tmp_path, tmp_path)
    configmod.set_render_rule(paper, "Main", "box")
    configmod.set_render_rule(paper, "Resume", "text")
    configmod.set_render_rule(paper, "Thanks", "heading")
    assert path.read_text(encoding="utf-8") == textwrap.dedent("""
        # 文档清单
        [[docs]]
        id = "main"  # 正文
        zh = "main.tex"

        [render]  # 我的规则
        wrap = ["Other"]  # 保留注释
        drop = ["printindex"]
        box = ["Main"]
        text = ["Resume"]

        [render.heading]
        Thanks = {}
        """).lstrip()
    assert paper.render_settings()["heading"] == {"Thanks": {}}
    fresh = configmod.PaperConfig("u", tmp_path / "new", tmp_path / "new")
    fresh.dir.mkdir()
    configmod.set_render_rule(fresh, "figure*", "wrap")
    assert fresh.render_settings() == {"wrap": ["figure*"]}


def test_render_rule_api_writes_declaration_and_rerenders(tmp_path):
    repo = tmp_path / "repo"
    paper = repo / "2030-thesis"
    thesis(paper, r"""
        \begin{mystery}
        Inside.
        \end{mystery}
        """)
    write(paper / "paper-review.toml", """
        # 声明
        [[docs]]
        id = "main"
        name = "论文"
        kind = "manuscript"
        root = "."
        en = "main.tex"
        build_dir = "."
        """)
    cfg = configmod.load(write(tmp_path / "config.toml", f'repo = "{repo}"\n'))
    client = TestClient(create_app(cfg, "2030-thesis", tmp_path / "state"), base_url="http://127.0.0.1")
    before = client.get("/api/papers/2030-thesis/document").json()
    assert before["stats"]["render"]["en"]["unknown_envs"] == {"mystery": 1}
    body = {"name": "mystery", "kind": "wrap"}
    assert client.post("/api/papers/2030-thesis/render-rules", json=body).status_code == 403
    assert client.post("/api/papers/2030-thesis/render-rules", json={**body, "kind": "nope"}, headers=H).status_code == 400
    assert client.post("/api/papers/2030-thesis/render-rules", json={"name": "a b", "kind": "wrap"},
                       headers=H).status_code == 400
    result = client.post("/api/papers/2030-thesis/render-rules", json=body, headers=H).json()
    assert result["ok"]
    text = (paper / "paper-review.toml").read_text(encoding="utf-8")
    assert text.startswith("# 声明\n[[docs]]") and text.endswith('[render]\nwrap = ["mystery"]\n')
    after = client.get("/api/papers/2030-thesis/document").json()
    assert after["stats"]["render"]["en"]["unknown_envs"] == {}
    assert any("Inside." in (r["cells"].get("en") or {}).get("html", "") for r in after["rows"] if r["type"] == "block")


# ---------------------------------------------------------------------------
# 收尾：章号格式、条件分支、标题环境的其余参数、缓存依赖、多行数组
# ---------------------------------------------------------------------------


def test_chapter_number_format_from_chaptername_ctex_and_setting(tmp_path):
    write(tmp_path / "zh.cls", r"""
        \LoadClass{book}
        \renewcommand{\chaptername}{第\CJKnumber{\thechapter}章}
        """)
    body = "".join(rf"\chapter{{C{n}}}\label{{c{n}}}" + "\n" for n in range(1, 12))
    write(tmp_path / "main.tex", "\\documentclass{zh}\n\\begin{document}\n" + body
          + "\\section{S}\nSee \\ref{c2}.\n\\end{document}\n")
    _, rendered = build(tmp_path)
    numbers = [n for level, n, _ in headings(rendered) if level == "chapter"]
    assert numbers[:2] == ["第一章", "第二章"] and numbers[9:] == ["第十章", "第十一章"]
    assert ("section", "11.1", "S") in headings(rendered)  # 节号仍按数字章号
    assert ">2</a>" in html_of(rendered)  # 引用章仍显示数字
    _, rendered = build(tmp_path, {"chapter_format": "Chapter {n}"})
    assert headings(rendered)[0] == ("chapter", "Chapter 1", "C1")

    ctex = tmp_path / "ctex"
    write(ctex / "main.tex", r"""
        \documentclass{ctexbook}
        \begin{document}
        \chapter{绪论}
        \end{document}
        """)
    _, rendered = build(ctex)
    assert headings(rendered) == [("chapter", "第一章", "绪论")]
    write(ctex / "main.tex", r"""
        \documentclass{book}
        \usepackage{ctex}
        \ctexset{chapter={name={Chapter~,},number=\arabic{chapter}}}
        \begin{document}
        \chapter{Intro}
        \end{document}
        """)
    _, rendered = build(ctex)
    assert headings(rendered) == [("chapter", "Chapter 1", "Intro")]


DEGREE_CLS = r"""
\LoadClass{book}
\newif\ifbachelordegree\bachelordegreefalse
\newif\ifmasterdegree\masterdegreetrue
\DeclareOption{bachelor}{\bachelordegreetrue}
\DeclareOption{doctor}{\masterdegreefalse\def\@level{doctor}}
\ProcessOptions
\InputIfFileExists{degree.cfg}{}{}
\newcommand{\major}[1]{\renewcommand{\@major}{#1}}
\newcommand{\degree}[1]{\def\@appdegree{#1}}
\newenvironment{englishabstract}[1]{\newcommand{\@keywords}{#1}
  \ifbachelordegree\chapter*{Summary}\else\chapter*{Abstract}\fi}{\begin{description}\item[Keywords:] \@keywords\end{description}}
"""
DEGREE_CFG = r"""
\newcommand{\appdegreepre}{申请学位类别}
\ifbachelordegree
\newcommand{\majorpre}{专业}
\else\ifmasterdegree
\newcommand{\majorpre}{硕士专业}
\else
\newcommand{\majorpre}{一级学科名称}
\fi
\fi
\ifdefstring{\@level}{doctor}{\newcommand{\levelpre}{博士层次}}{\newcommand{\levelpre}{其他}}
"""


def degree_thesis(root: Path, option: str) -> Path:
    write(root / "degree.cls", DEGREE_CLS)
    write(root / "degree.cfg", DEGREE_CFG)
    write(root / "main.tex", rf"""
        \documentclass[{option}]{{degree}}
        \begin{{document}}
        \major{{控制科学与工程}}

        \degree{{工学博士}}

        \begin{{englishabstract}}{{navigation, AUV}}
        Body text.
        \end{{englishabstract}}
        \end{{document}}
        """)
    return root


def test_conditionals_follow_documentclass_options(tmp_path):
    env, rendered = build(degree_thesis(tmp_path / "d", "doctor"))
    html = html_of(rendered)
    assert '<span class="meta-k">一级学科名称</span> 控制科学与工程' in html  # 本科分支不再覆盖博士分支
    assert '<span class="meta-k">申请学位类别</span> 工学博士' in html  # \degree 存进 \@appdegree，键名取 \appdegreepre
    assert env.walk.rules.class_macros["levelpre"].body == "博士层次"
    assert headings(rendered) == [("chapter", "", "Abstract")]
    _, rendered = build(degree_thesis(tmp_path / "b", "bachelor"))
    assert '<span class="meta-k">专业</span>' in html_of(rendered)
    assert headings(rendered) == [("chapter", "", "Summary")]


def test_heading_environment_keeps_other_arguments_at_end(tmp_path):
    _, rendered = build(degree_thesis(tmp_path, "doctor"))
    html = html_of(rendered)
    assert '<div class="keywords"><span class="env-label">Keywords</span> navigation, AUV</div>' in html
    assert html.index("Body text.") < html.index("navigation, AUV")
    assert not rendered.renderer.unknown and not rendered.renderer.unknown_envs


def test_render_cache_follows_input_files_in_any_directory(tmp_path):
    repo = tmp_path / "repo"
    paper = repo / "2030-book"
    write(paper / "main.tex", r"""
        \documentclass{book}
        \begin{document}
        \input{chapters/ch1}
        \end{document}
        """)
    chapter = write(paper / "chapters" / "ch1.tex", r"""
        \chapter{One}
        Old words.
        """)
    write(paper / "paper-review.toml", """
        [[docs]]
        id = "main"
        kind = "manuscript"
        root = "."
        en = "main.tex"
        build_dir = "."
        """)
    cfg = configmod.load(write(tmp_path / "config.toml", f'repo = "{repo}"\n'))
    client = TestClient(create_app(cfg, "2030-book", tmp_path / "state"), base_url="http://127.0.0.1")

    def text() -> str:
        rows = client.get("/api/papers/2030-book/document").json()["rows"]
        return "\n".join((r["cells"].get("en") or {}).get("html", "") for r in rows if r["type"] == "block")

    assert "Old words." in text()
    chapter.write_text("\\chapter{One}\nNew words here.\n", encoding="utf-8")
    assert "New words here." in text()


def test_set_render_rule_keeps_multiline_arrays(tmp_path):
    path = write(tmp_path / "paper-review.toml", """
        [render]
        # 包装
        wrap = [
            "Main",    # 主环境
            "Other",
            "Last"
        ]
        drop = ["x"]
        """)
    paper = configmod.PaperConfig("t", tmp_path, tmp_path)
    configmod.set_render_rule(paper, "New", "wrap")
    configmod.set_render_rule(paper, "Other", "drop")
    assert path.read_text(encoding="utf-8") == textwrap.dedent("""
        [render]
        # 包装
        wrap = [
            "Main",    # 主环境
            "Last",
            "New",
        ]
        drop = ["x", "Other"]
        """).lstrip()
    configmod.set_render_rule(paper, "Main", "box")
    assert paper.render_settings()["wrap"] == ["Last", "New"]
    assert "# 主环境" in path.read_text(encoding="utf-8")
