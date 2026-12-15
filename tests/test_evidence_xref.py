"""内部引用证据（kind="xref"）与孤立标签反查（xref-orphans）：校验、机械检查、动态编号、批量导入、MCP 与网页跳转。"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import serve, single_doc_layout, wait_until
from marglot import cli, mcp
from marglot.ext.evidence import evidence as ev
from marglot.server import create_app

HEADERS = {"X-Paper-Review": "1"}

SUPP_MAIN = r"""\documentclass[journal]{IEEEtran}
\renewcommand{\thesection}{S\arabic{section}}
\renewcommand{\thesubsection}{\thesection.\arabic{subsection}}
\renewcommand{\thetable}{S\arabic{table}}
\renewcommand{\thefigure}{S\arabic{figure}}
\begin{document}
\input{supp/body}
\end{document}
"""

SUPP_BODY_ZH = r"""%%¶ s-sec-ood
\section{分布外实验}\label{supp:sec-ood}
%%¶ s-p1
本节给出分布外故障工况下的详细对照。
%%¶ s-tab-base
\begin{table}[!t]
\caption{基准设置}\label{supp:tab-base}
\begin{tabular}{cc}
项 & 值 \\
A & 1 \\
\end{tabular}
\end{table}
%%¶ s-tab-ood
\begin{table}[!t]
\caption{分布外对比}\label{supp:tab-ood}
\begin{tabular}{cc}
方法 & 误差 \\
本文 & 0.12 \\
\end{tabular}
\end{table}
%%¶ s-fig-curve
\begin{figure}[!t]
\caption{误差曲线}\label{supp:fig-curve}
\end{figure}
%%¶ s-sec-orphan
\section{未引用附录}\label{supp:sec-orphan}
%%¶ s-p2
这一节没有被正文引用。
%%¶ s-tab-para-only
\begin{table}[!t]
\caption{仅按段引用的表}\label{supp:tab-para-only}
\begin{tabular}{cc}
X & Y \\
1 & 2 \\
\end{tabular}
\end{table}
"""

SUPP_BODY_EN = r"""%%¶ s-sec-ood
\section{OOD Experiments}\label{supp:sec-ood}
%%¶ s-p1
Detailed out-of-distribution fault comparisons.
%%¶ s-tab-base
\begin{table}[!t]
\caption{Baseline Setup}\label{supp:tab-base}
\begin{tabular}{cc}
Item & Val \\
A & 1 \\
\end{tabular}
\end{table}
%%¶ s-tab-ood
\begin{table}[!t]
\caption{OOD Comparison}\label{supp:tab-ood}
\begin{tabular}{cc}
Method & Err \\
Ours & 0.12 \\
\end{tabular}
\end{table}
%%¶ s-fig-curve
\begin{figure}[!t]
\caption{Error Curves}\label{supp:fig-curve}
\end{figure}
%%¶ s-sec-orphan
\section{Unreferenced Appendix}\label{supp:sec-orphan}
%%¶ s-p2
This section is not referenced in main.
%%¶ s-tab-para-only
\begin{table}[!t]
\caption{Table referenced by para}\label{supp:tab-para-only}
\begin{tabular}{cc}
X & Y \\
1 & 2 \\
\end{tabular}
\end{table}
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def setup_dual_doc(demo_cfg, tmp_path: Path):
    """在 demo-repo 临时副本里构造 main + supp 双文档夹具，含 xr-hyper 与 .aux。"""
    paper = demo_cfg.paper("demo")
    ms = paper.manuscript
    # main 改为 IEEEtran（测试第 II-A 节罗马节号）并加上方法小节与指向 supp:tab-base 的 \ref。
    for lang_dir, title, intro_extra, sec_block in (
        (
            ms / "zh",
            "示例稿件",
            "\n%%¶ intro-05\n分布外工况保持最低误差，基准设置见表~\\ref{supp:tab-base}。\n",
            "\n%%¶ meth-00\n\\section{方法}\n%%¶ meth-01\n\\subsection{滤波器设计}\\label{sec:filter}\n"
            "%%¶ meth-02\n核心更新公式见本节。\n",
        ),
        (
            ms,
            "Demo Paper",
            "\n%%¶ intro-05\nOOD error stays lowest; baseline setup is in Table~\\ref{supp:tab-base}.\n",
            "\n%%¶ meth-00\n\\section{Method}\n%%¶ meth-01\n\\subsection{Filter Design}\\label{sec:filter}\n"
            "%%¶ meth-02\nCore update rule is in this subsection.\n",
        ),
    ):
        main_tex = (lang_dir / "main.tex").read_text(encoding="utf-8")
        main_tex = main_tex.replace(r"\documentclass{ctexart}", r"\documentclass[journal]{IEEEtran}")
        main_tex = main_tex.replace(r"\documentclass{article}", r"\documentclass[journal]{IEEEtran}")
        main_tex = main_tex.replace(
            r"\begin{document}",
            "\\usepackage{xr-hyper}\n\\externaldocument[][nocite]{build/supplementary}\n\\begin{document}",
            1,
        )
        write(lang_dir / "main.tex", main_tex)
        intro = lang_dir / "sections" / "intro.tex"
        write(intro, intro.read_text(encoding="utf-8") + intro_extra + sec_block)
        write(lang_dir / "supplementary.tex", SUPP_MAIN)
        write(lang_dir / "supp" / "body.tex", SUPP_BODY_ZH if lang_dir.name == "zh" else SUPP_BODY_EN)
        write(
            lang_dir / "build" / "supplementary.aux",
            "\\relax\n"
            "\\newlabel{supp:sec-ood}{{S1}{1}{OOD}{section.1}{}}\n"
            "\\newlabel{supp:tab-base}{{S1}{1}{Base}{table.1}{}}\n"
            "\\newlabel{supp:tab-ood}{{S2}{2}{OOD}{table.2}{}}\n"
            "\\newlabel{supp:fig-curve}{{S1}{2}{Curve}{figure.1}{}}\n"
            "\\newlabel{supp:sec-orphan}{{S2}{3}{Orphan}{section.2}{}}\n"
            "\\newlabel{supp:tab-para-only}{{S3}{3}{Para}{table.3}{}}\n",
        )
    config = tmp_path / "config.toml"
    config.write_text(config.read_text(encoding="utf-8") + '\n[plugins]\nenable=["evidence","evidence-ui"]\n', encoding="utf-8")
    return paper, config


