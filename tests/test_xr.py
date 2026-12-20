"""xr / xr-hyper 跨文档引用：\\externaldocument[前缀][nocite]{文件} 声明的外部文档，按其 build 目录里的 .aux
读标签编号；同一论文里已登记的文档（如补充材料）可点过去，未登记的（如扩展结果）只显示编号；
稿件重定义 \\thesubsection（S5.7 式）时，按源码推算的编号也照它排，不误报“编号与源码不一致”。用 demo 稿件。"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import tbl
from marglot.server import create_app

SUPP_PREAMBLE = r"""\documentclass[journal]{IEEEtran}
\usepackage{xr-hyper}
\externaldocument[][nocite]{build/main}
\externaldocument[ext-][nocite]{build/extended/extended_results}
\renewcommand{\thesection}{S\arabic{section}}
\renewcommand{\thesubsection}{\thesection.\arabic{subsection}}
\begin{document}
"""

SUPP_BODY = r"""
%%¶ s-one
\section{{{0}}}
%%¶ s-two
\subsection{{{1}}}
\label{{supp:x}}
%%¶ s-p1
{2}~\ref{{supp:x}}; {3}~\ref{{ext-sec-e}}.
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def setup_xr(ms: Path) -> None:
    for lang_dir, words in ((ms, ("One", "Two", "See", "and")), (ms / "zh", ("一", "二", "见", "以及"))):
        write(lang_dir / "supplementary.tex", SUPP_PREAMBLE + "\\input{supp/body}\n\\end{document}\n")
        write(lang_dir / "supp" / "body.tex", SUPP_BODY.format(*words))
        main = (lang_dir / "main.tex").read_text(encoding="utf-8")
        main = main.replace(r"\begin{document}", "\\usepackage{xr-hyper}\n\\externaldocument[][nocite]{build/supplementary}\n"
                                                 "\\begin{document}", 1)
        write(lang_dir / "main.tex", main)
        intro = lang_dir / "sections" / "intro.tex"
        text = intro.read_text(encoding="utf-8")
        write(intro, text.replace("%%¶ intro-04", "%%¶ intro-xr\nSupp~\\ref{supp:x}.\n%%¶ intro-04", 1))
        # 构建产物：补充材料的 S1.2 小节、扩展结果的 E3 节（扩展结果不是登记的文档）
        write(lang_dir / "build" / "main.aux", "\\relax\n")
        write(lang_dir / "build" / "supplementary.aux",
              "\\relax\n\\newlabel{supp:x}{{S1.1}{1}{Two}{subsection.1.1}{}}\n")
    write(ms / "build" / "extended" / "extended_results.aux", "\\relax\n\\newlabel{sec-e}{{E3}{2}{Extra}{section.3}{}}\n")
    # 中文稿的扩展结果引用指向上级目录的英文构建（与真实稿件一致）
    zh_supp = ms / "zh" / "supplementary.tex"
    write(zh_supp, zh_supp.read_text(encoding="utf-8").replace("{build/extended/", "{../build/extended/"))


def test_cross_document_refs(demo_cfg, tmp_path):
    ms = demo_cfg.papers[0].manuscript
    setup_xr(ms)
    client = TestClient(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()), base_url="http://127.0.0.1")
    assert [d["id"] for d in client.get("/api/papers/demo/docs").json()["docs"]] == ["main", "supp"]

    main = client.get("/api/papers/demo/document").json()
    for lang in ("zh", "en"):
        render = main["stats"]["render"][lang]
        assert render["unresolved_refs"] == [], (lang, render["unresolved_refs"])
    row = next(r for r in main["rows"] if r.get("id") == "intro-xr")
    html = row["cells"]["en"]["html"]
    # 补充材料是登记的文档：编号 S1.1，可点到补充材料的锚点
    assert re.search(r'<a class="xref xdoc" href="\?paper=demo&amp;doc=supp#L-en-supp:x"[^>]*>S1\.1</a>', html), html

    supp = client.get("/api/papers/demo/document?doc=supp").json()
    for lang in ("zh", "en"):
        render = supp["stats"]["render"][lang]
        assert not render["unresolved_refs"] and not render["ref_mismatch"] and not render["refs_from_source"], (lang, render)
    heading = next(r for r in supp["rows"] if r.get("id") == "s-two")
    assert heading["cells"]["zh"]["number"] == heading["cells"]["en"]["number"] == "S1.1"
    # 补充材料引用扩展结果（前缀 ext-，未登记的文档）：只显示编号 E3，不是链接
    for lang in ("zh", "en"):
        ext = next(r for r in supp["rows"] if r.get("id") == "s-p1")["cells"][lang]["html"]
        assert re.search(r'<span class="xref xdoc external"[^>]*>E3</span>', ext), ext


def test_registered_attachment_in_subdirectory(demo_cfg, tmp_path):
    """扩展结果式的文档：主文件在子目录、在稿件根目录编译（产物在 build/extended）、章节文件没有编号行。
    登记后补充材料里指向它的引用可点；它自己引用补充材料的标签按编译目录（稿件根）找到 aux。"""
    ms = demo_cfg.papers[0].manuscript
    setup_xr(ms)
    write(ms / "extended" / "extended_results.tex",
          "\\documentclass{article}\n\\usepackage{xr-hyper}\n\\externaldocument[][nocite]{build/supplementary}\n"
          "\\renewcommand{\\thesection}{E\\arabic{section}}\n\\begin{document}\n\\input{extended/ch1}\n\\end{document}\n")
    write(ms / "extended" / "ch1.tex", "\\section{Extra}\n\\label{sec-e}\nBack to~\\ref{supp:x}.\n")
    write(ms / "build" / "extended" / "extended_results.aux",
          "\\relax\n\\newlabel{sec-e}{{E3}{2}{Extra}{section.3}{}}\n")
    decl = demo_cfg.papers[0].dir / "paper-review.toml"
    write(decl, '[[docs]]\nid = "main"\nkind = "manuscript"\nroot = "manuscript-ieee"\nzh = "zh/main.tex"\nen = "main.tex"\n\n'
                '[[docs]]\nid = "supp"\nkind = "supplement"\nroot = "manuscript-ieee"\nzh = "zh/supplementary.tex"\n'
                'en = "supplementary.tex"\n\n[[docs]]\nid = "extended"\nkind = "attachment"\nroot = "manuscript-ieee"\n'
                'en = "extended/extended_results.tex"\nbuild_dir = "../build/extended"\n')
    client = TestClient(create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl()), base_url="http://127.0.0.1")
    supp = client.get("/api/papers/demo/document?doc=supp").json()
    # 扩展结果只有英文：中英两侧的引用都跳到它的英文锚点
    for lang in ("zh", "en"):
        html = next(r for r in supp["rows"] if r.get("id") == "s-p1")["cells"][lang]["html"]
        assert re.search(r'<a class="xref xdoc" href="\?paper=demo&amp;doc=extended#L-en-sec-e"[^>]*>E3</a>', html), html
    ext = client.get("/api/papers/demo/document?doc=extended").json()
    assert not ext["stats"]["render"]["en"]["unresolved_refs"]
    text = " ".join((r.get("cells", {}).get("en") or {}).get("html", "") for r in ext["rows"])
    assert "Back to" in text and re.search(r'href="\?paper=demo&amp;doc=supp#L-en-supp:x"[^>]*>S1\.1<', text), text