def run_ev(config: Path, state_dir: Path, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["evidence", *args, "--paper", "demo", "--config", str(config), "--state-dir", str(state_dir)])
    return code, out.getvalue(), err.getvalue()


def test_validate_xref_fields():
    base = lambda item: {  # noqa: E731
        "type": "other",
        "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
        "evidence": [item],
    }
    # 合法：label、para、同时给出（label 优先）、可选 note
    ev.validate_claim(base({"kind": "xref", "doc": "supp", "label": "supp:tab-ood"}))
    ev.validate_claim(base({"kind": "xref", "doc": "supp", "para": "s-p1"}))
    ev.validate_claim(base({"kind": "xref", "doc": "supp", "label": "supp:tab-ood", "para": "s-tab-ood", "note": "见第 2 行"}))
    # 非法：缺 doc、空 doc、label 与 para 都缺、空 label、非字符串 note
    for bad in (
        {"kind": "xref", "label": "supp:tab-ood"},
        {"kind": "xref", "doc": "  ", "label": "supp:tab-ood"},
        {"kind": "xref", "doc": "supp"},
        {"kind": "xref", "doc": "supp", "label": ""},
        {"kind": "xref", "doc": "supp", "label": "", "para": "s-p1"},
        {"kind": "xref", "doc": "supp", "para": "   "},
        {"kind": "xref", "doc": "supp", "label": "supp:tab-ood", "note": 123},
    ):
        with pytest.raises(ev.EvidenceError):
            ev.validate_claim(base(bad))


def test_import_check_dynamic_numbers_and_broken_targets(demo_cfg, tmp_path):
    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    claims_file = tmp_path / "xrefs.json"
    claims_file.write_text(
        json.dumps(
            [
                {
                    "type": "other",
                    "doc": "main",
                    "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
                    "statement": "分布外完整对比见补充材料表",
                    "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:tab-ood", "note": "主对比表"}],
                },
                {
                    "type": "other",
                    "doc": "main",
                    "anchor": {"para": "intro-01", "quote": {"zh": "审阅者把中文稿与英文稿并排阅读。"}},
                    "statement": "滤波器设计细节见方法小节",
                    "evidence": [
                        {"kind": "xref", "doc": "main", "label": "sec:filter"},
                        {"kind": "xref", "doc": "supp", "para": "s-p1"},
                    ],
                },
                {
                    "type": "other",
                    "doc": "main",
                    "anchor": {"para": "intro-04", "quote": {"zh": "每一段都带一个稳定的编号。"}},
                    "statement": "故意指向不存在的标签（即便给了存在的 para，label 优先）",
                    "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:missing", "para": "s-p1"}],
                },
                {
                    "type": "other",
                    "doc": "main",
                    "anchor": {"para": "intro-04", "quote": {"zh": "每一段都带一个稳定的编号。"}},
                    "statement": "指向不存在的段落",
                    "evidence": [{"kind": "xref", "doc": "supp", "para": "s-no-such-para"}],
                },
                {
                    "type": "other",
                    "doc": "main",
                    "anchor": {"para": "intro-04", "quote": {"zh": "每一段都带一个稳定的编号。"}},
                    "statement": "指向不存在的文档",
                    "evidence": [{"kind": "xref", "doc": "ghost", "label": "x"}],
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 1. 批量导入
    code, out, err = run_ev(config, state_dir, "import", "--file", str(claims_file), "--by", "tester")
    assert code == 0, err
    ids = [line.split("\t")[0] for line in out.strip().splitlines()]
    assert ids == ["c0001", "c0002", "c0003", "c0004", "c0005"]
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    c1_hash = ev.content_hash(store.claim("c0001"))
    assert store.claim("c0001")["created"]["by"] == "tester"

    # 2. 机械检查（存在 / 不存在）
    code, out, _ = run_ev(config, state_dir, "check")
    assert code == 1
    by_id = {line.split("\t")[0]: line for line in out.splitlines() if "\t" in line}
    assert "通过" in by_id["c0001"] and "补充材料表 S2" in by_id["c0001"]
    assert "通过" in by_id["c0002"] and "第 II-A 节" in by_id["c0002"] and "补充材料段落 s-p1" in by_id["c0002"]
    for bad_id in ("c0003", "c0004", "c0005"):
        assert "未通过" in by_id[bad_id] and "引用目标不存在" in by_id[bad_id]

    # 3. 网页接口状态与动态编号
    app = create_app(demo_cfg, "demo", state_dir, plugin_table={"enable": ["evidence", "evidence-ui"]})
    client = TestClient(app, base_url="http://127.0.0.1")
    data = client.get("/api/papers/demo/evidence?doc=main").json()
    claims = {c["id"]: c for c in data["claims"]}
    assert claims["c0001"]["check"]["xref"]["ok"] is True
    assert claims["c0001"]["check"]["xref"]["targets"]["1"]["display"] == "补充材料表 S2"
    assert claims["c0001"]["check"]["xref"]["targets"]["1"]["para"] == "s-tab-ood"
    assert claims["c0002"]["check"]["xref"]["targets"]["1"]["display"] == "第 II-A 节"
    assert claims["c0002"]["check"]["xref"]["targets"]["2"]["display"] == "补充材料段落 s-p1"
    for bad_id in ("c0003", "c0004", "c0005"):
        ck = claims[bad_id]["check"]
        assert ck["xref"]["ok"] is False and ck["status"] == "stale" and ck["status_name"] == "引用目标不存在"
    # 目标不存在时拒绝作者确认（409）
    resp = client.post(
        "/api/papers/demo/evidence/c0003/author",
        json={"verdict": "confirm", "hash": claims["c0003"]["check"]["hash"]},
        headers=HEADERS,
    )
    assert resp.status_code == 409 and "引用目标不存在" in resp.json()["detail"]

    # 4. 在 supp 中表 S2 前面插入一张新表并移除旧 aux（改由源码计数），rebuild 后自动变为“补充材料表 S3”，主张哈希不变
    extra_table = (
        "%%¶ s-tab-new\n\\begin{table}[!t]\n\\caption{新增表}\\label{supp:tab-new}\n"
        "\\begin{tabular}{cc}\nK & V \\\\\n1 & 2 \\\\\n\\end{tabular}\n\\end{table}\n"
    )
    for lang_dir in (paper.manuscript / "zh", paper.manuscript):
        body = lang_dir / "supp" / "body.tex"
        body.write_text(body.read_text(encoding="utf-8").replace("%%¶ s-tab-ood", extra_table + "%%¶ s-tab-ood"), encoding="utf-8")
        (lang_dir / "build" / "supplementary.aux").unlink()

    assert ev.content_hash(store.claim("c0001")) == c1_hash
    updated = client.get("/api/papers/demo/evidence?doc=main").json()
    c1_after = next(c for c in updated["claims"] if c["id"] == "c0001")
    assert c1_after["check"]["xref"]["targets"]["1"]["display"] == "补充材料表 S3"
    code, out, _ = run_ev(config, state_dir, "check", "--claim", "c0001")
    assert code == 0 and "补充材料表 S3" in out


def test_xref_orphans_cli_and_mcp(demo_cfg, tmp_path):
    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    # main 里已有 \ref{supp:tab-base}；再补三条 xref 证据：
    # - supp:tab-ood（仅 xref label）
    # - supp:tab-base（同时有 \ref 与 xref）
    # - s-tab-para-only（仅 xref para，指向 supp:tab-para-only 所在段落）
    store.save_claims([
        {"type": "other", "doc": "main", "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
         "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:tab-ood"},
                      {"kind": "xref", "doc": "supp", "label": "supp:tab-base"},
                      {"kind": "xref", "doc": "supp", "para": "s-tab-para-only"}]},
    ])
    # 孤立的应只有：supp:sec-ood、supp:fig-curve、supp:sec-orphan
    code, out, err = run_ev(config, state_dir, "xref-orphans", "--doc", "supp", "--json")
    assert code == 0, err
    data = json.loads(out)
    assert data["doc"] == "supp" and data["from"] == "main" and data["total"] == 6
    assert data["referenced"] == {"ref": 0, "xref": 2, "both": 1}
    assert data["orphan_count"] == 3
    assert data["orphans"] == [
        {"label": "supp:sec-ood", "kind": "section", "display": "第 S1 节", "para": "s-sec-ood"},
        {"label": "supp:fig-curve", "kind": "figure", "display": "图 S1", "para": "s-fig-curve"},
        {"label": "supp:sec-orphan", "kind": "section", "display": "第 S2 节", "para": "s-sec-orphan"},
    ]

    # 文本输出模式（TSV + stderr 汇总）
    code, out, err = run_ev(config, state_dir, "xref-orphans", "--doc", "supp")
    assert code == 0
    lines = [line.split("\t") for line in out.strip().splitlines()]
    assert lines == [
        ["supp:sec-ood", "section", "第 S1 节", "s-sec-ood"],
        ["supp:fig-curve", "figure", "图 S1", "s-fig-curve"],
        ["supp:sec-orphan", "section", "第 S2 节", "s-sec-orphan"],
    ]
    assert "孤立 3 个" in err

    # MCP 同步可用
    box = mcp.Toolbox(config, state_dir=state_dir)
    info = box.help("evidence", "xref-orphans")
    assert info["parameters"]["required"] == ["paper", "doc"]
    res = box.call("evidence", {"action": "xref-orphans", "paper": "demo", "doc": "supp", "from_doc": "main", "json": True})
    assert not res["isError"]
    assert json.loads(res["content"][0]["text"]) == data

    # 删除 aux 后，未解析的 \ref{supp:tab-base} 仍被识别为已引用
    for lang_dir in (paper.manuscript / "zh", paper.manuscript):
        (lang_dir / "build" / "supplementary.aux").unlink()
    code, out, _ = run_ev(config, state_dir, "xref-orphans", "--doc", "supp", "--json")
    assert code == 0
    assert [o["label"] for o in json.loads(out)["orphans"]] == ["supp:sec-ood", "supp:fig-curve", "supp:sec-orphan"]


def test_ui_xref_card_and_click_jump(demo_cfg, tmp_path, browser):
    """网页端：证据卡片显示“→ 补充材料表 S2”与“→ 第 II-A 节”，点击跨文档/同文档跳到目标段落；缺失目标显示报错并禁用确认。"""
    pytest.importorskip("playwright.sync_api")
    paper, _ = setup_dual_doc(demo_cfg, tmp_path)
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    ids = store.save_claims([
        {
            "type": "other",
            "doc": "main",
            "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
            "statement": "分布外完整对比与设计细节",
            "evidence": [
                {"kind": "xref", "doc": "supp", "label": "supp:tab-ood", "note": "见主对比表"},
                {"kind": "xref", "doc": "main", "label": "sec:filter"},
            ],
        },
        {
            "type": "other",
            "doc": "main",
            "anchor": {"para": "intro-04", "quote": {"zh": "每一段都带一个稳定的编号。"}},
            "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:does-not-exist"}],
        },
    ])
    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table={"enable": ["evidence", "evidence-ui"]})
    server, thread, url = serve(app)
    ctx = browser.new_context(viewport={"width": 1280, "height": 840})
    errors: list[str] = []
    try:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + "?paper=demo", wait_until="networkidle")
        page.wait_for_selector(f'.ev-badge[data-claim="{ids[0]}"]')

        # 打开第一条主张：看到两条内部引用按钮
        page.locator(f'.ev-badge[data-claim="{ids[0]}"]').first.click()
        pane = page.locator(".win .ev-claim-pane")
        pane.locator(".ev-xref-link").first.wait_for()
        links = pane.locator(".ev-xref-link").all_inner_texts()
        assert links == ["→ 补充材料表 S2", "→ 第 II-A 节"]
        assert "见主对比表" in pane.inner_text()

        # 点击“→ 补充材料表 S2”：在 Marglot 内打开补充材料窗口并定位到 s-tab-ood
        pane.locator(".ev-xref-link").first.click()
        wait_until(page, "document.querySelectorAll('.win:has(.doc-root)').length === 2")
        wait_until(
            page,
            "[...document.querySelectorAll('.win:has(.doc-root)')].some("
            "w => w.querySelector('.picker-label')?.textContent === '补充材料'"
            " && w.querySelector('.row[data-pid=\"s-tab-ood\"].flash'))",
        )

        # 点击“→ 第 II-A 节”：跳回正文并高亮 meth-01 标题行
        pane.locator(".ev-xref-link").nth(1).click()
        wait_until(
            page,
            "[...document.querySelectorAll('.win:has(.doc-root)')].some("
            "w => w.querySelector('.picker-label')?.textContent === '正文'"
            " && w.querySelector('.row[data-pid=\"meth-01\"].flash'))",
        )

        # 打开第二条主张（目标不存在）：显示“引用目标不存在”且确认按钮禁用
        page.locator(f'.ev-badge[data-claim="{ids[1]}"]').first.click()
        wait_until(page, f"document.querySelector('.win-tools .ev-id')?.textContent === '{ids[1]}'")
        assert "引用目标不存在" in pane.inner_text()
        assert page.locator('.win-tools [data-act="confirm"]').is_disabled()
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(timeout=5)


# ---------------------------------------------------------------------------
# 6 项使用反馈修正：TeX 引文规范化、段落归属校验、父子覆盖、带 id 更新、撤回、逐条 doc 警告
# ---------------------------------------------------------------------------


def test_tex_quote_normalization_and_backslash_hint(demo_cfg, tmp_path):
    """项 4：引文比对前规范化常见 TeX 写法与通配 \\ref/\\eqref/\\cite*；仍未命中且含反斜杠时给出 TeX 提示。"""
    text = "在 10–20 ms 内（破折号—示例），分布外方法a降低 12.3%，详见 S3.2a、式 (7) 与 [61, 62]，公式 $x\\,y$。"
    # 常见 TeX 写法全部匹配
    assert ev.find_quote(text, r"10--20\,ms 内（破折号---示例）")
    assert ev.find_quote(text, r"\textbf{分布外}\emph{方法}\textsuperscript{a}降低 12.3\%")
    assert ev.find_quote(text, r"详见~\ref{supp:s32a}、式~\eqref{eq:7} 与 \citep{a,b}")
    assert ev.find_quote(text, r"公式 $x\,y$")
    # 通配不匹配缺失内容或过长内容；纯通配不匹配
    assert not ev.find_quote("详见 ", r"详见~\ref{supp:s32a}")
    assert not ev.find_quote(text, r"\ref{supp:s32a}")
    assert not ev.find_quote(text, r"方法\underline{未知宏}")
    # 数学式内反斜杠不误判为 TeX 源码
    assert ev.has_tex_backslash(r"方法\underline{未知宏}")
    assert not ev.has_tex_backslash(r"公式 $x\,y$ 改了文字")

    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    # 在 main/intro-05 放含 %、–、\ref、\textsuperscript 的真实渲染段
    zh_intro = paper.manuscript / "zh" / "sections" / "intro.tex"
    zh_intro.write_text(
        zh_intro.read_text(encoding="utf-8").replace(
            "分布外工况保持最低误差，基准设置见表~\\ref{supp:tab-base}。",
            "分布外\\textbf{工况}\\textsuperscript{a}在 10--20\\,ms 内降低 12.3\\%，基准设置见表~\\ref{supp:tab-base}。",
        ),
        encoding="utf-8",
    )
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    ids = store.save_claims([
        {
            "type": "other", "doc": "main",
            "anchor": {"para": "intro-05", "quote": {"zh": r"分布外\textbf{工况}\textsuperscript{a}在 10--20\,ms 内降低 12.3\%，基准设置见表~\ref{supp:tab-base}"}},
            "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:tab-base"}],
        },
        {
            "type": "other", "doc": "main",
            "anchor": {"para": "intro-05", "quote": {"zh": r"分布外\underline{未覆盖宏}工况"}},
            "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:tab-base"}],
        },
        {
            "type": "other", "doc": "main",
            "anchor": {"para": "intro-05", "quote": {"zh": "一段已被改写的纯渲染文字"}},
            "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:tab-base"}],
        },
    ])
    code, out, _ = run_ev(config, state_dir, "check")
    assert code == 1
    by_id = {line.split("\t")[0]: line for line in out.splitlines() if "\t" in line}
    assert "通过" in by_id[ids[0]]
    assert "未通过" in by_id[ids[1]] and "引文似为 TeX 源码，请按 `evidence para` 显示的文字写" in by_id[ids[1]]
    assert "引文不在段落" not in by_id[ids[1]]
    assert "未通过" in by_id[ids[2]] and "zh 引文不在段落 intro-05 中" in by_id[ids[2]]


def test_missing_para_in_doc_rejected_on_import_and_reported_on_check(demo_cfg, tmp_path):
    """项 2：缺 doc 默认 main，锚点段落不在该文档时 import 整批拒绝，check 明确报“段落 P 不在文档 X 中”。"""
    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    batch = tmp_path / "batch.json"
    batch.write_text(json.dumps([
        {"type": "other", "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}}, "evidence": []},
        # 漏写 "doc": "supp"，但 para 是 supp 的 s-p1
        {"type": "other", "anchor": {"para": "s-p1", "quote": {"zh": "本节给出分布外故障工况下的详细对照。"}}, "evidence": []},
    ], ensure_ascii=False), encoding="utf-8")

    code, out, err = run_ev(config, state_dir, "import", "--file", str(batch), "--by", "tester")
    assert code == 2 and "段落 s-p1 不在文档 main 中" in err and out == ""
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    assert store.claims()[0] == []  # 整批拒绝，一条都不写

    # 若库里已有此类主张（例如删段后或手改文件），check 也明确报段落不在文档中
    (cid,) = store.save_claims([
        {"type": "other", "anchor": {"para": "s-p1", "quote": {"zh": "本节给出分布外故障工况下的详细对照。"}}, "evidence": []},
    ])
    code, out, _ = run_ev(config, state_dir, "check", "--claim", cid)
    assert code == 1 and "段落 s-p1 不在文档 main 中" in out and "引文不在段落" not in out


def test_xref_orphans_parent_and_children_coverage(demo_cfg, tmp_path):
    """项 5：xref-orphans 分三类输出（orphans / covered_by_parent / covered_by_children），浮动体按所在节计。"""
    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    # 构造含父子节与节内浮动体的补充材料：
    # - S1 (supp:sec-parent)：正文直接 \ref -> 子节 S1.1、表 S1、S1.1 内图 S1 都算 covered_by_parent
    # - S2 (supp:sec-children)：本身未被指向，子节 S2.1 (\ref) 与 S2.2 (xref) 全部被指向 -> S2 算 covered_by_children；
    #   S2.2 内的表 S2 因所在节 S2.2 被指向算 covered_by_parent
    # - S3 (supp:sec-alone)：真正孤立，其下表 S3 也真正孤立
    supp_zh = r"""%%¶ s-p-head
\section{父节}\label{supp:sec-parent}
%%¶ s-p-tab
\begin{table}[!t]\caption{父节表}\label{supp:tab-in-parent}\begin{tabular}{c}1\end{tabular}\end{table}
%%¶ s-p-sub
\subsection{父节子节}\label{supp:sec-parent-sub}
%%¶ s-p-fig
\begin{figure}[!t]\caption{子节图}\label{supp:fig-in-sub}\end{figure}
%%¶ s-c-head
\section{全子节覆盖节}\label{supp:sec-children}
%%¶ s-c-sub1
\subsection{子节一}\label{supp:sec-c1}
%%¶ s-c-sub2
\subsection{子节二}\label{supp:sec-c2}
%%¶ s-c-tab
\begin{table}[!t]\caption{子节二表}\label{supp:tab-in-c2}\begin{tabular}{c}2\end{tabular}\end{table}
%%¶ s-o-head
\section{孤立节}\label{supp:sec-alone}
%%¶ s-o-tab
\begin{table}[!t]\caption{孤立表}\label{supp:tab-alone}\begin{tabular}{c}3\end{tabular}\end{table}
"""
    aux = (
        "\\relax\n"
        "\\newlabel{supp:sec-parent}{{S1}{1}{}{section.1}{}}\n"
        "\\newlabel{supp:tab-in-parent}{{S1}{1}{}{table.1}{}}\n"
        "\\newlabel{supp:sec-parent-sub}{{S1.1}{1}{}{subsection.1.1}{}}\n"
        "\\newlabel{supp:fig-in-sub}{{S1}{1}{}{figure.1}{}}\n"
        "\\newlabel{supp:sec-children}{{S2}{2}{}{section.2}{}}\n"
        "\\newlabel{supp:sec-c1}{{S2.1}{2}{}{subsection.2.1}{}}\n"
        "\\newlabel{supp:sec-c2}{{S2.2}{2}{}{subsection.2.2}{}}\n"
        "\\newlabel{supp:tab-in-c2}{{S2}{2}{}{table.2}{}}\n"
        "\\newlabel{supp:sec-alone}{{S3}{3}{}{section.3}{}}\n"
        "\\newlabel{supp:tab-alone}{{S3}{3}{}{table.3}{}}\n"
    )
    for lang_dir in (paper.manuscript / "zh", paper.manuscript):
        write(lang_dir / "supp" / "body.tex", supp_zh)
        write(lang_dir / "build" / "supplementary.aux", aux)
        intro = lang_dir / "sections" / "intro.tex"
        intro.write_text(
            intro.read_text(encoding="utf-8").replace(
                "\\ref{supp:tab-base}",
                "\\ref{supp:sec-parent} 与 \\ref{supp:sec-c1}",
            ),
            encoding="utf-8",
        )
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    store.save_claims([
        {"type": "other", "doc": "main", "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
         "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:sec-c2"}]},
    ])

    code, out, err = run_ev(config, state_dir, "xref-orphans", "--doc", "supp", "--json")
    assert code == 0, err
    data = json.loads(out)
    assert data["total"] == 10
    assert data["referenced"] == {"ref": 2, "xref": 1, "both": 0}
    assert data["orphan_count"] == 2
    assert [x["label"] for x in data["orphans"]] == ["supp:sec-alone", "supp:tab-alone"]
    assert [x["label"] for x in data["covered_by_parent"]] == [
        "supp:tab-in-parent", "supp:sec-parent-sub", "supp:fig-in-sub", "supp:tab-in-c2",
    ]
    assert [x["label"] for x in data["covered_by_children"]] == ["supp:sec-children"]

    # 文本输出三类分开列，stderr 汇总孤立与覆盖数
    code, out, err = run_ev(config, state_dir, "xref-orphans", "--doc", "supp")
    assert code == 0
    assert "# 孤立（2）" in out and "# 祖先节已指向（4）" in out and "# 全部子节已指向（1）" in out
    assert "孤立 2 个" in err and "祖先节覆盖 4 个" in err and "子节覆盖 1 个" in err


def test_xref_orphans_unlabeled_subsection_in_covered_by_children(demo_cfg, tmp_path):
    """无 label 且不带星号的子节不拖累 covered_by_children；但若其下有带 label 的孙节未指向，则父节仍算孤立。"""
    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    supp_tex = r"""%%¶ s-impl-head
\section{补充实验}\label{supp:sec-impl}
%%¶ s-impl-1
\subsection{先验内结果}\label{supp:sec-s1}
%%¶ s-impl-2
\subsection{跨场景迁移与微调}
\paragraph{跨场景}\label{supp:p-transfer}
该无标签子节正文。
%%¶ s-impl-3
\subsection{消融实验}\label{supp:sec-s3}
%%¶ s-deep-ok
\section{多层覆盖}\label{supp:sec-deep-ok}
%%¶ s-deep-ok-mid
\subsection{无标签中层}
%%¶ s-deep-ok-1
\subsubsection{深层一}\label{supp:sec-d1}
%%¶ s-deep-ok-2
\subsubsection{深层二}\label{supp:sec-d2}
%%¶ s-deep-miss
\section{多层缺失}\label{supp:sec-deep-miss}
%%¶ s-deep-miss-1
\subsection{已指子节}\label{supp:sec-m1}
%%¶ s-deep-miss-mid
\subsection{无标签含未指孙节}
%%¶ s-deep-miss-2a
\subsubsection{已指孙节}\label{supp:sec-m2a}
%%¶ s-deep-miss-2b
\subsubsection{未指孙节}\label{supp:sec-m2b}
%%¶ s-empty-kids
\section{全无标签子节}\label{supp:sec-no-label-kids}
%%¶ s-empty-1
\subsection{无标签子节甲}
%%¶ s-empty-2
\subsection*{星号无标签子节}
"""
    aux = (
        "\\relax\n"
        "\\newlabel{supp:sec-impl}{{S1}{1}{}{section.1}{}}\n"
        "\\newlabel{supp:sec-s1}{{S1.1}{1}{}{subsection.1.1}{}}\n"
        "\\newlabel{supp:sec-s3}{{S1.3}{1}{}{subsection.1.3}{}}\n"
        "\\newlabel{supp:sec-deep-ok}{{S2}{2}{}{section.2}{}}\n"
        "\\newlabel{supp:sec-d1}{{S2.1.1}{2}{}{subsubsection.2.1.1}{}}\n"
        "\\newlabel{supp:sec-d2}{{S2.1.2}{2}{}{subsubsection.2.1.2}{}}\n"
        "\\newlabel{supp:sec-deep-miss}{{S3}{3}{}{section.3}{}}\n"
        "\\newlabel{supp:sec-m1}{{S3.1}{3}{}{subsection.3.1}{}}\n"
        "\\newlabel{supp:sec-m2a}{{S3.2.1}{3}{}{subsubsection.3.2.1}{}}\n"
        "\\newlabel{supp:sec-m2b}{{S3.2.2}{3}{}{subsubsection.3.2.2}{}}\n"
        "\\newlabel{supp:sec-no-label-kids}{{S4}{4}{}{section.4}{}}\n"
    )
    for lang_dir in (paper.manuscript / "zh", paper.manuscript):
        write(lang_dir / "supp" / "body.tex", supp_tex)
        write(lang_dir / "build" / "supplementary.aux", aux)
        intro = lang_dir / "sections" / "intro.tex"
        intro.write_text(
            intro.read_text(encoding="utf-8").replace(
                "\\ref{supp:tab-base}",
                "\\ref{supp:sec-s1}、\\ref{supp:sec-d1}、\\ref{supp:sec-m1} 与 \\ref{supp:sec-m2a}",
            ),
            encoding="utf-8",
        )
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    store.save_claims([
        {"type": "other", "doc": "main", "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
         "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:sec-s3"},
                      {"kind": "xref", "doc": "supp", "label": "supp:sec-d2"}]},
    ])

    code, out, err = run_ev(config, state_dir, "xref-orphans", "--doc", "supp", "--json")
    assert code == 0, err
    data = json.loads(out)
    assert [x["label"] for x in data["covered_by_children"]] == ["supp:sec-impl", "supp:sec-deep-ok"]
    assert [x["label"] for x in data["orphans"]] == ["supp:sec-deep-miss", "supp:sec-m2b", "supp:sec-no-label-kids"]
    assert data["orphan_count"] == 3


def test_update_by_id_requires_current_hash_and_respects_signatures(demo_cfg, tmp_path):
    """项 1：带 id 的 add/import 即为更新，须带当前 hash，不符整批拒绝；沿用已有签名失效规则。"""
    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    c1_file = tmp_path / "c1.json"
    c1_file.write_text(json.dumps({
        "type": "other", "doc": "main",
        "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
        "statement": "初版陈述",
        "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:tab-ood"}],
    }, ensure_ascii=False), encoding="utf-8")

    code, out, err = run_ev(config, state_dir, "add", "--file", str(c1_file), "--by", "creator")
    assert code == 0, err
    cid, h0 = out.strip().split("\t")
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    created_before = store.claim(cid)["created"]
    # 签 AI + 作者确认
    store.append([
        {"claim": cid, "kind": "ai", "model": "m1", "verdict": "support", "reason": "ok", "hash": h0},
        {"claim": cid, "kind": "author", "verdict": "confirm", "hash": h0},
    ])
    assert ev.summarize(store.claim(cid), store.attestations())["status"] == "verified"

    # 1. 带 id 但缺 hash -> 拒绝
    upd_file = tmp_path / "upd.json"
    upd_data = {
        "id": cid, "type": "other", "doc": "main",
        "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
        "statement": "初版陈述",
        "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:tab-ood"}],
    }
    upd_file.write_text(json.dumps(upd_data, ensure_ascii=False), encoding="utf-8")
    code, _, err = run_ev(config, state_dir, "add", "--file", str(upd_file), "--by", "editor")
    assert code == 2 and "需要当前哈希" in err

    # 2. 带错误 --hash -> 拒绝
    code, _, err = run_ev(config, state_dir, "add", "--file", str(upd_file), "--hash", "0" * 64, "--by", "editor")
    assert code == 2 and "哈希不符" in err

    # 3. 带正确 --hash 只改不进哈希的字段（如 notes）-> 成功，保留 created，签名仍有效
    upd_data["notes"] = "补充说明"
    upd_file.write_text(json.dumps(upd_data, ensure_ascii=False), encoding="utf-8")
    code, out, err = run_ev(config, state_dir, "add", "--file", str(upd_file), "--hash", h0, "--by", "editor")
    assert code == 0, err
    assert store.claim(cid)["created"] == created_before
    assert store.claim(cid)["updated"]["by"] == "editor"
    assert "hash" not in store.claim(cid)
    assert ev.summarize(store.claim(cid), store.attestations())["status"] == "verified"

    # 4. 批量 import：一条新主张 + 一条带 id 但错误 hash 的更新 -> 整批拒绝，新主张也不写入
    bad_batch = tmp_path / "bad_batch.json"
    bad_batch.write_text(json.dumps([
        {"type": "other", "doc": "main", "anchor": {"para": "intro-01", "quote": {"zh": "审阅者把中文稿与英文稿并排阅读。"}}, "evidence": []},
        {**upd_data, "hash": "1" * 64, "statement": "改了陈述"},
    ], ensure_ascii=False), encoding="utf-8")
    code, _, err = run_ev(config, state_dir, "import", "--file", str(bad_batch), "--by", "editor")
    assert code == 2 and "哈希不符" in err
    assert len(store.claims()[0]) == 1

    # 5. 批量 import：条目写正确 "hash" 改 statement -> 成功，且因内容哈希变化旧签名自动失效（stale）
    good_batch = tmp_path / "good_batch.json"
    good_batch.write_text(json.dumps([
        {"type": "other", "doc": "main", "anchor": {"para": "intro-01", "quote": {"zh": "审阅者把中文稿与英文稿并排阅读。"}}, "evidence": []},
        {**upd_data, "hash": h0, "statement": "改后陈述"},
    ], ensure_ascii=False), encoding="utf-8")
    code, out, err = run_ev(config, state_dir, "import", "--file", str(good_batch), "--by", "editor")
    assert code == 0, err
    assert len(store.claims()[0]) == 2
    assert store.claim(cid)["statement"] == "改后陈述"
    assert ev.summarize(store.claim(cid), store.attestations())["status"] == "stale"


def test_retract_soft_delete_hides_and_excludes_from_orphans(demo_cfg, tmp_path):
    """项 6：evidence retract 软删除，保留文件与历史，list/check/网页默认隐藏，--status retracted 可查，xref-orphans 不计。"""
    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    (cid,) = store.save_claims([
        {"type": "other", "doc": "main", "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}},
         "evidence": [{"kind": "xref", "doc": "supp", "label": "supp:tab-ood"}]},
    ])
    h = ev.content_hash(store.claim(cid))
    store.append([{"claim": cid, "kind": "ai", "model": "m1", "verdict": "support", "reason": "ok", "hash": h}])

    # 撤回前 supp:tab-ood 已被 xref 指向，不在 orphans
    code, out, _ = run_ev(config, state_dir, "xref-orphans", "--doc", "supp", "--json")
    assert code == 0 and "supp:tab-ood" not in [o["label"] for o in json.loads(out)["orphans"]]

    # 哈希不符 / 缺参数被拒
    code, _, err = run_ev(config, state_dir, "retract", "--claim", cid, "--hash", "0" * 64, "--reason", "替换", "--by", "tester")
    assert code == 2 and "哈希不符" in err
    code, _, err = run_ev(config, state_dir, "retract", "--claim", cid, "--hash", h, "--by", "tester")
    assert code == 2 and "retract 需要" in err

    # 正常撤回
    code, out, err = run_ev(config, state_dir, "retract", "--claim", cid, "--hash", h, "--reason", "改由新条替代", "--by", "tester")
    assert code == 0, err
    assert cid in out and "retracted" in out

    # 文件与历史保留，记录 retracted 元数据
    saved = store.claim(cid)
    assert saved["retracted"]["reason"] == "改由新条替代" and saved["retracted"]["by"] == "tester" and saved["retracted"]["at"]
    assert len(store.attestations()) == 1

    # 不可再次撤回、不可追加签名、不可带 id 更新
    code, _, err = run_ev(config, state_dir, "retract", "--claim", cid, "--hash", h, "--reason", "再撤", "--by", "tester")
    assert code == 2 and "已撤回" in err
    with pytest.raises(ev.EvidenceError, match="已撤回"):
        store.append([{"claim": cid, "kind": "author", "verdict": "confirm", "hash": h}])

    # list 默认隐藏，--status retracted 可查，show 可查
    code, out, _ = run_ev(config, state_dir, "list", "--json")
    assert code == 0 and json.loads(out)["matched"] == 0
    code, out, _ = run_ev(config, state_dir, "list", "--status", "retracted", "--para", "intro-05", "--json")
    assert code == 0
    listed = json.loads(out)
    assert listed["matched"] == 1 and listed["claims"][0]["id"] == cid and listed["claims"][0]["status"] == "retracted"
    code, out, _ = run_ev(config, state_dir, "show", "--claim", cid)
    assert code == 0 and json.loads(out)["retracted"]["reason"] == "改由新条替代"

    # check 默认跳过；指定 --claim 报错
    code, out, _ = run_ev(config, state_dir, "check")
    assert code == 0 and "共 0 条" in out
    code, _, err = run_ev(config, state_dir, "check", "--claim", cid)
    assert code == 2 and "已撤回" in err

    # 网页接口默认隐藏
    app = create_app(demo_cfg, "demo", state_dir, plugin_table={"enable": ["evidence", "evidence-ui"]})
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.get("/api/papers/demo/evidence?doc=main").json()["claims"] == []

    # xref-orphans 不计已撤回主张：supp:tab-ood 重新回到 orphans
    code, out, _ = run_ev(config, state_dir, "xref-orphans", "--doc", "supp", "--json")
    assert code == 0 and "supp:tab-ood" in [o["label"] for o in json.loads(out)["orphans"]]

    # MCP 同步可用
    box = mcp.Toolbox(config, state_dir=state_dir)
    info = box.help("evidence", "retract")
    assert info["parameters"]["required"] == ["paper", "claim", "hash", "reason", "by"]


def test_import_preflight_warnings_use_item_doc_and_summarize_in_stdout(demo_cfg, tmp_path):
    """项 3：import 预检警告按条目自己的 doc 判定（无视命令行 --doc），不阻止写入，并在最终输出里汇总列出。"""
    paper, config = setup_dual_doc(demo_cfg, tmp_path)
    state_dir = tmp_path / "state"
    batch = tmp_path / "mixed.json"
    batch.write_text(json.dumps([
        # main 合法且引文匹配：无警告
        {"type": "other", "doc": "main", "anchor": {"para": "intro-05", "quote": {"zh": "分布外工况保持最低误差"}}, "evidence": []},
        # supp 合法且引文匹配 supp/s-p1：即便命令行传 --doc main，也不应误报警告
        {"type": "other", "doc": "supp", "anchor": {"para": "s-p1", "quote": {"zh": "本节给出分布外故障工况下的详细对照。"}}, "evidence": []},
        # supp 段落存在但引文不匹配（普通文字）：汇总警告，仍写入
        {"type": "other", "doc": "supp", "anchor": {"para": "s-p2", "quote": {"zh": "不存在的文字"}}, "evidence": []},
        # main 段落存在但引文含未覆盖 TeX 宏：汇总 TeX 提示警告，仍写入
        {"type": "other", "doc": "main", "anchor": {"para": "intro-01", "quote": {"zh": r"审阅者\underline{未覆盖}"}}, "evidence": []},
    ], ensure_ascii=False), encoding="utf-8")

    code, out, err = run_ev(config, state_dir, "import", "--doc", "main", "--file", str(batch), "--by", "tester")
    assert code == 0
    store = ev.EvidenceStore(paper.dir, paper_id="demo")
    assert len(store.claims()[0]) == 4  # 警告不阻止写入
    # stdout 汇总列出 2 条警告（不含 c0001 和 c0002）
    assert "警告（2 条）：" in out
    assert "c0001" in out.split("警告（2 条）：")[0] and "c0001" not in out.split("警告（2 条）：")[1]
    assert "c0002" in out.split("警告（2 条）：")[0] and "c0002" not in out.split("警告（2 条）：")[1]
    warn_part = out.split("警告（2 条）：")[1]
    assert "c0003 (supp/s-p2 zh)" in warn_part and "文字里找不到引文" in warn_part
    assert "c0004 (main/intro-01 zh)" in warn_part and "引文似为 TeX 源码，请按 `evidence para` 显示的文字写" in warn_part
    assert "警告：" in err
