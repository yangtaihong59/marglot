"""插件 skeleton：中文切句、段指纹、extract / check / show 与 HTTP 接口（用临时小稿件）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from collections import Counter
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from marglot import config as configmod
from marglot import mcp
from marglot.cli import main
from marglot.ext.skeleton import blind, reading, story
from marglot.ext.skeleton import skeleton as sk
from marglot.ext.skeleton.churn import churn
from marglot.ext.skeleton.source import Para, Section, fingerprint, merges, parse, split_sentences
from marglot.server import create_app
from marglot.store import Store

MAIN = r"""\documentclass{article}
\begin{document}
%%¶ abs-00
\title{题目}
\begin{abstract}
%%¶ abs-01
摘要第一句。摘要第二句。
\end{abstract}

\input{sections/intro}
\input{macros}
\end{document}
"""
INTRO = r"""\section{引言}
\label{sec:intro}

%%¶ intro-01
样本需要编号。它的代价是 $O(n^3)$。

%%¶ intro-02
% 这行注释不计。
我们提出新方法；它更快！见\ref{sec:intro}。
\label{eq:x}

\subsection{贡献}
%%¶ intro-03
贡献一。

%%¶ fig-01
\begin{figure}[!t]
\caption{图。说明。}
\end{figure}

\section{结果}
\label{sec:res}
%%¶ res-01
\subsection{细节}
\label{sec:res-detail}
结果一。

%%¶ res-02
\subsubsection{小节}
小节结果。
"""


def write_paper(root):
    zh = root / "2026-x" / "manuscript-ieee" / "zh"
    (zh / "sections").mkdir(parents=True)
    (zh / "main.tex").write_text(MAIN, encoding="utf-8")
    (zh / "sections" / "intro.tex").write_text(INTRO, encoding="utf-8")
    (zh / "macros.tex").write_text(r"\newcommand{\x}{x}" + "\n", encoding="utf-8")
    config = root / "config.toml"
    config.write_text(f'repo = "{root}"\n[[papers]]\nid = "x"\ndir = "2026-x"\nmanuscript = "manuscript-ieee"\n',
                      encoding="utf-8")
    return config, zh.parent


@pytest.fixture
def paper(tmp_path):
    return write_paper(tmp_path)


def run(capsys, *argv) -> tuple[int, str]:
    code = main(list(argv))
    return code, capsys.readouterr().out


# ---------------------------------------------------------------------------- 切句与指纹

def test_split_sentences_basic():
    assert split_sentences("甲。乙！丙？丁；戊") == ["甲。", "乙！", "丙？", "丁；", "戊"]


def test_split_sentences_closers_and_protected_spans():
    text = "他说“好。”然后$a。b$继续\\cite{x。y}，取 3.5 m，如 e.g. 例子。\\textbf{局限。}本文完。"
    assert split_sentences(text) == ["他说“好。”", "然后$a。b$继续\\cite{x。y}，取 3.5 m，如 e.g. 例子。", "\\textbf{局限。}本文完。"]


def test_split_sentences_skips_comments_labels_and_display_math():
    body = "% 注释。不算\n第一句\\label{eq:a}。\n\\begin{equation}x。y\\end{equation}第二句。（括号）\n"
    assert split_sentences(body) == ["第一句。", "\\begin{equation}x。y\\end{equation}第二句。", "（括号）"]


def test_fingerprint_ignores_whitespace_and_comments():
    assert fingerprint("  甲  乙\n% 注释\n丙 ") == fingerprint("甲 乙 丙")
    assert fingerprint("甲") != fingerprint("乙")
    assert len(fingerprint("甲")) == 8


# ---------------------------------------------------------------------------- 节与段

def test_parse_sections_and_paragraphs(paper):
    _, ms = paper
    secs = parse(ms / "zh" / "main.tex")
    assert [(s.ref, s.level, [p.id for p in s.paras]) for s in secs] == [
        ("front", 0, ["abs-00", "abs-01"]), ("sec:intro", 1, ["intro-01", "intro-02"]), ("贡献", 2, ["intro-03", "fig-01"]),
        ("sec:res", 1, []), ("sec:res-detail", 2, ["res-01"]), ("小节", 3, ["res-02"])]  # 编号行在节标题前：段归入该节
    p2 = secs[1].paras[1]
    assert p2.file == "sections/intro.tex" and p2.sentences() == ["我们提出新方法；", "它更快！", "见\\ref{sec:intro}。"]
    assert secs[4].paras[0].sentences() == ["结果一。"]
    assert secs[5].paras[0].sentences() == ["小节结果。"] and "\\end{document}" not in secs[5].paras[0].body  # 无 label 的标题后一行不丢
    assert [p.is_float for p in secs[2].paras] == [False, True]
    assert secs[0].paras[1].sentences() == ["摘要第一句。", "摘要第二句。"]  # \end{abstract} 等环境行不成句


def test_split_sentences_strips_environment_lines():
    body = "甲。\n\\begin{itemize}[nosep]\n\\item 乙。\n\\end{itemize}\n\\begin{equation}\nx。\n\\end{equation}\n丙。"
    assert split_sentences(body) == ["甲。", "\\item 乙。", "\\begin{equation} x。 \\end{equation} 丙。"]


# ---------------------------------------------------------------------------- 命令行

def test_extract_full_and_section(paper, capsys):
    config, _ = paper
    code, out = run(capsys, "skeleton", "extract", "--config", str(config), "--paper", "x")
    data = yaml.safe_load(out)
    assert code == 0 and data["schema"] == sk.SCHEMA and data["doc"] == "main"
    assert [(s["ref"], s["level"]) for s in data["sections"]] == [
        ("front", "section"), ("sec:intro", "section"), ("贡献", "subsection"), ("sec:res", "section"),
        ("sec:res-detail", "subsection"), ("小节", "subsubsection")]
    assert [p["id"] for p in data["sections"][2]["paras"]] == ["intro-03"]  # 图表块不出
    assert "sentences" not in data["sections"][1]["paras"][0]
    code, out = run(capsys, "skeleton", "extract", "--config", str(config), "--paper", "x", "--section", "sec:intro", "--sentences")
    data = yaml.safe_load(out)
    (sec,) = data["sections"]
    sents = sec["paras"][1]["sentences"]
    assert sec["paras"][1]["sentences_sha"] == sec["paras"][1]["sha"]
    assert [s["hint"] for s in sents] == ["我们提出新方法；", "它更快！", "见\\ref{sec:intro}。"]
    assert "rel" not in sents[0] and sents[1]["rel"] == ""
    for pid in ("intro-03", "fig-01"):
        code, out = run(capsys, "skeleton", "extract", "--config", str(config), "--paper", "x",
                        "--section", "sec:intro", "--para", pid)
        assert code == 2 and not out


def filled(ms) -> dict:
    secs = parse(ms / "zh" / "main.tex")
    sha = {p.id: p.sha for s in secs for p in s.paras}
    return {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "新方法更快", "questions": {"Q1": "计算量", "Q2": "泛化"},
        "sections": [
            {"ref": "front", "title": "前置", "level": "section", "summary": True, "question": "全文讲什么", "answer": "更快",
             "paras": [{"id": "abs-00", "zh": sha["abs-00"], "role": "元信息"},   # 元信息不要求 claim
                       {"id": "abs-01", "zh": sha["abs-01"], "role": "总结", "claim": "摘要", "cites": ["r1"]}]},
            {"ref": "sec:intro", "title": "引言", "level": "section", "question": "为什么", "answer": "因为慢",
             "paras": [
                 {"id": "intro-01", "zh": sha["intro-01"], "role": "动机", "claim": "代价高", "home": "cost"},
                 {"id": "intro-02", "zh": sha["intro-02"], "role": "方法", "claim": "新方法", "cites": ["cost"],
                  "sentences_zh": sha["intro-02"], "sentences": [{"role": "主张", "gist": "提出"},
                                {"role": "证据", "rel": "因此", "gist": "更快", "answers": ["Q1"], "cites": ["r1"]},
                                {"role": "过渡", "rel": "展开", "gist": "见引言"}]},
             ]},
            {"ref": "贡献", "title": "贡献", "level": "subsection", "question": "贡献", "answer": "一条",
             "paras": [{"id": "intro-03", "zh": sha["intro-03"], "role": "路标", "claim": "贡献一",
                        "sentences_zh": sha["intro-03"], "sentences": [{"role": "过渡", "gist": "贡献一"}]}]},   # 路标段不要求主张句
            {"ref": "sec:res", "title": "结果", "level": "section", "paras": []},   # 只含子节：不要求 question
            {"ref": "sec:res-detail", "title": "细节", "level": "subsection", "answers": ["Q1"], "question": "细节", "answer": "一条",
             "paras": [{"id": "res-01", "zh": sha["res-01"], "role": "结果", "claim": "结果一很快", "home": "r1",
                        "answers": ["Q1"]}]},   # 入口节首段标 answers：不报 question_lead
            {"ref": "小节", "title": "小节", "level": "subsubsection", "question": "小节", "answer": "一条",
             "paras": [{"id": "res-02", "zh": sha["res-02"], "role": "结果", "claim": "小节结果", "home": "r2",
                        "answers": ["Q1", "Q2"], "cites": ["r1"]}]},
        ],
    }


def codes(skel, ms) -> set[tuple[str, str]]:
    return {(i["level"], i["code"]) for i in sk.check(skel, parse(ms / "zh" / "main.tex"))}


def test_check_clean(paper):
    _, ms = paper
    assert sk.check(filled(ms), parse(ms / "zh" / "main.tex")) == []


def test_many_points(paper):
    _, ms = paper
    skel = filled(ms)
    first, second = skel["sections"][1]["paras"]
    first["points"] = ["背景", "代价", "来源"]
    second["points"] = ["方法", "结果"]
    issues = sk.check(skel, parse(ms / "zh" / "main.tex"))
    assert [i for i in issues if i["code"] == "many_points"] == [
        {"level": "info", "code": "many_points", "para": "intro-01",
         "message": "段内 3 个要点：建议拆段，或从要点出发整段重写"}]


def test_merges_in_source_order(paper):
    config, ms = paper
    zh = ms / "zh"
    (zh / "main.tex").write_text(MAIN.replace(r"\input{sections/intro}", r"""% [2026-12-01 删除编号，不复用] old-01（并入 intro-02）
\input{sections/intro}
% [2026-12-08 删除编号，不复用] old-04（并入 intro-02）
"""), encoding="utf-8")
    (zh / "macros.tex").write_text(r"\input{deletions}" + "\n", encoding="utf-8")
    (zh / "deletions.tex").write_text(textwrap.dedent("""\
        % [2026-12-04 删除编号，不复用] old-02（佐证（含推导）并入 intro-02；细节并入 res-01；标题移入 intro-03）
        % [2026-12-04 删除编号，不复用] old-01 (再次并入 intro-02)
        % [2026-12-04 删除编号，不复用] old-03 （移入 intro-02）并入 intro-01（括号外的文字）
        """), encoding="utf-8")
    doc = configmod.load(config).paper("x").doc("main")
    assert merges(doc) == {"intro-02": ["old-01", "old-04", "old-02"], "res-01": ["old-02"]}


def test_merge_signal_in_check_trace_zoom_and_pack(paper, capsys):
    config, ms = paper
    source = ms / "zh" / "sections" / "intro.tex"
    source.write_text(INTRO + textwrap.dedent("""\
        % [2026-12-04 删除编号，不复用] old-01（并入 intro-02；旁证并入 gone-01）
        % [2026-12-05 删除编号，不复用] old-02（并入 intro-02）
        """), encoding="utf-8")
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(filled(ms), allow_unicode=True), encoding="utf-8")
    common = ("--config", str(config), "--paper", "x")
    code, out = run(capsys, "skeleton", "check", "--para", "intro-02", *common, "--json")
    assert code == 0
    assert [i for i in json.loads(out)["issues"] if i["code"] == "merged_para"] == [
        {"level": "info", "code": "merged_para", "para": "intro-02",
         "message": "本段并入过 old-01、old-02：改它时从骨架要点出发整段重写，不在原句上加限定语"}]
    note = "- 并入过：old-01、old-02（整段重写，不局部修补）"
    for action, opts in [("trace", ("--para", "intro-02")),
                         ("zoom", ("--level", "2", "--block", "intro-02")),
                         ("zoom", ("--level", "3", "--block", "intro-02"))]:
        code, out = run(capsys, "skeleton", action, *common, *opts)
        assert code == 0 and out.splitlines().count(note) == 1
    code, out = run(capsys, "skeleton", "blind-pack", *common, "--reread")
    assert code == 0 and "### §1 引言" in out and "[intro-01]" in out and "[intro-02]" in out
    assert "[res-01]" not in out and "old-01" not in out
    assert not configmod.load(config).paper("x").state_dir().exists()


def test_zoom_leads(paper, capsys):
    config, ms = paper
    source = ms / "zh" / "sections" / "intro.tex"
    source.write_text(INTRO.replace("样本需要编号", r"样本\emph{需要编号}").replace(
        r"\subsection{贡献}", r"""%%¶ meta-01
元信息不列。
%%¶ fig-02
\begin{table}
\caption{图表不列。}
\end{table}
\subsection{贡献}"""), encoding="utf-8")
    skel = filled(ms)
    intro = skel["sections"][1]["paras"]
    intro.reverse()  # 段首链按源码排序
    intro.append({"id": "meta-01", "role": "元信息"})
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    args = ("skeleton", "zoom", "--config", str(config), "--paper", "x", "--block", "sec:intro", "--leads")
    code, out = run(capsys, *args, "--level", "1")
    assert code == 0 and out == textwrap.dedent("""\
        # 引言（sec:intro）
        - 问：为什么

        〔intro-01〕样本需要编号。
        〔intro-02〕我们提出新方法；

        只读上面各段首句，能否串成本节的论证？串不起来的段缺主题句。
        """)
    code = main([*args, "--level", "2"])
    assert code == 2 and "--leads 只用于 --level 1" in capsys.readouterr().err


@pytest.mark.parametrize("use_snapshot", [True, False])
def test_churn_check_and_reread_pack(paper, capsys, tmp_path, use_snapshot):
    config, ms = paper

    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()

    def commit(message):
        git("add", "2026-x")
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", message)
        return git("rev-parse", "HEAD")

    src = ms / "zh" / "sections" / "intro.tex"
    src.write_text(INTRO.replace("结果一。", "原结果。旧解释。"), encoding="utf-8")
    git("init", "-q")
    first = commit("第一轮")
    src.write_text(src.read_text(encoding="utf-8").replace(
        r"我们提出新方法；它更快！见\ref{sec:intro}。", "新首句。新证据。新结论。").replace(
        "原结果。旧解释。", "更新的结果。更新的解释。"), encoding="utf-8")
    latest = commit("第二轮")
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(filled(ms), allow_unicode=True), encoding="utf-8")

    state = tmp_path / "state"
    cfg = configmod.load(config)
    p = cfg.paper("x")
    doc = p.doc("main")
    store = Store(p.state_dir(state) / "annotations.sqlite", p.name)
    store.create(para_id="intro-02", lang="zh", category="内容", text="第一轮")
    store.submit_round(commit=latest if use_snapshot else first, snapshot=first if use_snapshot else None)
    store.create(para_id="intro-02", lang="zh", category="内容", text="第二轮")
    assert churn(doc, cfg.repo, store.rounds()) == {}
    store.submit_round(commit=latest)
    rounds = store.rounds()
    assert churn(doc, cfg.repo, rounds) == {"intro-02": 3}
    assert churn(doc, cfg.repo, [{**rounds[0], "snapshot_sha": "0" * 40}, *rounds[1:]]) == {}

    common = ("--config", str(config), "--paper", "x", "--state-dir", str(state))
    code, out = run(capsys, "skeleton", "check", "--para", "intro-02", *common, "--json")
    assert code == 0
    expected = [i for i in json.loads(out)["issues"] if i["code"] == "reread"]
    assert expected == [{"level": "info", "code": "reread", "para": "intro-02",
                         "message": "近两轮改了 3 句：改完后列入盲读重读（skeleton blind-pack --reread）"}]
    with TestClient(create_app(cfg, "x", state), base_url="http://127.0.0.1") as client:
        assert [i for i in client.get("/api/papers/x/skeleton").json()["issues"] if i["code"] == "reread"] == expected
    out_dir = tmp_path / "reread"
    code, _ = run(capsys, "skeleton", "blind-pack", *common, "--reread", "--out", str(out_dir))
    assert code == 0
    (pack,) = out_dir.iterdir()
    assert pack.name == "01-1.md"
    text = pack.read_text(encoding="utf-8")
    assert "[intro-01]" in text and "[intro-02]" in text and "[res-01]" not in text
    code, out = run(capsys, "skeleton", "blind-pack", *common, "--reread", "--section", "sec:res")
    assert code == 0 and out == "没有需要重读的段\n"


def test_section_ref_drift_check_and_payload(paper, capsys, tmp_path):
    config, ms = paper
    skel = filled(ms)
    path = ms / "zh" / "sections" / "intro.tex"
    source = INTRO.replace(r"\label{sec:res-detail}", r"\label{sec:new-detail}")
    path.write_text(source, encoding="utf-8")
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    drift = {"level": "info", "code": "section_ref_drift", "para": "res-01",
             "message": "骨架节「sec:res-detail」，正文节「sec:new-detail」，请核对定位"}
    expected = [{"level": "warn", "code": "story_missing", "message": "未写 story.md"}, drift]
    status, out = run(capsys, "skeleton", "check", "--para", "res-01", "--config", str(config), "--paper", "x", "--json")
    assert status == 0 and json.loads(out)["issues"] == [drift]
    app = create_app(configmod.load(config), "x", tmp_path / "state")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        payload = client.get("/api/papers/x/skeleton").raise_for_status().json()
    assert payload["issues"] == expected
    assert payload["paras"]["res-01"] == {"status": "info", "issues": [drift]}
    assert any(item["code"] == "section_ref_drift" for item in payload["views"]["issues"])

    path.write_text(source.replace("结果一。", "结果一改变了。"), encoding="utf-8")
    sections = parse(ms / "zh" / "main.tex")
    assert [i["code"] for i in sk.check(skel, sections)] == ["stale", "section_ref_drift"]
    reader = {"sections": [{"sec": "2.1", "takes": "返回计算量问题"}]}
    assert blind.compare(skel, sections, reader)["sections"][0]["question"] == ""
    skel["sections"][4]["ref"] = "sec:new-detail"
    compared = blind.compare(skel, sections, reader)["sections"][0]
    assert (compared["question"], compared["answer"]) == ("细节", "一条")
    assert [i["code"] for i in sk.check(skel, sections)] == ["stale"]


def test_section_ref_drift_pairs_and_exclusions(paper):
    _, ms = paper
    skel = filled(ms)
    sections = parse(ms / "zh" / "main.tex")
    front, intro, contribution, _, detail, _ = sections
    intro.ref = "sec:new-intro"
    # 两段移到同一节只报一次，移到另一节另报。
    skel["sections"][1]["paras"] += skel["sections"][2].pop("paras")
    assert [i["para"] for i in sk.check(skel, sections) if i["code"] == "section_ref_drift"] == ["intro-01", "intro-03"]

    intro.ref, intro.title = "sec:intro", "引言新标题"
    contribution.ref = "sec:new-contribution"
    paras = skel["sections"][1]["paras"]
    paras[2]["planned"] = True
    paras.extend([{"id": "fig-01", "role": "结果", "claim": "配图"},
                  {"id": "missing", "role": "结果", "claim": "已删除"}])
    detail.paras += [intro.paras[0], front.paras.pop(0)]  # 重号、移入正文章节的元信息
    paras.extend(skel["sections"][0].pop("paras"))  # 元信息和正文 front 段均豁免
    issues = sk.check(skel, sections)
    assert not any(i["code"] == "section_ref_drift" for i in issues)
    assert any(i["code"] == "unknown_para" and i["para"] == "missing" for i in issues)


def test_check_figure_block_optional(paper):
    _, ms = paper
    skel = filled(ms)
    sha = {p.id: p.sha for s in parse(ms / "zh" / "main.tex") for p in s.paras}
    skel["sections"][2]["paras"].append({"id": "fig-01", "zh": sha["fig-01"], "role": "图表"})  # 写了也不要求 claim
    assert codes(skel, ms) == set()
    skel["sections"][3]["paras"] = [{"id": "fig-01", "zh": sha["fig-01"], "role": "图表"}]  # 只有图表块的节也不要求 question
    skel["sections"][2]["paras"].pop()
    assert codes(skel, ms) == set()
    skel["sections"][3]["paras"][0]["role"] = "结果"   # 不标“图表”就照常要求 claim
    assert codes(skel, ms) == {("error", "missing_claim"), ("warn", "missing_question")}


def test_check_reports_each_problem(paper):
    _, ms = paper
    skel = filled(ms)
    intro = skel["sections"][1]
    intro["question"] = ""
    intro["level"] = "chapter"     # 未知 level
    intro["answers"] = ["Q7"]      # 节服务的问题不存在
    p1, p2 = intro["paras"]
    p1.update(role="随便", claim="", zh="00000000")
    s = p2["sentences"]
    s[0]["role"] = "证据"           # 没有主张句
    s[1]["rel"] = "于是"            # 未知 rel
    s[1]["answers"] = ["Q9"]
    del s[1]["cites"]
    del s[2]["rel"]                 # 非首句缺 rel
    s.append({"role": "怪", "rel": "展开", "gist": "多出一句"})   # 未知 role + 句数不一致
    p2["home"] = "cost"             # 主场重复
    s[0]["cites"] = ["nowhere"]     # 句子级悬空引用
    skel["sections"][2]["paras"] = [{"id": "gone-01", "zh": "x", "role": "总结", "claim": "不存在"}]
    assert codes(skel, ms) == {
        ("warn", "missing_question"), ("error", "unknown_role"), ("error", "missing_claim"), ("warn", "stale"),
        ("warn", "no_claim_sentence"), ("error", "unknown_rel"), ("error", "unknown_question"), ("warn", "missing_rel"),
        ("warn", "sentence_count"), ("error", "duplicate_home"), ("error", "dangling_cite"), ("error", "unknown_para"),
        ("error", "unknown_level"), ("info", "uncovered"), ("info", "list_only"),  # 4 句只有展开（于是不算推理）
    }   # 引言改服务 Q7 但没写 takes_from 问题编号：不是“这一问”的入口节，不报 question_lead
    status = sk.para_status(sk.check(skel, parse(ms / "zh" / "main.tex")))
    assert status["intro-01"]["status"] == "error" and status["intro-03"]["status"] == "info"


def test_check_summary_only(paper):
    _, ms = paper
    skel = filled(ms)
    skel["sections"][0]["paras"][1]["home"] = "fast"           # 主场在总结性节（front）

    def only_summary():
        return [i for i in sk.check(skel, parse(ms / "zh" / "main.tex")) if i["code"] == "summary_only"]

    assert only_summary() == [{"level": "warn", "code": "summary_only", "para": "abs-01", "home": "fast",
                               "message": "主张 “fast” 只在摘要/引言/结论出现，正文没有对应段"}]
    skel["sections"][1]["summary"] = True
    skel["sections"][1]["paras"][1]["cites"] = ["cost", "fast"]   # 只在另一个总结性节引用：仍报（cost 也变成只在引言）
    assert {i["home"] for i in only_summary()} == {"fast", "cost"}
    skel["sections"][4]["paras"][0]["cites"] = ["fast"]           # 正文节引用：不报
    assert {i["home"] for i in only_summary()} == {"cost"}


def test_check_question_mismatch(paper):
    _, ms = paper
    skel = filled(ms)
    sent = skel["sections"][1]["paras"][1]["sentences"][1]
    sent["answers"] = ["Q2"]       # 引 r1（主场所在节服务 Q1）却标 Q2
    (it,) = [i for i in sk.check(skel, parse(ms / "zh" / "main.tex")) if i["code"] == "question_mismatch"]
    assert it["para"] == "intro-02" and it["sentence"] == 2 and it["home"] == "r1"
    assert it["message"] == "问题归属不一致：第 2 句标 Q2，所引主场 res-01：结果一很快（结果 › 细节）所在节服务 Q1"
    sent["answers"] = ["Q1", "Q2"]  # 有交集：不报
    assert ("warn", "question_mismatch") not in codes(skel, ms)
    sent["cites"] = ["r2"]          # r2 的主场在子节，继承祖先节的 Q1；段自身标的 Q2 不算节的问题
    sent["answers"] = ["Q2"]
    assert ("warn", "question_mismatch") in codes(skel, ms)
    skel["sections"][4]["answers"] = []   # 主场所在节没有标问题：不比较
    assert ("warn", "question_mismatch") not in codes(skel, ms)


def test_check_hints(paper):
    """承接字段选填；疑点提示都是 info，没填不报。"""
    _, ms = paper
    skel = filled(ms)
    p2 = skel["sections"][1]["paras"][1]

    def hints() -> dict[str, list]:
        out: dict[str, list] = {}
        for i in sk.check(skel, parse(ms / "zh" / "main.tex")):
            if i["code"] in ("list_only", "unframed_parallel", "takes_gives"):
                assert i["level"] == "info"
                out.setdefault(i["code"], []).append((i.get("sentence"), i["message"]))
        return out

    assert hints() == {}
    p2["sentences"] = [{"role": "证据", "gist": "a"}, {"role": "证据", "rel": "并列", "gist": "b"},
                       {"role": "证据", "rel": "并列", "gist": "c"}]
    assert hints() == {"unframed_parallel": [(1, "第 1–3 句并列 3 项，前面没有框架或主张句：可能缺一句点明这些并列项是什么")]}
    p2["sentences"].insert(0, {"role": "框架", "gist": "三件事"})    # 前面有框架句：不提示并列；4 句只有展开/并列：提示罗列
    p2["sentences"][1]["rel"] = "展开"
    assert hints() == {"list_only": [(None, "这段可能只有罗列、没有推理：4 句的句间关系只有展开/并列，没有因此、因为、对比、让步、递进")]}
    p2["sentences"][3]["rel"] = "递进"
    assert hints() == {}
    p2.update({"from": "转折", "link": "代价高", "supports": "因为慢"})   # 段承接字段：只查 from 的词表
    assert codes(skel, ms) == {("warn", "no_claim_sentence"), ("warn", "sentence_count")}
    p2["from"] = "顺便"
    assert ("error", "unknown_rel") in codes(skel, ms)
    del p2["from"]

    skel["sections"][5]["takes"] = "结果一"   # 小节是“细节”的第一个子节、细节是“结果”的第一个子节：没有上一节可比
    skel["sections"][4]["takes"] = "结果一"
    assert hints() == {}
    skel["sections"][3]["takes"] = "为什么慢"  # “结果”的上一节是“引言”（“贡献”是引言的子节）
    assert hints() == {"takes_gives": [(None, "本节写了接过“为什么慢”，来源 引言 没写 gives：可能承接没交代，请对照两者")]}
    skel["sections"][1]["gives"] = "慢的原因"
    assert hints() == {"takes_gives": [(None, "承接可能对不上：本节接过“为什么慢”，来源交出：引言“慢的原因”，请对照两者文字")]}
    skel["sections"][1]["gives"] = "讲清为什么慢"  # 互相包含：不提示
    assert hints() == {}


def test_home_list(paper):
    _, ms = paper
    skel = filled(ms)
    skel["sections"][1]["paras"][0]["home"] = ["cost", "slow"]   # 一段多个主张
    skel["sections"][4]["paras"][0]["cites"] = ["slow"]
    assert codes(skel, ms) == set()
    v = sk.views(skel)
    assert v["labels"]["slow"] == "主场 intro-01：代价高"
    assert "⌂cost,slow" in sk.show(skel, section="sec:intro")
    skel["sections"][4]["paras"][0]["home"] = ["r1", "slow"]
    assert ("error", "duplicate_home") in codes(skel, ms)


def test_show_links(paper):
    _, ms = paper
    skel = filled(ms)
    intro = skel["sections"][1]
    intro.update(takes="摘要的主旨", gives="代价")
    intro["paras"][1].update({"from": "递进", "link": "代价", "supports": "因为慢"})
    intro["paras"][1]["sentences"][1]["link"] = "提出"
    out = sk.show(skel, para="intro-02")
    assert "- 答：因为慢\n- 接：摘要的主旨\n- 交：代价\n" in out
    assert "（intro-02） →主场 intro-01：代价高 〈承上：递进；接：代价；支撑：因为慢〉" in out
    assert "- [证据|因此] 更快 (Q1) →主场 res-01：结果一很快 〈接：提出〉" in out


def test_views(paper):
    _, ms = paper
    v = sk.views(filled(ms))
    assert v["labels"] == {"cost": "主场 intro-01：代价高", "r1": "主场 res-01：结果一很快", "r2": "主场 res-02：小节结果"}
    claims = {c["key"]: c for c in v["claims"]}
    assert [(r["para"], r["sentence"]) for r in claims["r1"]["refs"]] == [("abs-01", None), ("intro-02", 2), ("res-02", None)]
    assert claims["r2"]["homes"][0]["path"] == "结果 › 细节 › 小节" and claims["r2"]["refs"] == []
    q1, q2 = v["by_question"]
    assert [s["ref"] for s in q1["sections"]] == ["sec:res-detail"] and q1["sections"][0]["para"] == "res-01"
    assert [r["para"] for r in q1["homes"]] == ["res-01", "res-02"]       # 继承节的 Q1
    assert [(r["para"], r["sentence"]) for r in q1["refs"]] == [("intro-02", 2)]
    assert [r["para"] for r in q2["homes"]] == ["res-02"] and q2["refs"] == [] and q2["sections"] == []


def test_check_and_show_commands(paper, capsys):
    config, ms = paper
    code, out = run(capsys, "skeleton", "check", "--config", str(config), "--paper", "x")
    assert code == 2  # 没有骨架文件
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(filled(ms), allow_unicode=True), encoding="utf-8")
    code, out = run(capsys, "skeleton", "check", "--config", str(config), "--paper", "x", "--json")
    assert code == 0 and [i["code"] for i in json.loads(out)["unassigned"]] == ["story_missing"]

    def show(*opts):
        code, out = run(capsys, "skeleton", "show", "--config", str(config), "--paper", "x", *opts)
        assert code == 0
        return out

    intro = show("--section", "sec:intro")
    assert "# 引言（sec:intro）\n- 问：为什么\n- 答：因为慢" in intro
    assert "  - [动机] 代价高（intro-01） ⌂cost" in intro
    out = show("--para", "intro-02")
    assert "  - [方法] 新方法（intro-02） →主场 intro-01：代价高" in out and "（intro-01）" not in out
    assert "    - [主张] 提出\n    - [证据|因此] 更快 (Q1) →主场 res-01：结果一很快" in out
    front = show("--section", "front")
    assert "# 前置（front）〔总结性〕\n" in front and "  - [元信息] —（abs-00）" in front
    assert show("--section", "sec:res") == "# 结果（sec:res）\n"
    assert "## 细节（sec:res-detail）〔Q1〕\n- 问：细节" in show("--section", "sec:res-detail")
    assert "### 小节\n- 问：小节" in show("--section", "小节")
    question = show("--para", "intro-02", "--by-question")
    assert "# Q1 计算量" in question and "- intro-02 句2 [证据] 更快（引言） →主场 res-01：结果一很快" in question
    assert "- res-02 [结果] 小节结果（小节）⌂r2" in show("--para", "res-02", "--by-question")
    assert "- 主场 res-01（结果 › 细节）：结果一很快 (Q1)" in show("--para", "res-01", "--claims")
    assert "- 引用 abs-01（前置）：摘要" in show("--para", "abs-01", "--claims")
    assert "- 引用 intro-02 句2（引言）：更快 (Q1)" in show("--para", "intro-02", "--claims")
    assert "- 引用 res-02（小节）：小节结果 (Q1,Q2)" in show("--para", "res-02", "--claims")
    skel = filled(ms)
    skel["sections"][1]["paras"][0]["claim"] = ""
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    code, out = run(capsys, "skeleton", "check", "--para", "intro-01", "--config", str(config), "--paper", "x")
    assert code == 1 and "[error]" in out and "intro-01 段缺 claim" in out


# ---------------------------------------------------------------------------- 主旨文件和 HTTP

def test_story_init_and_read(paper, capsys, tmp_path):
    config, ms = paper
    path = ms / "story.md"
    box = mcp.Toolbox(config, state_dir=tmp_path / "state")
    schema = next(t["inputSchema"] for t in box.list() if t["name"] == "skeleton")
    assert "story" in schema["properties"]["action"]["enum"]
    args = box.argv("skeleton", {"action": "story", "paper": "x", "doc": "main"})
    assert main(list(args)) == 2
    assert "没有主旨文件" in capsys.readouterr().err and not path.exists()
    code, out = run(capsys, *box.argv("skeleton", {"action": "story", "paper": "x", "init": True}))
    assert code == 0 and f"已写入 {path}" in out
    text = path.read_text(encoding="utf-8")
    assert run(capsys, *args) == (0, text)
    assert [line for line in text.splitlines() if line.startswith("## ")] == [
        "## 一句话主旨", "## 写给谁、他们卡在哪", "## 故事怎么展开", "## 要回答的问题与预期答案", "## 不讲什么", "## 定调用语",
    ]
    assert all(hint.startswith("<!-- ") and hint.endswith(" -->") for _, hint in (part.splitlines() for part in text.strip().split("\n\n")))
    path.write_text("作者正在写", encoding="utf-8")
    assert run(capsys, *args, "--init")[0] == 2
    assert path.read_text(encoding="utf-8") == "作者正在写"


def test_story_ack_changes_one_yaml_line(paper, capsys, tmp_path):
    config, ms = paper
    target = ms / "story.md"
    source = "## 一句话主旨\n\n第 324 次试验验证新方法。\n"
    target.write_text(source, encoding="utf-8")
    assert fingerprint(source) == "09882314"
    path = ms / "skeleton.yaml"
    args = ("skeleton", "story", "--paper", "x", "--config", str(config), "--state-dir", str(tmp_path / "state"), "--ack")
    assert run(capsys, *args)[0] == 2  # 缺骨架
    prefix = b"# heading\r\nschema: marglot.skeleton.v1\r\n# prose\r\n"
    suffix = b"thesis: |-\r\n  one sentence\r\ndoc: main\r\nsections:\r\n- story: 00000000\r\n  thesis: local"
    path.write_bytes(prefix + suffix)
    assert run(capsys, *args)[0] == 0
    assert path.read_bytes() == prefix + b"story: '09882314'\r\n" + suffix
    assert sk.load(path)["story"] == yaml.safe_load(path.read_bytes())["story"] == "09882314"

    path.write_bytes(prefix + suffix + b"\r\n\r\nstory: 01234567")
    assert sk.load(path)["story"] == "01234567"
    assert run(capsys, *args)[0] == 0
    assert path.read_bytes() == prefix + suffix + b"\r\n\r\nstory: '09882314'"
    assert target.read_text(encoding="utf-8") == source


def test_story_checks(paper, capsys, tmp_path):
    config, ms = paper
    args = ("--config", str(config), "--paper", "x", "--state-dir", str(tmp_path / "state"))
    skel = filled(ms)
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    path = ms / "story.md"

    def check():
        code, out = run(capsys, "skeleton", "check", *args, "--json")
        assert code == 0
        return json.loads(out)["unassigned"]

    assert [(i["level"], i["code"]) for i in check()] == [("warn", "story_missing")]
    for text in (story.TEMPLATE, "## 故事怎么展开\n\n这是另一个小节。\n"):
        path.write_text(text, encoding="utf-8")
        assert [(i["level"], i["code"]) for i in check()] == [("warn", "story_no_thesis"), ("info", "story_stale")]
    path.write_text("## 一句话主旨\n\n重复测量可减少误差。\n", encoding="utf-8")
    assert check() == [
        {"level": "info", "code": "story_stale", "message": "主旨已改：对照 story.md 核对 thesis、frame、questions，改完运行 skeleton story --ack"},
        {"level": "info", "code": "story_thesis_drift", "message": "骨架 thesis 与主旨对不上"},
    ]
    path.write_text("## 一句话主旨\n\n新方法更快。\n", encoding="utf-8")
    assert run(capsys, "skeleton", "story", *args, "--ack")[0] == 0
    assert check() == []
    with path.open("a", encoding="utf-8") as f:
        f.write("\n## 不讲什么\n\n不讨论内存。\n")
    assert [i["code"] for i in check()] == ["story_stale"]


def test_story_http(paper, tmp_path):
    config, ms = paper
    url = "/api/papers/x/skeleton/story?doc=main"
    headers = {"X-Paper-Review": "1"}
    path = ms / "story.md"
    skeleton = ms / "skeleton.yaml"
    text = ("## 定调用语\r\n\r\n短句。\r\n\r\n## 一句话主旨 ##\r\n<!-- 填写提示 -->\r\n"
            "\r\n新方法\r\n更快。\r\n \r\n第二段。\r\n")
    expected = {"text": text, "thesis": "新方法 更快。", "fingerprint": fingerprint(text), "acked": False}
    other = ms / "zh" / "main.tex"
    original = other.read_bytes()
    app = create_app(configmod.load(config), "x", tmp_path / "state")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get(url).raise_for_status().json() == {
            "text": None, "thesis": None, "fingerprint": None, "acked": False,
        }
        assert client.post(url, headers=headers).status_code == 201
        assert path.read_text(encoding="utf-8") == story.TEMPLATE
        assert client.post(url, headers=headers).status_code == 409
        assert client.put(url, json={}, headers=headers).status_code == 422
        assert client.put(url, json={"text": text, "path": str(other)}, headers=headers).raise_for_status().json() == expected
        assert path.read_bytes() == text.encode("utf-8") and other.read_bytes() == original
        assert not skeleton.exists()
        assert client.get(url).raise_for_status().json() == expected
        skeleton.write_text(f"story_zh: '{fingerprint(text)}'\nthesis: 新方法更快。\n", encoding="utf-8")
        assert client.get(url).raise_for_status().json() == {**expected, "acked": True}
        skeleton_before = skeleton.read_bytes()
        assert client.put(url, json={"text": ""}, headers=headers).raise_for_status().json() == {
            "text": "", "thesis": None, "fingerprint": fingerprint(""), "acked": False,
        }
        assert skeleton.read_bytes() == skeleton_before


def test_http_route(paper, tmp_path):
    config, ms = paper
    app = create_app(configmod.load(config), "x", tmp_path / "state")
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        res = c.get("/api/papers/x/skeleton?doc=main").json()
        assert res == {"skeleton": None, "file": "skeleton.yaml", "paras": {}, "issues": [], "views": None}
        skel = filled(ms)
        skel["sections"][1]["paras"][0]["zh"] = "deadbeef"
        (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
        res = c.get("/api/papers/x/skeleton").json()
        assert res["skeleton"]["thesis"] == "新方法更快"
        assert res["paras"]["intro-01"]["status"] == "warn" and res["paras"]["intro-01"]["issues"][0]["code"] == "stale"
        assert [i["code"] for i in res["issues"]] == ["stale", "story_missing"]
        assert res["views"]["labels"]["r1"] == "主场 res-01：结果一很快" and len(res["views"]["by_question"]) == 2
        assert [i["scope"] for i in res["views"]["issues"]] == ["全文", "段"]
        assert res["views"]["reading"]["sections"] and res["views"]["map"]["columns"]
        assert 'static/shell/apps/skeleton.js' in c.get("/").text


# ---------------------------------------------------------------------------- 盲读对照

def test_plain_text():
    assert blind.plain(r"如\citep[见][]{a,b}所述，图~\ref{fig:x}与式\eqref{e}中 $a_{1}\label{q}$ 用 \textbf{加粗}\%。") == \
        "如[文献]所述，图 [编号]与式[编号]中 $a_{1}$ 用 加粗%。"
    assert blind.plain("\\item 甲 \\begin{equation}x\\label{e}\\nonumber\\end{equation}") == "· 甲 \\begin{equation}x\\end{equation}"


def test_blind_pack_and_compare(paper, capsys, tmp_path):
    config, ms = paper
    code, out = run(capsys, "skeleton", "blind-pack", "--config", str(config), "--paper", "x")
    assert code == 0 and "## 作答说明" in out
    assert "[intro-02] 〔1〕我们提出新方法； 〔2〕它更快！ 〔3〕见[编号]。" in out
    assert "### §1 引言\n" in out and "#### §1.1 贡献\n" in out and "##### §2.1.1 小节\n" in out and "fig-01" not in out
    template = json.loads(out.split("```json\n")[1].split("```")[0])
    assert [s["sec"] for s in template["sections"]] == ["0", "1", "1.1", "2", "2.1", "2.1.1"]
    assert template["paras"][0] == {"id": "abs-00", "gist": "", "from": "", "breaks": [], "loose": ""}
    skel = filled(ms)
    skel["sections"][1]["paras"][1]["sentences"][1]["link"] = "新方法"
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    code, out = run(capsys, "skeleton", "blind-pack", "--config", str(config), "--paper", "x", "--section", "sec:res")
    assert "§2 结果" in out and "§2.1.1 小节" in out and "引言" not in out and "新方法更快" not in out  # 不含骨架内容

    reader = {"thesis": "新方法更快", "sections": [{"sec": "2", "takes": "方法", "gives": ""}, {"sec": "1", "takes": "", "gives": ""}],
              "paras": [{"id": "intro-01", "gist": "代价高昂", "from": "", "breaks": [], "loose": ""},
                        {"id": "intro-02", "gist": "代价高", "from": "因此", "breaks": [{"sentence": 2, "why": "跳了"}],
                         "loose": "各讲各的"}]}
    path = tmp_path / "reader.json"
    path.write_text(json.dumps(reader, ensure_ascii=False), encoding="utf-8")
    state = tmp_path / "state"
    code, out = run(capsys, "skeleton", "blind-compare", "--config", str(config), "--paper", "x", "--reader", str(path),
                    "--state-dir", str(state))
    assert code == 0
    out = blind.report(json.loads(Path(json.loads(out)["file"]).read_text()))
    assert out.index("## 全文") < out.index("## 节间") < out.index("## 段间") < out.index("读不出衔接") < out.index("读着散")
    assert "- 读者：新方法更快\n- 骨架 thesis：新方法更快\n- 重叠：1.0" in out
    assert "### §2 结果\n- 读者：接过“方法”；交出“—”" in out and "§1 引言" not in out   # 读者没填的节不列
    assert out.index("| intro-02 | 0.0 |") < out.index("| intro-01 | 0.8 |")   # 重叠升序，越靠前越可能不同
    assert "### intro-02 第 1→2 句（引言）\n- 读者：跳了\n- 前句：我们提出新方法；\n- 后句：它更快！\n- 骨架 rel：因此；骨架 link：新方法" in out
    assert "- **intro-02**（引言）读者：各讲各的；骨架 claim：新方法；句间 rel：因此、展开" in out
    saved = json.loads((state / "x" / "skeleton" / "blind-main.json").read_text(encoding="utf-8"))
    assert [(p["id"], p["reader_from"]) for p in saved["paras"]] == [("intro-02", "因此"), ("intro-01", "")]

    app = create_app(configmod.load(config), "x", state)
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        assert c.get("/api/papers/x/skeleton/blind?doc=main").json()["report"] == saved
    app = create_app(configmod.load(config), "x", tmp_path / "empty")
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        assert c.get("/api/papers/x/skeleton/blind").json() == {"report": None}

    (ms / "story.md").write_text("## 一句话主旨\n\n同样的代价可以覆盖更多情形。\n", encoding="utf-8")
    code, out = run(capsys, "skeleton", "blind-compare", "--config", str(config), "--paper", "x", "--reader", str(path),
                    "--state-dir", str(state))
    assert code == 0
    out = blind.report(json.loads(Path(json.loads(out)["file"]).read_text()))
    assert "- 读者：新方法更快\n- story.md 一句话主旨：同样的代价可以覆盖更多情形。\n- 重叠：0.0" in out
    updated = json.loads((state / "x" / "skeleton" / "blind-main.json").read_text(encoding="utf-8"))
    assert updated["thesis"] == {**saved["thesis"], "story": "同样的代价可以覆盖更多情形。", "overlap": 0.0}
    assert updated["paras"] == saved["paras"]


def test_check_blind_issues(paper, capsys, tmp_path):
    config, ms = paper
    skel = filled(ms)
    text = f"## 一句话主旨\n\n{skel['thesis']}\n"
    (ms / "story.md").write_text(text, encoding="utf-8")
    skel["story_zh"] = fingerprint(text)
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    state = tmp_path / "state"
    args = ("--config", str(config), "--paper", "x", "--state-dir", str(state))
    report_path = state / "x" / "skeleton" / "blind-main.json"
    reader_path = tmp_path / "reader.json"
    reader = {"paras": [
        {"id": "intro-01", "gist": "代价高昂"},
        {"id": "intro-02", "breaks": [{"sentence": 2, "why": "少了过渡"}]},
        {"id": "res-01", "loose": "主张不集中"},
    ]}
    reader_path.write_text(json.dumps(reader, ensure_ascii=False), encoding="utf-8")

    def check(blind_only=False):
        code, out = run(capsys, "skeleton", "check", *args, "--json")
        assert code == 0
        from marglot.ext.skeleton import payload

        cfg = configmod.load(config)
        p = cfg.paper("x")
        issues = payload(p.doc(), "skeleton.yaml", p.state_dir(state), cfg.repo, p.name)["issues"]
        assert json.loads(out)["codes"] == Counter(i["code"] for i in issues)
        if blind_only:
            return [i for i in issues if i["code"].startswith("blind_")]
        return issues

    main_tex = ms / "zh" / "main.tex"
    sections = parse(main_tex)
    assert check() == sk.check(skel, sections) == []
    assert run(capsys, "skeleton", "blind-compare", *args, "--reader", str(reader_path))[0] == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["lang"] == "zh"
    reported = {"intro-01", "intro-02", "res-01"}
    assert report["fingerprints"] == {p.id: p.sha for s in sections for p in s.paras if p.id in reported}

    warnings = [
        {"level": "warn", "code": "blind_loose", "message": "盲读：读着散——主张不集中", "para": "res-01"},
        {"level": "warn", "code": "blind_break", "message": "盲读：第 1→2 句接不上——少了过渡",
         "para": "intro-02", "sentence": 2},
    ]
    assert check() == warnings
    app = create_app(configmod.load(config), "x", state)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        payload = client.get("/api/papers/x/skeleton").raise_for_status().json()
    assert payload["issues"] == warnings
    assert all(payload["paras"][i["para"]] == {"status": "warn", "issues": [i]} for i in warnings)

    dismiss = ("skeleton", "dismiss", *args, "--para", "intro-02/2", "--reason", "前句已经给出条件")
    assert run(capsys, *dismiss)[0] == 0
    assert check() == [
        warnings[0],
        {**warnings[1], "level": "info", "message": "盲读（误报：前句已经给出条件）：第 1→2 句接不上——少了过渡"},
    ]
    assert "[info] blind_break intro-02/2 盲读（误报：前句已经给出条件）" in run(capsys, "skeleton", "check", "--para", "intro-02", *args)[1]
    intro = ms / "zh" / "sections" / "intro.tex"
    intro.write_text(INTRO.replace("它更快", "它的计算更快").replace("结果一。", "结果一很快。"), encoding="utf-8")
    assert run(capsys, *dismiss)[0] == 2
    assert check(blind_only=True) == [
        {**i, "level": "info", "message": i["message"].replace("盲读：", "盲读（已改，待重新盲读）：")}
        for i in warnings
    ]

    del report["fingerprints"]
    del report["lang"]
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    assert check(blind_only=True) == warnings
    assert run(capsys, "skeleton", "dismiss", *args, "--para", "res-01", "--reason", "同一主张")[0] == 0
    assert json.loads(report_path.read_text())["fingerprints"] == {"res-01": fingerprint("结果一很快。")}
    assert "误报：同一主张" in check(blind_only=True)[1]["message"]

    reader["paras"] = [reader["paras"][0]]
    reader_path.write_text(json.dumps(reader, ensure_ascii=False), encoding="utf-8")
    assert run(capsys, "skeleton", "blind-compare", *args, "--reader", str(reader_path))[0] == 0
    assert check() == sk.check(skel, parse(main_tex))


def test_dismiss_only_matching_blind_warning(paper, capsys, tmp_path):
    config, ms = paper
    skel = filled(ms)
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel), encoding="utf-8")
    args = ("skeleton", "dismiss", "--config", str(config), "--paper", "x", "--state-dir", str(tmp_path))
    assert run(capsys, *args, "--para", "intro-02/2", "--reason", "已说明")[0] == 2
    sections = parse(ms / "zh" / "main.tex")
    reader = {"paras": [{"id": "intro-02", "loose": "散", "breaks": [
        {"sentence": 2, "why": "甲"}, {"sentence": 3, "why": "乙"},
    ]}]}
    report = blind.compare(skel, sections, reader)
    path = tmp_path / "x" / "skeleton" / "blind-main.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(report))
    for extra in (("--reason", "理由"), ("--para", "intro-02/2"), ("--para", "intro-02/2", "--reason", "  "),
                  ("--para", "intro-02/4", "--reason", "理由"), ("--para", "intro-02", "--reason", "理由", "--lang", "en")):
        assert run(capsys, *args, *extra)[0] == 2
    assert json.loads(path.read_text()) == report
    assert run(capsys, *args, "--para", "intro-02/2", "--reason", " 已说明 ")[0] == 0
    report["breaks"][0]["dismissed"] = "已说明"
    assert json.loads(path.read_text()) == report
    assert [(i["level"], i.get("sentence")) for i in sk.check(skel, sections, blind=report)] == [
        ("warn", None), ("warn", 3), ("info", 2)]


def test_blind_pack_blocks_and_merge(paper, capsys, tmp_path, monkeypatch):
    config, _ = paper
    out = tmp_path / "blocks"
    code, listing = run(capsys, "skeleton", "blind-pack", "--config", str(config), "--paper", "x", "--out", str(out))
    names = [line.split()[0] for line in listing.splitlines()]
    assert code == 0 and names == ["01-0.md", "02-1.md", "03-1.1.md", "04-2.1.md", "05-2.1.1.md"]  # 无段的父节不成块
    text = (out / "05-2.1.1.md").read_text(encoding="utf-8")
    assert "位置：§2 结果 › §2.1 细节 › §2.1.1 小节\n上文末句：结果一。\n" in text and "[res-02] 〔1〕小节结果。" in text
    assert "独立旁支" in text and "本块看不出" in text and "块头用上文末句帮助定位" in text
    assert "新方法更快" not in text   # 不含骨架内容
    monkeypatch.setattr(blind, "LIMIT", 10)          # 超长按段拆块：首块答 takes、末块答 gives
    from marglot.ext.skeleton.source import parse as parse_src
    blocks = blind.pack_blocks(parse_src(paper[1] / "zh" / "main.tex"), "main", "sec:intro")
    assert [b for b, _ in blocks] == ["1@1", "1@2", "1.1"]
    tmpl = [json.loads(t.split("```json\n")[1].split("```")[0]) for _, t in blocks]
    assert tmpl[0]["sections"] == [{"sec": "1", "title": "引言", "takes": ""}] and tmpl[1]["sections"] == [{"sec": "1", "title": "引言", "gives": ""}]
    assert "上文末句：它的代价是 $O(n^3)$。" in blocks[1][1]
    merged = blind.merge([{"thesis": "甲", "sections": [{"sec": "1", "takes": "a", "gives": ""}], "paras": [{"id": "p1"}]},
                          {"sections": [{"sec": "1", "gives": "b"}], "paras": [{"id": "p2"}]}])
    assert merged == {"thesis": "甲", "sections": [{"sec": "1", "takes": "a", "gives": "b"}], "paras": [{"id": "p1"}, {"id": "p2"}]}


def test_zoom(paper, capsys):
    config, ms = paper
    skel = filled(ms)
    skel["sections"][1].update(gives="代价")
    skel["sections"][3].update(takes="慢的原因", answer="很快")
    skel["sections"][1]["paras"][1].update({"from": "递进"})
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    z = lambda *a: run(capsys, "skeleton", "zoom", "--config", str(config), "--paper", "x", *a)[1]  # noqa: E731
    out = z("--level", "0", "--block", "全文")
    assert out.startswith("# 全文\n未写 story.md\n主旨：新方法更快\n- Q1 计算量\n- Q2 泛化\n## 前置\n")
    assert "## 引言\n- 问：为什么\n- 答：因为慢\n- 交：代价\n## 结果\n- 答：很快\n- 接：慢的原因\n" in out and "贡献" not in out
    text = "## 一句话主旨\n\n新方法更快。\n\n## 不讲什么\n\n不讨论内存。\n"
    (ms / "story.md").write_text(text, encoding="utf-8")
    assert z("--level", "0", "--block", "全文") == "# 全文\n主旨文件（story.md）：\n" + text + "\n" + out.split("\n", 2)[2]
    listing = z("--level", "1")
    assert listing.startswith("level 1：6 块（编号 字数）\nfront ") and "\nsec:res-detail " in listing
    assert z("--level", "1", "--block", "sec:intro") == textwrap.dedent("""\
        面包屑：主旨：新方法更快
        # 引言（sec:intro）
        - 问：为什么
        - 答：因为慢
        - 交：代价
        - 接自 前置：—
        - [动机] 代价高（intro-01） ⌂cost
        - [方法] 新方法（intro-02） 〈承上：递进〉
        - 子节 贡献：一条
        - 下一节 结果 接过：慢的原因
        """)
    assert z("--level", "2", "--block", "res-02") == textwrap.dedent("""\
        面包屑：主旨：新方法更快 → 问题：Q1 计算量 → 结果：很快 → 细节：一条 → 小节：一条
        # res-02（小节）
        - [结果] 小节结果（res-02） ⌂r2
        - 上一段 res-01：结果一很快
        """)
    out = z("--level", "3", "--block", "intro-02")
    assert out.endswith("- [方法] 新方法（intro-02） 〈承上：递进〉\n〔1〕我们提出新方法；\n    骨架：[主张] 提出\n"
                        "〔2〕它更快！\n    骨架：[证据|因此] 更快\n〔3〕见[编号]。\n    骨架：[过渡|展开] 见引言\n")
    assert out.startswith("面包屑：主旨：新方法更快 → 引言：因为慢\n")
    code, _ = run(capsys, "skeleton", "zoom", "--config", str(config), "--paper", "x", "--level", "2", "--block", "nope")
    assert code != 0


def test_zoom_ends(paper, capsys):
    config, ms = paper
    short = "短句。"
    exactly_28 = "甲" * 27 + "；"
    head, tail = "乙" * 14, "丙" * 13 + "！"
    long = head + "中" + tail
    path = ms / "zh" / "sections" / "intro.tex"
    path.write_text(INTRO.replace("我们提出新方法；它更快！见\\ref{sec:intro}。",
                                  short + r"\emph{" + exactly_28[:-1] + "}；" + long), encoding="utf-8")
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(filled(ms), allow_unicode=True), encoding="utf-8")
    args = ("skeleton", "zoom", "--config", str(config), "--paper", "x", "--level", "3")
    _, full = run(capsys, *args, "--block", "intro-02")
    code, ends = run(capsys, *args, "--block", "intro-02", "--ends")
    assert code == 0 and ends == full.replace(long, f"{head}…{tail}")
    assert [line for line in ends.splitlines() if line.startswith("〔")] == [
        f"〔1〕{short}", f"〔2〕{exactly_28}", f"〔3〕{head}…{tail}",
    ]
    assert run(capsys, *args) == run(capsys, *args, "--ends")


def test_trace(paper, capsys):
    config, ms = paper
    source = ms / "zh" / "sections" / "intro.tex"
    source.write_text(INTRO.replace("% 这行注释不计。", r"% \ref{comment}")
                      .replace(r"见\ref{sec:intro}。", r"见\ref{sec:intro}、\eqref{eq:one}及\ref{sec:intro}。")
                      .replace("结果一。", r"结果一见\eqref{tab:one}。"), encoding="utf-8")
    skel = filled(ms)
    para = skel["sections"][1]["paras"][1]
    para["points"] = ["方法", "结果"]
    para["sentences"][0]["point"] = "结果"
    para["sentences"][1]["point"] = 1
    para["sentences"][2].update(point=2, cites=["r1", "r2", "missing"])
    skel["sections"][5]["paras"][0]["home"] = ["r2", "r1"]
    path = ms / "skeleton.yaml"
    path.write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    original = path.read_bytes()

    box = mcp.Toolbox(config)
    schema = next(t["inputSchema"] for t in box.list() if t["name"] == "skeleton")
    assert "trace" in schema["properties"]["action"]["enum"]
    assert schema["properties"]["ends"]["type"] == "boolean"
    args = box.argv("skeleton", {"action": "trace", "paper": "x", "para": "intro-02"})
    code, out = run(capsys, *args)
    assert code == 0 and out.startswith("# intro-02（引言）\n\n- 节问：为什么\n- claim：新方法\n")
    header, first, second, third = out.split("\n## ")
    assert "段 cites：`cost`" in header and "`cost`" not in first + second + third
    assert first.startswith("〔1〕我们提出新方法；\n- 要点：2 结果\n- 显式 answers：—")
    assert second.startswith("〔2〕它更快！\n- 要点：1 方法\n- 显式 answers：Q1")
    assert third.startswith("〔3〕见[编号]、[编号]及[编号]。\n- 要点：2 结果\n- 显式 answers：—")
    assert "本句正文引用：`sec:intro`、`eq:one`\n" in third
    assert "eq:x" not in out and "comment" not in out
    assert "`missing` 主场未定位" in third
    assert out.count("`r1` 主场 res-01（结果 › 细节）：结果一很快") == 2
    assert "`r1` 主场 res-02" in third and "`r2` 主场 res-02" in third
    assert "主场所在节服务：Q1\n    - 该段所引：`tab:one`" in third
    assert path.read_bytes() == original
    base = ("skeleton", "trace", "--config", str(config), "--paper", "x")
    assert run(capsys, *base)[0] == 2
    assert run(capsys, *base, "--para", "missing")[0] == 2


def test_trace_unpaired_sentences(paper):
    _, ms = paper
    skel = filled(ms)
    para = skel["sections"][1]["paras"][1]
    sections = parse(ms / "zh" / "main.tex")
    para["zh"] = "old"
    current = para["sentences_zh"]
    plan = para["sentences"]
    for sha, sentences in [("old", plan), (current, plan[:2]), (None, plan)]:
        para.update(sentences_zh=sha, sentences=sentences)
        out = sk.trace(skel, sections, "intro-02")
        assert "段计划待核" in out and "句级计划与现稿未配对" in out
        assert "〔3〕见[编号]。\n- 本句正文引用：`sec:intro`" in out
        assert "段 cites：`cost`" in out and "句 cites" not in out and "显式 answers" not in out

    para.pop("sentences")
    out = sk.trace(skel, sections, "intro-02")
    assert "段正文引用：`sec:intro`" in out and "〔1〕" not in out and "未配对" not in out
    para.update(planned=True, sentences=plan)
    out = sk.trace(skel, sections, "intro-02")
    assert "待写，仅列计划" in out and "〔2〕更快" in out and "句 cites：`r1`" in out
    assert "本句正文引用" not in out and "它更快！" not in out
    para.pop("planned")
    sections[1].paras.pop(1)
    out = sk.trace(skel, sections, "intro-02")
    assert "正文缺段" in out and "段 cites：`cost`" in out and "〔1〕" not in out


# ---------------------------------------------------------------------------- 第四轮：支撑链、总结覆盖、要点、先骨后文

def found(skel, ms, *wanted) -> list[tuple]:
    """只看指定代码的问题：[(level, code, para, sentence, message)]。"""
    return [(i["level"], i["code"], i.get("para"), i.get("sentence"), i["message"])
            for i in sk.check(skel, parse(ms / "zh" / "main.tex")) if i["code"] in wanted]


def test_check_support_chain(paper):
    _, ms = paper
    skel = filled(ms)
    chain = ("part_unsupported", "orphan_para")
    intro, res = skel["sections"][1], skel["sections"][3]
    intro["parts"] = ["慢", "快"]
    assert found(skel, ms, *chain) == [
        ("warn", "part_unsupported", None, None, "节 引言 答案的“慢”这一部分可能没有展开：没有段或子节的 supports 指向它"),
        ("warn", "part_unsupported", None, None, "节 引言 答案的“快”这一部分可能没有展开：没有段或子节的 supports 指向它"),
        ("info", "orphan_para", "intro-01", None, "这段可能没挂到本节结论上（孤段）：supports 不在本节 parts（慢、快）里"),
        ("info", "orphan_para", "intro-02", None, "这段可能没挂到本节结论上（孤段）：supports 不在本节 parts（慢、快）里")]
    intro["paras"][0]["supports"] = "慢"
    intro["paras"][1]["supports"] = ["快", "别的"]
    assert found(skel, ms, *chain) == []
    intro["paras"][1]["supports"] = "快了"           # 不在 parts 里：孤段，且“快”没人支撑
    assert [x[1] for x in found(skel, ms, *chain)] == ["part_unsupported", "orphan_para"]
    intro["paras"][1]["supports"] = "快"

    res["parts"] = ["结果一", "小节"]                  # 子节 supports 挂父节 parts；孙节不算直接支撑
    skel["sections"][4]["supports"] = "结果一"
    skel["sections"][5]["supports"] = "小节"
    assert found(skel, ms, *chain) == [
        ("warn", "part_unsupported", None, None, "节 结果 答案的“小节”这一部分可能没有展开：没有段或子节的 supports 指向它")]
    del res["parts"]

    skel["frame"] = {"F": "为什么"}
    skel["parts"] = ["F", "Q1"]                        # 全文 parts 由顶层节的 supports 支撑
    intro["supports"] = "F"
    assert [x[4] for x in found(skel, ms, *chain)] == ["全文主旨的“Q1 计算量”这一部分可能没有展开：没有段或子节的 supports 指向它"]
    res["supports"] = "Q1"
    assert found(skel, ms, *chain) == []

    skel["sections"][0]["parts"] = ["Q1"]              # 元信息 / 路标 / 图表段豁免
    assert [x[2] for x in found(skel, ms, *chain)] == [None, "abs-01"]


def test_check_part_ids_and_aliases(paper):
    _, ms = paper
    skel = filled(ms)
    skel.update(frame={"F": "解析方法", "F2": "策略"}, parts=["F", "Q1", "Q2", "Q9", "计算量"])
    skel["questions"]["Q1"] = {"q": "计算量", "a": "同量级计算量"}
    intro = skel["sections"][1]
    intro.update(parts=["计算量", "慢的原因", "F88"], supports=["解析方法", "F8"], takes_from=["F2", "Q18"])
    intro["paras"][0]["supports"] = ["同量级计算成本", "慢的原因", "Q8"]
    intro["paras"][1]["supports"] = "Q2"  # 全局编号可以不在本节 parts
    issues = sk.check(skel, parse(ms / "zh" / "main.tex"))
    assert [(i["level"], i["field"], i["part"], i.get("section"), i.get("para")) for i in issues if i["code"] == "unknown_part"] == [
        ("error", "parts", "Q9", None, None), ("error", "parts", "计算量", None, None),
        ("error", "supports", "F8", "sec:intro", None), ("error", "takes_from", "Q18", "sec:intro", None),
        ("error", "supports", "Q8", None, "intro-01"),
    ]
    assert not any(i["code"] == "unknown_source" for i in issues)
    assert [(i["level"], i["field"], i["part"], i["target"]) for i in issues if i["code"] == "part_alias"] == [
        ("info", "parts", "计算量", "Q1"), ("info", "supports", "解析方法", "F"),
        ("info", "supports", "同量级计算成本", "Q1"),
    ]
    assert not any(i["code"] == "orphan_para" and i.get("para") == "intro-02" for i in issues)


def test_summary_section_accepts_local_parts_and_suggests_aliases(paper):
    _, ms = paper
    skel = filled(ms)
    skel["questions"]["Q1"] = {"q": "计算量", "a": "同量级计算量"}
    front = skel["sections"][0]
    assert front["summary"]
    front.update(parts=["局限与展望", "计算量"], supports="计算量")
    front["paras"][1]["supports"] = ["局限与展望", "计算量", "Q2"]
    issues = sk.check(skel, parse(ms / "zh" / "main.tex"))
    assert not any(i["level"] == "error" for i in issues)
    assert [(i["level"], i["field"], i["part"], i["target"]) for i in issues if i["code"] == "part_alias"] == [
        ("info", "parts", "计算量", "Q1"), ("info", "supports", "计算量", "Q1"),
        ("info", "supports", "计算量", "Q1"),
    ]


def test_check_summary_coverage(paper):
    _, ms = paper
    skel = filled(ms)
    front, intro = skel["sections"][0], skel["sections"][1]
    assert found(skel, ms, "summary_missing") == []    # 块内一个 answers 都没标：不查
    front["paras"][1]["answers"] = ["Q1"]
    intro["summary"] = True
    assert found(skel, ms, "summary_missing") == []    # 只选一个重点，不默认要求全文覆盖
    front["summary_questions"] = ["Q1"]
    assert found(skel, ms, "summary_missing") == []
    front["summary_questions"] = "all"
    intro["summary_questions"] = ["Q1", "Q2"]          # 引言块含子节“贡献”；各块分别统计
    assert found(skel, ms, "summary_missing") == [
        ("warn", "summary_missing", None, None, "前置 未总结 Q2（泛化）：块内没有段或句的 answers 含 Q2"),
        ("warn", "summary_missing", None, None, "引言 未总结 Q2（泛化）：块内没有段或句的 answers 含 Q2")]
    skel["sections"][2]["paras"][0]["sentences"][0]["answers"] = ["Q2"]
    assert [x[4][:2] for x in found(skel, ms, "summary_missing")] == ["前置"]
    front["paras"][1]["answers"] = ["Q1", "Q2"]
    assert found(skel, ms, "summary_missing") == []

    skel["questions"]["Q3"] = "可解释"
    intro["summary_questions"] = "all"
    intro["paras"][1]["sentences"][0]["answers"] = ["Q1", "Q2"]
    assert found(skel, ms, "summary_roundup") == []     # 覆盖只看整块
    intro["summary_questions"] = ["Q4"]
    assert found(skel, ms, "summary_scope")[0][0] == "error"


def test_check_points(paper, monkeypatch):
    _, ms = paper
    skel = filled(ms)
    point_codes = ("extra_sentence", "long_point", "wordy", "point_missing", "unknown_point")
    p2 = skel["sections"][1]["paras"][1]
    sents = p2["sentences"]
    p2["points"] = ["提出", "更快"]
    sents[0]["point"], sents[1]["point"] = 1, "更快"   # 序号或文字；过渡句不要求对应要点
    assert found(skel, ms, *point_codes) == []
    sents[2]["role"] = "证据"
    assert found(skel, ms, *point_codes) == [("info", "extra_sentence", "intro-02", 3, "第 3 句可能不对应任何要点（可删候选）")]
    sents[2]["role"] = "过渡"
    del sents[1]["point"]
    assert [x[:2] for x in found(skel, ms, *point_codes)] == [("warn", "point_missing"), ("info", "extra_sentence")]
    sents[1]["point"] = 5
    assert [x[1] for x in found(skel, ms, *point_codes)] == ["unknown_point", "point_missing"]
    sents[1]["point"] = 2
    sents.append({"role": "证据", "rel": "展开", "gist": "再说一遍", "point": 1})
    sents.append({"role": "证据", "rel": "展开", "gist": "又说一遍", "point": "提出"})
    sents.append({"role": "证据", "rel": "展开", "gist": "还说一遍", "point": 1})
    assert found(skel, ms, *point_codes) == [
        ("info", "long_point", "intro-02", 1, "要点 1“提出”由 4 句（第 1、4、5、6 句）服务：这个要点可能写长了")]
    del sents[3:]
    monkeypatch.setattr(sk, "WORDY_CHARS", 5)          # 字数 / 要点数超过阈值；段级（无句）也查
    skel["sections"][1]["paras"][0]["points"] = ["代价"]
    assert [x[1:3] for x in found(skel, ms, *point_codes)] == [("wordy", "intro-01"), ("wordy", "intro-02")]
    assert found(skel, ms, "wordy")[0][4] == "这段可能写长了：正文 21 字、1 个要点，平均每个要点 21 字（超过 5）"


def test_planned_para(paper, capsys):
    config, ms = paper
    skel = filled(ms)
    intro = skel["sections"][1]
    intro["paras"].append({"id": "intro-new", "role": "方法", "claim": "待写的段", "planned": True, "points": ["一", "二"]})
    assert sk.check(skel, parse(ms / "zh" / "main.tex")) == []   # 无指纹、正文没有：不报
    assert "- [方法] 待写的段（intro-new） ｛要点：1 一 · 2 二｝ 〔待写〕" in sk.show(skel, section="sec:intro")
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    _, out = run(capsys, "skeleton", "zoom", "--config", str(config), "--paper", "x", "--level", "3", "--block", "intro-new")
    assert out.endswith("（intro-new） ｛要点：1 一 · 2 二｝ 〔待写〕\n（待写，尚无正文）\n")
    intro["paras"][0]["planned"] = True                          # 正文已经写了：提示去掉 planned
    assert found(skel, ms, "planned_written", "stale") == [
        ("info", "planned_written", "intro-01", None, "正文已有此段：可去掉 planned 并补上指纹 sha")]


def test_show_and_zoom_outline(paper, capsys):
    config, ms = paper
    skel = filled(ms)
    skel["frame"] = {"F": "方法"}
    skel["questions"]["Q1"] = {"q": "计算量", "a": "同量级计算量"}
    skel["parts"] = ["F", "Q1", "Q2"]
    intro = skel["sections"][1]
    intro.update(parts=["慢", "Q1"], supports="F", takes_from="F")
    intro["paras"][1].update(points=["提出", "更快"], supports="Q1")
    intro["paras"][1]["sentences"][0]["point"] = 1
    out = sk.show(skel, para="intro-02")
    assert "- 答：因为慢\n- ｛分：慢 · Q1 同量级计算量｝ 〈支撑：F 方法〉\n" in out
    assert "〈支撑：Q1 同量级计算量〉 ｛要点：1 提出 · 2 更快｝\n    - [主张] 提出 〈要点：1〉\n" in out
    assert sk.views(skel)["part_labels"] == {"F": "F 方法", "Q1": "Q1 同量级计算量", "Q2": "Q2 泛化"}
    assert sk.views(skel)["by_question"][0]["text"] == "计算量"
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    _, out = run(capsys, "skeleton", "zoom", "--block", "全文", "--config", str(config), "--paper", "x", "--level", "0")
    assert out.startswith("# 全文\n未写 story.md\n主旨：新方法更快 ｛分：F 方法 · Q1 同量级计算量 · Q2 泛化｝\n")
    assert "## 引言\n- 问：为什么\n- 答：因为慢\n- ｛分：慢 · Q1 同量级计算量｝ 〈支撑：F 方法〉\n" in out
    _, chapter = run(capsys, "skeleton", "zoom", "--config", str(config), "--paper", "x", "--level", "1", "--block", "sec:intro")
    assert "- 接自 F 方法\n" in chapter
    # 自身无问答、只有子节的顶层节：列子节的问答（孙节不列）
    assert "## 结果\n### 细节\n- 问：细节\n- 答：一条\n" in out and "### 小节" not in out


def test_plain_link_macros():
    assert blind.plain(r"代码见 \codeurl。另见\resultsurl、\url{http://a} 与 \href{http://x}{这里}，\nolinkurl{a@b}。") == \
        "代码见 〔代码链接〕。另见〔链接〕、〔链接〕 与 这里，a@b。"


# ---------------------------------------------------------------------------- 读稿、论证地图、问题排序（reading.py）

VIEW_SKEL = {
    "schema": sk.SCHEMA, "thesis": "主旨", "questions": {"Q1": "代价", "Q2": "泛化"},
    "sections": [
        {"ref": "sec:intro", "title": "引言", "level": "section", "answer": "引言答",
         "paras": [{"id": "i1", "role": "动机", "claim": "旧方法慢"}, {"id": "i2", "role": "方法", "claim": "本文更快。"},
                   {"id": "i3", "role": "路标", "claim": "全文组织"}, {"id": "i4", "role": "分析", "claim": "原因在结构", "from": "因为"}]},
        {"ref": "sec:res", "title": "结果", "level": "section", "gives": "结果数字"},
        {"ref": "sec:q1", "title": "代价", "level": "subsection", "answers": ["Q1"], "answer": "更便宜",
         "paras": [{"id": "r1", "role": "路标", "claim": "本节依次看"}]},
        {"ref": "sec:q1a", "title": "细节", "level": "subsubsection", "answer": "细节答", "paras": []},
        {"ref": "sec:q2", "title": "泛化", "level": "subsection", "answers": ["Q2"], "answer": "能泛化", "takes": "代价结论"},
        {"ref": "sec:end", "title": "结论", "level": "section", "answer": "收束"},
    ],
}


def test_reading_joins_claims():
    r = reading.reading(VIEW_SKEL)
    assert r["lead"] == "主旨。全文回答两个问题：代价、泛化。"
    intro = r["sections"][0]
    # 动机→方法 加“为此”，路标段不进正文，from=因为 用“这是因为”；句末补句号、已有句号不重复
    assert "".join(x["text"] for x in intro["parts"]) == "旧方法慢。为此，本文更快。这是因为原因在结构。"
    assert [x["para"] for x in intro["parts"]] == ["i1", "i2", "i4"]
    q1 = next(s for s in r["sections"] if s["ref"] == "sec:q1")
    assert q1["depth"] == 1 and q1["parts"] == [{"para": "r1", "text": "更便宜。"}]  # 只有路标段时用本节 answer


def test_argument_map_columns():
    m = reading.argument_map(VIEW_SKEL)
    cols = {c["q"]: [x["title"] for x in c["cards"]] for c in m["columns"]}
    assert list(cols) == ["共用", "Q1", "Q2"]
    assert cols == {"共用": ["引言", "结论"], "Q1": ["代价"], "Q2": ["泛化"]}  # “结果”无 answer、无子节名，不画
    q1 = m["columns"][1]["cards"][0]
    assert q1["subs"] == ["细节"] and q1["para"] == "r1"
    assert m["links"] == [{"source": "sec:q1", "target": "sec:q2", "text": "代价结论"}]



# ---------------------------------------------------------------------------- 第六轮：辐射、依赖链、旁支

FLOW_SKEL = {
    "schema": sk.SCHEMA, "thesis": "主旨", "frame": {"F": "稳"}, "parts": ["F"], "questions": {"Q1": "代价", "Q2": "泛化"},
    "sections": [
        {"ref": "sec:intro", "title": "引言", "level": "section", "summary": True, "answer": "三问", "gives": "三问与框架"},
        {"ref": "sec:related", "title": "相关工作", "level": "section", "branch": True, "answer": "定位", "takes": "无关"},
        {"ref": "sec:method", "title": "方法", "level": "section", "answer": "做法", "takes": "框架", "gives": "三档模型"},
        {"ref": "sec:setup", "title": "设置", "level": "section", "answer": "设置", "takes_from": ["sec:intro", "sec:method"],
         "takes": "三档模型"},
        {"ref": "sec:res", "title": "结果", "level": "section"},
        {"ref": "sec:q1", "title": "代价", "level": "subsection", "answers": ["Q1"], "answer": "便宜", "takes_from": "Q1",
         "takes": "代价问题", "paras": [{"id": "a", "role": "路标", "claim": "本节回答代价"}]},
        {"ref": "sec:q2", "title": "泛化", "level": "subsection", "answers": ["Q2"], "answer": "能泛化", "takes_from": "Q2",
         "takes": "稳不稳", "paras": [{"id": "b", "role": "结果", "claim": "数字"}]},
        {"ref": "sec:q2a", "title": "细节", "level": "subsubsection", "answer": "细节", "takes_from": "F", "takes": "稳"},
        {"ref": "sec:q3", "title": "其他", "level": "subsection", "answers": ["Q1", "Q2"], "answer": "都有", "takes_from": "sec:missing"},
    ],
}


def flow_hints(skel) -> list[tuple]:
    return [(i["level"], i["code"], i.get("section"), i["message"]) for i in sk.check(skel, [])
            if i["code"] in ("takes_gives", "question_lead", "unknown_source")]


def test_takes_from_branch_and_question_lead():
    import copy
    assert flow_hints(FLOW_SKEL) == [
        ("error", "unknown_source", "sec:q3", "节 sec:q3 的 takes_from “sec:missing”不是节 ref 或全局编号"),
        # 方法默认接引言（跳过旁支“相关工作”，旁支自身的 takes 不比对）；设置接更早的引言与方法；sec:q1 接问题 Q1 的文字
        ("info", "question_lead", "sec:q2", "节 泛化 是回答 Q2 的入口节，这一节可能缺一句点明它回答哪个问题的开头"),
        ("info", "takes_gives", "sec:q2", "承接可能对不上：本节接过“稳不稳”，来源交出：Q2“泛化”，请对照两者文字"),
    ]   # sec:q1 首段是路标、sec:q2a 与 sec:q3 的 takes_from 不含所答问题：不报；sec:q2a 接全文分点 F
    skel = copy.deepcopy(FLOW_SKEL)
    skel["sections"][1]["branch"] = False   # 不再是旁支：方法默认接相关工作（没写 gives）
    skel["sections"][6]["paras"][0]["answers"] = ["Q2"]   # 首段标 answers：不报 question_lead
    got = flow_hints(skel)
    assert ("info", "takes_gives", "sec:method", "本节写了接过“框架”，来源 相关工作 没写 gives：可能承接没交代，请对照两者") in got
    assert ("info", "takes_gives", "sec:related", "承接可能对不上：本节接过“无关”，来源交出：引言“三问与框架”，请对照两者文字") in got
    assert not [x for x in got if x[1] == "question_lead" and x[2] == "sec:q2"]


def test_argument_map_branch_and_takes_from():
    m = reading.argument_map(FLOW_SKEL)
    shared = {c["ref"]: c["branch"] for c in m["columns"][0]["cards"]}
    assert shared == {"sec:intro": False, "sec:related": True, "sec:method": False, "sec:setup": False}
    assert m["links"] == [{"source": "sec:intro", "target": "sec:method", "text": "框架"},
                          {"source": "sec:intro", "target": "sec:setup", "text": "三档模型"},
                          {"source": "sec:method", "target": "sec:setup", "text": "三档模型"}]   # 问题 / parts 来源不画

def test_ordered_issues():
    issues = [sk.issue("info", "x", "句", para="i2", sentence=2), sk.issue("warn", "x", "段2", para="i2"),
              sk.issue("error", "x", "段1", para="i1"), sk.issue("warn", "x", "节", section="sec:q1"),
              sk.issue("info", "uncovered", "未写入", para="extra"), sk.issue("error", "schema", "全文")]
    docs = [Section(ref="sec:intro", title="引言", level=1, paras=[Para(id=i, file="", line=0, body="") for i in ("i1", "extra", "i2")])]
    out = reading.ordered_issues(VIEW_SKEL, issues, docs)
    assert [i["message"] for i in out] == ["全文", "节", "段1", "未写入", "段2", "句"]
    assert [i["scope"] for i in out] == ["全文", "节", "段", "段", "段", "句"]
    assert out[1]["where"] == "代价" and out[3]["where"] == "引言"


# ---------------------------------------------------------------------------- 英文稿：句数差提示与英文盲读

MAIN_EN = r"""\documentclass{article}
\begin{document}
%%¶ abs-00 zh=0
\title{Title}
\begin{abstract}
%%¶ abs-01 zh=0
The abstract has one sentence. Code: \codeurl.
\end{abstract}

\input{sections/intro}
\end{document}
"""
INTRO_EN = r"""\section{Introduction}
\label{sec:intro}

%%¶ intro-01 zh=0
Filters matter. Their cost is $O(n^3)$.

%%¶ intro-02 zh=0
We propose a new method, and it is faster. See Section~\ref{sec:intro}.

\subsection{Contributions}
%%¶ intro-03 zh=0
Contribution one.

\section{Results}
\label{sec:res}
%%¶ res-01 zh=0
\subsection{Details}
\label{sec:res-detail}
Result one.

%%¶ res-02 zh=0
\subsubsection{Subsection}
Subsection result.
"""


def write_en(ms):
    (ms / "sections").mkdir()
    (ms / "main.tex").write_text(MAIN_EN, encoding="utf-8")
    (ms / "sections" / "intro.tex").write_text(INTRO_EN, encoding="utf-8")


def test_split_sentences_english():
    text = r"See Fig.~\ref{a} and Eq. (1), e.g. a 0.5 m step; it fails. Why? \textbf{Not. here} $a. b$ ends! Last"
    assert split_sentences(text, "en") == [r"See Fig.~\ref{a} and Eq. (1), e.g. a 0.5 m step;", "it fails.", "Why?",
                                           r"\textbf{Not. here} $a. b$ ends!", "Last"]
    assert split_sentences("Smith et al. show it. Done.", "en") == ["Smith et al. show it.", "Done."]


def test_check_en_sentence_drop(paper, capsys):
    config, ms = paper
    skel = filled(ms)
    skel["sections"][1]["paras"][1]["sentences"][1].update(link="新方法", point=1)
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    code, out = run(capsys, "skeleton", "check", "--config", str(config), "--paper", "x", "--json")
    assert [i["code"] for i in json.loads(out)["unassigned"]] == ["story_missing"]   # 没有英文稿：不比
    write_en(ms)
    code, out = run(capsys, "skeleton", "check", "--para", "intro-02", "--config", str(config), "--paper", "x", "--json")
    issues = json.loads(out)["issues"]
    # intro-02：中文 3 句、英文 2 句（≤80%）提示；abs-01 中文 2 句、英文 2 句与 intro-01 不提示
    assert [(i["level"], i["code"], i.get("para")) for i in issues] == [
        ("info", "en_sentence_drop", "intro-02")]
    assert issues[0]["message"] == ("英文 2 句、中文 3 句：英文可能合并或删去了句子，核对衔接是否还在；"
                                    "骨架标了承接 / 要点的句：第 2 句（link “新方法”；要点 1）")
    assert code == 0                         # 只是 info


@pytest.mark.parametrize("old_sha", [None, "00000000"])
def test_stale_sentences_keep_errors_and_body_checks(paper, old_sha):
    _, ms = paper
    skel = filled(ms)
    intro = skel["sections"][1]
    intro["summary"] = True
    plan = intro["paras"][1]
    plan.update(zh="11111111", points=["一个要点"], sentences=[
        {"role": "证据", "link": "旧承接", "answers": ["Q2"], "cites": ["r1"]},
        {"role": "证据", "rel": "并列"},
        {"role": "证据", "rel": "并列"},
        {"role": "未知角色", "rel": "未知关系"},
        {"role": "解释"},
        {"role": "小结", "answers": ["Q1", "Q2"]},
    ])
    skel["questions"]["Q3"] = "解释"
    if old_sha is None:
        del plan["sentences_zh"]
    else:
        plan["sentences_zh"] = old_sha
    write_en(ms)
    sections, en = parse(ms / "zh" / "main.tex"), parse(ms / "main.tex", "en")
    issues = [i for i in sk.check(skel, sections, en) if i.get("para") == "intro-02"]
    assert {(i["level"], i["code"]) for i in issues} == {
        ("error", "unknown_role"), ("error", "unknown_rel"), ("warn", "stale"),
        ("info", "sentences_stale"), ("info", "en_sentence_drop"),
    }
    assert next(i["message"] for i in issues if i["code"] == "sentences_stale") == (
        f"句级骨架写于旧稿（指纹 {old_sha or '无'}），正文已改，改这段前先刷新")
    assert "旧承接" not in next(i["message"] for i in issues if i["code"] == "en_sentence_drop")
    plan["sentences_zh"] = next(p.sha for s in sections for p in s.paras if p.id == "intro-02")
    fresh = {i["code"] for i in sk.check(skel, sections, en) if i.get("para") == "intro-02"}
    assert {"sentence_count", "missing_rel", "no_claim_sentence", "list_only", "unframed_parallel",
            "point_missing", "extra_sentence", "question_mismatch"} <= fresh


def test_refresh_previews_and_writes_only_requested_paragraph(paper, capsys):
    config, ms = paper
    path = ms / "skeleton.yaml"
    original = filled(ms)
    old = original["sections"][1]["paras"][1]
    old["sentences"] = [
        {"hint": "它更快！", "role": "证据", "rel": "因此", "gist": "旧理由", "cites": ["r1"], "link": "旧计划", "point": 1, "answers": ["Q1"]},
        {"hint": "本句已删。", "role": "过渡", "gist": "旧句"},
    ]
    before = "# 保留文件说明\n" + yaml.safe_dump(original, allow_unicode=True, sort_keys=False)
    before = before.replace("- ref: 贡献", "\n# 保留两节之间的注释\n- ref: 贡献")
    path.write_text(before, encoding="utf-8")
    args = ("skeleton", "refresh", "--config", str(config), "--paper", "x", "--para", "intro-02")
    code, out = run(capsys, *args)
    assert code == 0 and "现有句级骨架" in out and "当前正文切句" in out and "│" in out
    assert "旧理由" in out and "hint: 我们提出新方法；" in out and "hint: 它更快！" in out
    assert path.read_text(encoding="utf-8") == before

    code, _ = run(capsys, *args, "--write")
    assert code == 0
    after = path.read_text(encoding="utf-8")
    assert after.split("  - id: intro-02\n")[0] == before.split("  - id: intro-02\n")[0]
    boundary = "\n# 保留两节之间的注释"
    assert after.split(boundary)[1] == before.split(boundary)[1]
    result = sk.load(path)["sections"][1]["paras"][1]
    assert result["sha"] == result["sentences_sha"] == old["zh"]
    assert len(result["sentences"]) == 3
    assert result["sentences"][0] == {"hint": "我们提出新方法；", "role": "", "gist": ""}
    assert result["sentences"][1] == old["sentences"][0]  # 匹配上的旧句整条保留（含 point、answers）

    source = ms / "zh" / "sections" / "intro.tex"
    source.write_text(source.read_text(encoding="utf-8").replace("它更快！", "它更稳！"), encoding="utf-8")
    code, _ = run(capsys, *args, "--write")
    same_count = sk.load(path)["sections"][1]["paras"][1]
    assert code == 0 and same_count["sha"] == same_count["sentences_sha"] != result["sha"]
    assert same_count["sentences"] == result["sentences"]


def test_refresh_rejects_inline_paragraph_list_before_writing(tmp_path):
    path = tmp_path / "skeleton.yaml"
    source = "sections:\n- ref: sec:demo\n  paras: [{id: demo-01}, {id: demo-02}]\n"
    path.write_text(source, encoding="utf-8")
    real = Para("demo-01", "demo.tex", 1, "这是示例句。", "zh")

    assert "当前正文切句" in sk.refresh(path, real, write=False)
    with pytest.raises(ValueError, match="paras 写成块列表"):
        sk.refresh(path, real, write=True)
    assert path.read_text(encoding="utf-8") == source


def test_check_en_skips_lists():
    zh = [Section("s", "节", 1, [Para("p", "a.tex", 1, "\\begin{itemize}\n\\item 预测。甲。\n\\item 更新。乙。\n\\end{itemize}")])]
    en = [Section("s", "S", 1, [Para("p", "a.tex", 1, "\\begin{itemize}\n\\item Prediction: a.\n\\item Update: b.\n\\end{itemize}", "en")])]
    issues: list = []
    sk._check_en({"sections": []}, zh, en, issues, set())
    assert issues == []


def test_blind_pack_and_compare_en(paper, capsys, tmp_path):
    config, ms = paper
    write_en(ms)
    code, out = run(capsys, "skeleton", "blind-pack", "--config", str(config), "--paper", "x", "--lang", "en")
    assert code == 0 and out.startswith("# 盲读阅读包（main，英文稿）") and "作答仍一律用中文写" in out
    assert "[intro-02] 〔1〕We propose a new method, and it is faster. 〔2〕See Section [编号]." in out
    assert "Code: 〔代码链接〕." in out and "### §1 Introduction\n" in out   # 宏与中文同样处理
    blocks = tmp_path / "blocks"
    code, _ = run(capsys, "skeleton", "blind-pack", "--config", str(config), "--paper", "x", "--lang", "en", "--out", str(blocks))
    assert "英文稿" in (blocks / "02-1.md").read_text(encoding="utf-8")

    skel = filled(ms)
    skel["sections"][1]["paras"][1]["sentences"][1]["link"] = "新方法"
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    reader = {"thesis": "新方法更快", "sections": [{"sec": "1", "takes": "", "gives": "方法"}],
              "paras": [{"id": "intro-02", "gist": "提出新方法", "from": "因此", "breaks": [{"sentence": 2, "why": "跳了"}],
                         "loose": ""}]}
    path = tmp_path / "reader.json"
    path.write_text(json.dumps(reader, ensure_ascii=False), encoding="utf-8")
    state = tmp_path / "state"
    code, out = run(capsys, "skeleton", "blind-compare", "--config", str(config), "--paper", "x", "--lang", "en",
                    "--reader", str(path), "--state-dir", str(state))
    out = blind.report(json.loads(Path(json.loads(out)["file"]).read_text()))
    assert code == 0 and out.startswith("# 盲读对照（main，英文稿）")
    assert "| intro-02 |" in out and "新方法 | 因此 / " in out          # 读者中文要点与中文骨架 claim 按段编号并排
    # 断裂句给英文原句；英文 2 句、骨架 3 句，句号对不上，不附骨架的 rel / link
    assert ("### intro-02 第 1→2 句（引言）\n- 读者：跳了\n- 前句：We propose a new method, and it is faster.\n"
            "- 后句：See Section [编号].\n\n") in out
    saved = json.loads((state / "x" / "skeleton" / "blind-main-en.json").read_text(encoding="utf-8"))
    assert saved["lang"] == "en" and not (state / "x" / "skeleton" / "blind-main.json").exists()
    body = r"We propose a new method, and it is faster. See Section~\ref{sec:intro}."
    assert saved["fingerprints"] == {"intro-02": fingerprint(body)}
    code, out = run(capsys, "skeleton", "check", "--config", str(config), "--paper", "x", "--state-dir", str(state), "--json")
    assert code == 0 and json.loads(out)["codes"] == {"story_missing": 1, "en_sentence_drop": 1}
    app = create_app(configmod.load(config), "x", state)
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        assert c.get("/api/papers/x/skeleton/blind?doc=main&lang=en").json()["report"] == saved
        assert c.get("/api/papers/x/skeleton/blind?doc=main").json() == {"report": None}
        assert [i["code"] for i in c.get("/api/papers/x/skeleton").json()["issues"]] == ["story_missing", "en_sentence_drop"]
@pytest.mark.parametrize("tail", ["    cites: [demo-a, demo-b]\n", "    cites: []\n", "    claim: |\n      试验说明。\n"])
def test_refresh_preserves_yaml_boundaries(tmp_path, tail):
    path = tmp_path / "skeleton.yaml"
    prefix = "sections:\n- ref: sec:demo\n  paras:\n  - id: demo-01\n"
    suffix = "  # 保留下一段\n  - id: demo-02\n"
    path.write_text(prefix + tail + suffix, encoding="utf-8")
    old = sk.load(path)["sections"][0]["paras"][0]
    real = Para("demo-01", "demo.tex", 1, "这是示例句。", "zh")

    sk.refresh(path, real, write=True)

    source = path.read_text(encoding="utf-8")
    assert source.startswith(prefix) and source.endswith(suffix)
    first, second = sk.load(path)["sections"][0]["paras"]
    assert first == {**old, "sha": real.sha}  # 没有句级计划：只换段指纹，不新建句块
    assert second == {"id": "demo-02"}
    if "cites" in old:
        assert tail in source



@pytest.mark.parametrize("sha", ["12345678", "01234567"])
def test_numeric_fingerprint_is_read_verbatim(tmp_path, sha):
    path = tmp_path / "skeleton.yaml"
    path.write_text(f"sections:\n- ref: s\n  paras:\n  - id: p\n    sha: {sha}\n    sentences_sha: {sha}\n    sentences:\n    - point: 1\n",
                    encoding="utf-8")
    p = sk.load(path)["sections"][0]["paras"][0]
    assert p["sha"] == p["sentences_sha"] == sha
    assert p["sentences"][0]["point"] == 1


def test_show_and_zoom_navigation(paper, capsys, monkeypatch):
    from marglot.ext.skeleton import zoom

    config, ms = paper
    skel = filled(ms)
    skel["sections"][1]["paras"][0]["cites"] = ["missing"]
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True))
    monkeypatch.setenv("MARGLOT_CALLER", "mcp")
    box = mcp.Toolbox(config)

    def query(action, **params):
        code, text = run(capsys, *box.argv("skeleton", dict(action=action, paper="x", **params)))
        assert code == 0
        return json.loads(text) if text.startswith("{") else text

    tree = query("show")
    assert "# 结果（sec:res） 0 段" in tree["text"] and "新方法" not in tree["text"]
    assert query("show", section="sec:res")["text"] == "# 结果（sec:res）\n"
    intro = query("show", section="sec:intro")
    assert "为什么" in intro["text"] and "intro-02" in intro["text"] and "intro-03" not in intro["text"]
    assert "见引言" not in intro["text"] and "见引言" in query("show", section="sec:intro", para="intro-02")["text"]
    first = json.loads(run(capsys, *box.argv(**intro["nextSteps"][0]))[1])
    assert "样本需要编号" in run(capsys, *box.argv(**first["nextSteps"][0]))[1]
    for view in ("claims", "question"):
        index = query("show", view=view)
        assert "sec:intro" in index["text"] and "res-01" in index["text"] and "结果一很快" not in index["text"]
        assert index["nextSteps"][0]["arguments"]["view"] == view
        selected = query("show", section="sec:intro", view=view)
        assert "跨节主场：res-01" in selected["text"] and "intro-02" in selected["text"]
        assert "新方法" not in selected["text"] and "结果一很快" not in selected["text"]
        assert "句2" not in selected["text"] and "句2" in query("show", view=view, section="sec:intro", para="intro-02")["text"]
        detail = json.loads(run(capsys, *box.argv(**selected["nextSteps"][0]))[1])
        assert "没有匹配" not in detail["text"]
        if view == "claims":
            assert "missing" in index["text"] and "## missing" in selected["text"]
    monkeypatch.setattr(zoom, "LIMIT", 1)
    directory = query("zoom")
    assert "sec:intro@2" in directory["text"] and directory["nextSteps"][0]["arguments"]["block"] == "front@1"
    block = query("zoom", level=1, block="sec:intro@2")
    assert block["nextSteps"][0]["arguments"]["block"] == "intro-02"
    assert query("zoom", level=2, block="intro-02")["nextSteps"][0]["arguments"]["level"] == 3
    assert query("zoom", block="全文").startswith("# 全文")


def test_check_drilldown_and_global_errors(paper, capsys, monkeypatch):
    config, ms = paper
    skel = filled(ms)
    intro = skel["sections"][1]
    intro["question"] = ""
    intro["paras"][0].update(home="r1", points=["一", "二", "三"])
    intro["paras"][1]["sentences"][1]["cites"] = ["dangling"]
    skel["sections"][4]["paras"][0]["id"] = "gone"
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True))
    monkeypatch.setattr("marglot.ext.skeleton.merges", lambda doc: {"intro-02": ["old"]})
    monkeypatch.setattr("marglot.ext.skeleton.churn", lambda *a: {"intro-02": 4})

    def check(*opts):
        code, out = run(capsys, "skeleton", "check", "--paper", "x", "--config", str(config), "--json", *opts)
        assert code == 1
        return json.loads(out)

    index = check()
    with TestClient(create_app(configmod.load(config), "x"), base_url="http://127.0.0.1") as client:
        issues = client.get("/api/papers/x/skeleton").json()["issues"]
    assert "issues" not in index
    assert index["codes"] == Counter(i["code"] for i in issues)
    assert {"merged_para", "many_points", "reread"} <= index["codes"].keys()
    assert {i["code"] for i in index["unassigned"]} >= {"story_missing", "duplicate_home"}
    assert all(i["message"] for i in index["unassigned"])
    for level, total in index["counts"].items():
        assert total == sum(row[level] for row in index["sections"].values()) + sum(
            i["level"] == level for i in index["unassigned"])
    for ref, counts in index["sections"].items():
        selected = check("--section", ref)
        assert selected["matched"] == sum(counts.values()) and selected["counts"] == index["counts"]
        for issue in selected["issues"]:
            assert ("message" in issue) == ("para" not in issue)
    detail = check("--section", "sec:res-detail")
    assert {i["para"] for i in detail["issues"]} >= {"gone", "res-01"}
    empty = check("--section", "sec:res", "--para", "res-01")
    assert empty["matched"] == 0 and empty["nextSteps"][0]["arguments"]["action"] == "check"
    box = mcp.Toolbox(config)
    selected = json.loads(run(capsys, *box.argv(**index["nextSteps"][0]))[1])
    first = json.loads(run(capsys, *box.argv(**selected["nextSteps"][0]))[1])
    assert first["matched"] and all(i["message"] for i in first["issues"])
    paragraph = check("--para", "intro-02")
    assert paragraph["issues"] == [i for i in issues if i.get("para") == "intro-02"]
    assert any(i.get("sentence") == 2 for i in paragraph["issues"])


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_saved_comparison_without_manuscript(paper, tmp_path, capsys, monkeypatch, lang):
    from marglot.ext import skeleton

    config, ms = paper
    if lang == "en":
        write_en(ms)
    state = tmp_path / "state"
    common = ["--paper", "x", "--state-dir", str(state), "--config", str(config), "--lang", lang]
    args = ["skeleton", "blind-compare", *common]
    monkeypatch.setenv("MARGLOT_CALLER", "mcp")
    code, out = run(capsys, *args)
    assert code == 2 and "--reader reader.json" in out
    assert json.loads(out)["nextSteps"] == [{"name": "skeleton", "arguments": {"action": "help", "topic": "blind-compare"}}]
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(filled(ms)))
    reader = tmp_path / "reader.json"
    reader.write_text(json.dumps({"sections": [{"sec": "1", "title": "同名", "takes": "甲"},
                                               {"sec": "0", "title": "同名", "takes": "乙"}],
                                  "paras": [{"id": "intro-02", "breaks": [{"sentence": 2, "why": "跳跃"}]},
                                            {"id": "intro-01", "loose": "散"}]}))
    calls = []

    def track(fn):
        def call(*a, **kw):
            calls.append(fn.__name__)
            return fn(*a, **kw)
        return call

    monkeypatch.setattr(blind, "merge", track(blind.merge))
    monkeypatch.setattr(blind, "compare", track(blind.compare))
    monkeypatch.setattr(skeleton, "write_blind", track(skeleton.write_blind))
    code, out = run(capsys, *args, "--reader", str(reader))
    assert code == 0 and calls == ["merge", "compare", "write_blind"]
    index = json.loads(out)
    assert index["paragraphs"] == {"intro-02": [0, 1, 0], "intro-01": [0, 0, 1]}
    assert index["nextSteps"][0]["arguments"]["lang"] == lang and "reader" not in str(index["nextSteps"])
    if lang == "zh":
        assert run(capsys, "skeleton", "dismiss", *common, "--para", "intro-02/2", "--reason", "已交代")[0] == 0
    calls.clear()
    saved = skeleton.blind_file(state / "x", "main", lang)
    before = saved.read_bytes()
    (ms / "skeleton.yaml").unlink()
    monkeypatch.setattr(sk, "parse_doc", lambda *a: pytest.fail("回读解析现稿"))
    box = mcp.Toolbox(config, state_dir=state)
    sec = json.loads(run(capsys, *args, "--section", "sec:intro")[1])
    assert [s["reader_takes"] for s in sec["sections"]] == ["甲"] and "paras" not in sec
    detail = json.loads(run(capsys, *box.argv(**index["nextSteps"][0]))[1])
    assert detail["paras"] == [] and "nextSteps" not in detail
    assert detail["fingerprints"]["intro-02"] and detail["breaks"] == json.loads(before)["breaks"]
    if lang == "zh":
        assert detail["breaks"][0]["dismissed"] == "已交代"
    assert not calls and saved.read_bytes() == before


@pytest.mark.parametrize("action", ["extract", "blind-pack"])
def test_artifacts_pipe_terminal_file(paper, tmp_path, action):
    config, ms = paper
    cmd = [sys.executable, "-m", "marglot", "skeleton", action, "--config", config, "--paper", "x"]
    if action == "extract":
        cmd.append("--sentences")
    sections = parse(ms / "zh/main.tex")
    expected = sk.extract(sections, "main", sentences=True) if action == "extract" else blind.pack(sections, "main")
    assert subprocess.check_output(cmd) == expected.encode()
    if hasattr(os, "openpty"):
        master, slave = os.openpty()
        try:
            subprocess.run(cmd, stdout=slave, check=True)
            catalog = os.read(master, 8192).decode()
            assert "sec:intro" in catalog and "下一步 python -m marglot skeleton" in catalog
            assert "样本需要编号" not in catalog and "reader.json" not in catalog
        finally:
            os.close(master)
            os.close(slave)
    src = ms / "zh/sections/intro.tex"
    src.write_text(INTRO.replace("贡献一。", "重复的短句。" * 2200))
    sections = parse(ms / "zh/main.tex")
    large = (sk.extract(sections, "main", sentences=True) if action == "extract" else blind.pack(sections, "main")).encode()
    pipe = subprocess.run(cmd, capture_output=True)
    assert len(large) > 32768 and pipe.returncode == 3 and not pipe.stdout
    assert str(len(large)).encode() in pipe.stderr and b"--section" in pipe.stderr
    dest = tmp_path / "artifact"
    with dest.open("wb") as f:
        subprocess.run(cmd, stdout=f, check=True)
    assert dest.read_bytes() == large


def test_skeleton_stdio_artifacts_and_views(paper, tmp_path):
    config, ms = paper
    cmd = [sys.executable, "-m", "marglot", "mcp", "--config", config, "--state-dir", tmp_path / "state"]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        def call(action, **params):
            params = {"name": "skeleton", "arguments": {"action": action, "paper": "x", **params}}
            proc.stdin.write(json.dumps(dict(jsonrpc="2.0", id=1, method="tools/call", params=params)) + "\n")
            proc.stdin.flush()
            response = json.loads(proc.stdout.readline())["result"]
            assert not response["isError"], response
            return response["content"][0]["text"]

        def follow(output):
            return call(**json.loads(output)["nextSteps"][0]["arguments"])

        catalog = call("extract", sentences=True)
        assert "sec:intro 引言 2 段 5 句" in catalog and "hint" not in catalog
        assert yaml.safe_load(follow(catalog))["sections"][0]["ref"] == "front"
        selected = yaml.safe_load(call("extract", section="sec:intro", para="intro-02", sentences=True))
        (sec,) = selected["sections"]
        (para,) = sec["paras"]
        assert para["id"] == "intro-02" and para["sentences_sha"] == para["sha"] == filled(ms)["sections"][1]["paras"][1]["zh"]
        assert para["sentences"][1]["hint"] == "它更快！"
        skel = filled(ms)
        skel["thesis"] = "不可透露的主旨"
        (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel))
        for view, marker in (("question", "Q1"), ("claims", "cost")):
            index = call("show", view=view)
            assert marker in index and marker in follow(index)
        index = call("blind-pack")
        assert "sec:intro" in index and "不可透露的主旨" not in index
        block = follow(index)
        out = tmp_path / "blocks"
        listing = call("blind-pack", out=str(out))
        assert block == (out / listing.split()[0]).read_text() and "不可透露的主旨" not in block
        assert "没有需要重读的段" in call("blind-pack", reread=True)


def test_selected_blind_block_and_reread(paper, tmp_path, capsys, monkeypatch):
    config, ms = paper
    write_en(ms)
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(filled(ms)))
    monkeypatch.setenv("MARGLOT_CALLER", "mcp")
    monkeypatch.setattr("marglot.ext.skeleton.churn", lambda *a: {"intro-02": 3})
    monkeypatch.setattr(blind, "LIMIT", 1)
    args = ["skeleton", "blind-pack", "--config", str(config), "--paper", "x", "--lang", "en", "--reread"]
    directory = json.loads(run(capsys, *args)[1])
    target = directory["nextSteps"][0]
    assert "1@2" in directory["text"] and "前置" not in directory["text"]
    assert target["arguments"]["lang"] == "en" and target["arguments"]["reread"] and "out" not in target["arguments"]
    out = tmp_path / "blocks"
    assert run(capsys, *args, "--out", str(out))[0] == 0
    assert run(capsys, *mcp.Toolbox(config).argv(**target))[1] == (out / "01-1-1.md").read_text()
    assert run(capsys, *args, "--block", "1@2")[1] == (out / "02-1-2.md").read_text()


# ---------------------------------------------------------------------------- 对象清单与角色—章节匹配

INVENTORY_TEX = r"""\documentclass{article}
\begin{document}
\section{引言}
\label{sec:intro}
%%¶ intro-01
引言同时提到四状态模型与 40 维系统，总结性节不参与对象与角色检查。

\section{实验设置}
\label{sec:setup}
%%¶ setup-01
主体系统是四状态线性模型，在 15 个训练族上评测。

%%¶ setup-02
另设基准集 B9，但在结果中尚未用到。

%%¶ tab-data
\begin{table*}[!t]
\centering
\caption{各数据集概览}
\label{tab:data}
\begin{notetabular}{ll}
\toprule
数据集 & 说明\\
\midrule
四状态线性模型 & 二维线性量测\\
Lorenz-96 & \begin{tabular}[t]{@{}l@{}}40 维非线性\\15 族\end{tabular}\\
\bottomrule
\end{notetabular}
\end{table*}

\section{实验结果}
\label{sec:results}
%%¶ res-01
四状态模型在全部场景上均优于中位数，四状态模型发散最少。

\subsection{泛化性}
\label{sec:q2}
%%¶ res-q2
\subsubsection{高维系统}
\label{sec:q2-l96}
%%¶ res-40
本段混写 40\,维系统 的数据、训练与对照设定。

%%¶ res-42
在 lorenz-96 上，40维系统 的中位数最低，40 维 系统发散最少。
\end{document}
"""


def _write_inventory_paper(root: Path, tex: str = INVENTORY_TEX):
    zh = root / "2026-inv" / "manuscript-ieee" / "zh"
    zh.mkdir(parents=True)
    (zh / "main.tex").write_text(tex, encoding="utf-8")
    cfg = root / "config.toml"
    cfg.write_text(
        f'repo = "{root}"\n[[papers]]\nid = "inv"\ndir = "2026-inv"\nmanuscript = "manuscript-ieee"\n',
        encoding="utf-8",
    )
    return cfg, zh.parent


def _inventory_skel(ms: Path, *, explicit_kinds: bool = True, l96_rank: str = "primary") -> dict:
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    sec_intro = {"ref": "sec:intro", "title": "引言", "level": "section", "summary": True,
                 "question": "背景", "answer": "引入",
                 "paras": [{"id": "intro-01", "zh": shas["intro-01"], "role": "结果", "claim": "引言概览"}]}
    sec_setup = {"ref": "sec:setup", "title": "实验设置", "level": "section",
                 "question": "实验如何设置", "answer": "四状态与 B9",
                 "paras": [
                     {"id": "setup-01", "zh": shas["setup-01"], "role": "设定", "claim": "四状态模型设定"},
                     {"id": "setup-02", "zh": shas["setup-02"], "role": "设定", "claim": "B9 设定"},
                 ]}
    sec_res = {"ref": "sec:results", "title": "实验结果", "level": "section",
               "question": "结果如何", "answer": "全面领先",
               "paras": [{"id": "res-01", "zh": shas["res-01"], "role": "结果", "claim": "四状态结果"}]}
    sec_q2 = {"ref": "sec:q2", "title": "泛化性", "level": "subsection", "paras": []}
    sec_l96 = {"ref": "sec:q2-l96", "title": "高维系统", "level": "subsubsection",
               "question": "高维表现", "answer": "高维领先",
               "paras": [
                   {"id": "res-40", "zh": shas["res-40"], "role": "设定", "claim": "高维数据训练对照设定"},
                   {"id": "res-42", "zh": shas["res-42"], "role": "结果", "claim": "高维系统结果",
                    "sentences_zh": shas["res-42"],
                    "sentences": [{"role": "主张", "gist": "lorenz-96 精度最高"}]},
               ]}
    if explicit_kinds:
        sec_intro["kind"] = "intro"
        sec_setup["kind"] = "setup"
        sec_res["kind"] = "results"
    return {
        "schema": sk.SCHEMA,
        "doc": "main",
        "thesis": "主旨",
        "questions": {"Q1": "精度"},
        "objects": [
            {"id": "four", "kind": "system", "name": "四状态线性模型",
             "aliases": ["四状态模型", "4-state"], "rank": "primary", "table": "tab:data"},
            {"id": "l96", "kind": "system", "name": "Lorenz-96",
             "aliases": ["40 维系统", "40 维非线性"], "rank": l96_rank, "table": "tab:data"},
            {"id": "b9", "kind": "dataset", "name": "B9", "aliases": ["基准集 B9"], "rank": "secondary"},
        ],
        "sections": [sec_intro, sec_setup, sec_res, sec_q2, sec_l96],
    }


def test_inventory_background_case_triggers_and_clears(tmp_path):
    """复现背景案例：两个系统（一个只在表与结果节出现）、结果节混入设定段；修复后全部消警。"""
    _, ms = _write_inventory_paper(tmp_path)
    sections = parse(ms / "zh" / "main.tex")
    skel = _inventory_skel(ms, explicit_kinds=True)
    issues = sk.check(skel, sections)
    by_code = {i["code"]: [x for x in issues if x["code"] == i["code"]] for i in issues}

    # 1. Lorenz-96 在结果节出现但未在 setup 交代 → object_used_before_setup (warn, para 定位)
    assert len(by_code["object_used_before_setup"]) == 1
    u = by_code["object_used_before_setup"][0]
    assert u["level"] == "warn" and u["object"] == "l96" and u["para"] == "res-40"
    assert "推断" not in u["message"]

    # 2. Lorenz-96 在表 tab:data 单元格中但 setup 正文未交代 → object_table_only (warn, section 定位)
    assert len(by_code["object_table_only"]) == 1
    t = by_code["object_table_only"][0]
    assert t["level"] == "warn" and t["object"] == "l96" and t["section"] == "sec:setup"

    # 3. B9 在 setup 交代了但 results/analysis 未使用 → object_setup_unused (info, para 定位)
    assert len(by_code["object_setup_unused"]) == 1
    s = by_code["object_setup_unused"][0]
    assert s["level"] == "info" and s["object"] == "b9" and s["para"] == "setup-02"

    # 4. 两个 primary 系统：four 在 section(sec:results)，l96 在 subsubsection(sec:q2-l96) → object_rank_mismatch
    assert len(by_code["object_rank_mismatch"]) == 1
    r = by_code["object_rank_mismatch"][0]
    assert r["level"] == "info" and r["object"] == "l96" and r["section"] == "sec:q2-l96"

    # 5. 结果节里的设定段 res-40 → role_in_results (warn)；引言虽有 role=结果 但 summary: true 不报
    assert [i["para"] for i in by_code["role_in_results"]] == ["res-40"]
    assert by_code["role_in_results"][0]["level"] == "warn"
    assert "result_in_setup" not in by_code
    assert "mixed_setup_para" not in by_code

    # 修复对象与角色问题：在 setup 补交代 Lorenz-96、在 results 用到 B9、将 l96 标为 secondary、把 res-40 改为结果段
    fixed_tex = INVENTORY_TEX.replace(
        "主体系统是四状态线性模型，在 15 个训练族上评测。",
        "主体系统是四状态线性模型与 40 维系统，在 15 个训练族上评测。",
    ).replace(
        "四状态模型在全部场景上均优于中位数，四状态模型发散最少。",
        "四状态模型在全部场景与基准集 B9 上均优于中位数，四状态模型发散最少。",
    )
    (ms / "zh" / "main.tex").write_text(fixed_tex, encoding="utf-8")
    fixed_sections = parse(ms / "zh" / "main.tex")
    fixed_skel = _inventory_skel(ms, explicit_kinds=True, l96_rank="secondary")
    fixed_skel["sections"][-1]["paras"][0]["role"] = "结果"
    # res-40 无句级骨架、正文仍是设定文字：仅改 role 仍会触发 mixed_setup_para
    assert any(i["code"] == "mixed_setup_para" and i["para"] == "res-40" for i in sk.check(fixed_skel, fixed_sections))
    fixed_tex = fixed_tex.replace("本段混写 40\\,维系统 的数据、训练与对照设定。", "40\\,维系统 在全部场景上误差最低。")
    (ms / "zh" / "main.tex").write_text(fixed_tex, encoding="utf-8")
    fixed_sections = parse(ms / "zh" / "main.tex")
    fixed_skel = _inventory_skel(ms, explicit_kinds=True, l96_rank="secondary")
    fixed_skel["sections"][-1]["paras"][0]["role"] = "结果"
    fixed_codes = {i["code"] for i in sk.check(fixed_skel, fixed_sections)}
    assert not (fixed_codes & {
        "object_used_before_setup", "object_table_only", "object_setup_unused",
        "object_rank_mismatch", "role_in_results", "result_in_setup", "mixed_setup_para",
    })


def test_object_used_before_setup_order_and_same_level_rank(tmp_path):
    """results 出现在 setup 之前时也报 object_used_before_setup；同层级 primary 不报 rank_mismatch。"""
    tex = r"""\documentclass{article}
\begin{document}
\section{先看结果}
\label{sec:res-a}
%%¶ p1
甲系统表现极佳。

\section{另一结果}
\label{sec:res-b}
%%¶ p2
乙系统表现极佳。

\section{实验设置}
\label{sec:setup}
%%¶ p3
甲系统与乙系统的实验设置如下。
\end{document}
"""
    _, ms = _write_inventory_paper(tmp_path, tex)
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    skel = {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "主旨", "questions": {"Q1": "q"},
        "objects": [
            {"id": "a", "kind": "system", "name": "甲系统", "aliases": ["甲系统"]},
            {"id": "b", "kind": "system", "name": "乙系统", "aliases": ["乙系统"]},
        ],
        "sections": [
            {"ref": "sec:res-a", "title": "先看结果", "level": "section", "kind": "results",
             "question": "q", "answer": "a", "paras": [{"id": "p1", "zh": shas["p1"], "role": "结果", "claim": "c"}]},
            {"ref": "sec:res-b", "title": "另一结果", "level": "section", "kind": "results",
             "question": "q", "answer": "a", "paras": [{"id": "p2", "zh": shas["p2"], "role": "结果", "claim": "c"}]},
            {"ref": "sec:setup", "title": "实验设置", "level": "section", "kind": "setup",
             "question": "q", "answer": "a", "paras": [{"id": "p3", "zh": shas["p3"], "role": "设定", "claim": "c"}]},
        ],
    }
    issues = sk.check(skel, sections)
    early = [i for i in issues if i["code"] == "object_used_before_setup"]
    assert {i["object"] for i in early} == {"a", "b"}
    assert all("早于 setup 节" in i["message"] for i in early)
    assert not any(i["code"] == "object_rank_mismatch" for i in issues)


def test_section_kind_inference_and_role_checks(tmp_path):
    """未写 kind 时按段 role 多数票推断并在 issue 注明“推断”；验证 result_in_setup 与 mixed_setup_para。"""
    tex = r"""\documentclass{article}
\begin{document}
\section{设置}
\label{sec:setup}
%%¶ s1
设定一。
%%¶ s2
设定二。
%%¶ s3
这里提前写了结果。

\section{结果}
\label{sec:res}
%%¶ r1
结果一。
%%¶ r2
结果二。
%%¶ r3
这里写了方法细节。
%%¶ r4
第一句。第二句。第三句。
%%¶ r5
第一句。第二句。
\end{document}
"""
    _, ms = _write_inventory_paper(tmp_path, tex)
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    skel = {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "主旨", "questions": {"Q1": "q"},
        "sections": [
            {"ref": "sec:setup", "title": "设置", "level": "section", "question": "q", "answer": "a",
             "paras": [
                 {"id": "s1", "zh": shas["s1"], "role": "设定", "claim": "c"},
                 {"id": "s2", "zh": shas["s2"], "role": "设定", "claim": "c"},
                 {"id": "s3", "zh": shas["s3"], "role": "结果", "claim": "c"},
             ]},
            {"ref": "sec:res", "title": "结果", "level": "section", "question": "q", "answer": "a",
             "paras": [
                 {"id": "r1", "zh": shas["r1"], "role": "结果", "claim": "c"},
                 {"id": "r2", "zh": shas["r2"], "role": "结果", "claim": "c"},
                 {"id": "r3", "zh": shas["r3"], "role": "方法", "claim": "c"},
                 {"id": "r4", "zh": shas["r4"], "role": "结果", "claim": "c", "sentences_zh": shas["r4"],
                  "sentences": [
                      {"role": "框架", "gist": "交代 dataset 生成与划分"},
                      {"role": "证据", "rel": "展开", "gist": "说明训练种子与 baseline 参数"},
                      {"role": "主张", "rel": "因此", "gist": "精度领先"},
                  ]},
                 {"id": "r5", "zh": shas["r5"], "role": "结果", "claim": "c", "sentences_zh": shas["r5"],
                  "sentences": [
                      {"role": "框架", "gist": "说明训练配置"},
                      {"role": "主张", "rel": "因此", "gist": "误差下降一半"},
                  ]},
             ]},
        ],
    }
    issues = sk.check(skel, sections)
    in_setup = [i for i in issues if i["code"] == "result_in_setup"]
    in_res = [i for i in issues if i["code"] == "role_in_results"]
    mixed = [i for i in issues if i["code"] == "mixed_setup_para"]

    assert len(in_setup) == 1 and in_setup[0]["para"] == "s3" and "推断" in in_setup[0]["message"]
    assert len(in_res) == 1 and in_res[0]["para"] == "r3" and "推断" in in_res[0]["message"]
    # r4 为 2/3 像设定（>50%）应触发；r5 为 1/2（=50%）不触发
    assert len(mixed) == 1 and mixed[0]["level"] == "info" and mixed[0]["para"] == "r4"


def test_inventory_cli_suggest_json_and_mcp(tmp_path, capsys):
    """验证 skeleton inventory 的文本 / --json / --suggest（不写文件）及 MCP 同步。"""
    cfg, ms = _write_inventory_paper(tmp_path)
    skel_path = ms / "skeleton.yaml"

    # --suggest 不需要 skeleton.yaml，且绝不创建或改写它
    code, out = run(capsys, "skeleton", "inventory", "--config", str(cfg), "--paper", "inv", "--suggest")
    assert code == 0 and not skel_path.exists()
    assert "tab:data" in out and "Lorenz-96" in out and "四状态线性模型" in out
    assert "sec:setup" in out and "sec:q2-l96" in out

    code, out_json = run(capsys, "skeleton", "inventory", "--config", str(cfg), "--paper", "inv", "--suggest", "--json")
    assert code == 0
    sdata = json.loads(out_json)
    assert sdata["tables"][0]["label"] == "tab:data"
    assert sdata["tables"][0]["items"] == ["四状态线性模型", "Lorenz-96"]
    assert any(s["ref"] == "sec:q2-l96" and s["level"] == "subsubsection" for s in sdata["sections"])

    # 写入骨架后运行 inventory（文本与 JSON）
    skel_path.write_text(yaml.safe_dump(_inventory_skel(ms), allow_unicode=True, sort_keys=False), encoding="utf-8")
    before_bytes = skel_path.read_bytes()

    code, text = run(capsys, "skeleton", "inventory", "--config", str(cfg), "--paper", "inv")
    assert code == 0
    assert "四状态线性模型" in text and "Lorenz-96" in text and "tab:data ✓" in text
    assert "sec:q2-l96(res-40)" in text

    code, inv_json = run(capsys, "skeleton", "inventory", "--config", str(cfg), "--paper", "inv", "--json")
    assert code == 0
    idata = json.loads(inv_json)
    by_id = {o["id"]: o for o in idata["objects"]}
    assert by_id["l96"]["counts_by_kind"]["results"] == 4  # res-40 的 40\,维系统 + res-42 的 3 处变体
    assert by_id["l96"]["counts_by_kind"].get("setup", 0) == 0
    assert by_id["l96"]["in_table"] is True
    assert by_id["l96"]["main_results"]["ref"] == "sec:q2-l96"
    assert skel_path.read_bytes() == before_bytes

    # MCP 同步调用
    box = mcp.Toolbox(cfg, state_dir=tmp_path / "state")
    assert "inventory" in box.groups["skeleton"]
    res = box.call("skeleton", {"action": "inventory", "paper": "inv", "suggest": True, "json": True})
    assert not res["isError"]
    assert json.loads(res["content"][0]["text"])["tables"][0]["label"] == "tab:data"


def test_inventory_math_delimiter_normalization(tmp_path):
    """数学定界符、薄空格与花括号不拆断对象别名（如 $2+39+13=54$ 个配置）。"""
    tex = r"""\documentclass{article}
\begin{document}
\section{实验设置}
\label{sec:setup}
%%¶ setup-12
前三类合计 $2+39+13=54$ 个配置，另有 \(12\)~组{对照} 与 54\,个配置 说明。

\section{实验结果}
\label{sec:res}
%%¶ res-01
在 54 个配置和 12 组对照上均领先。
\end{document}
"""
    _, ms = _write_inventory_paper(tmp_path, tex)
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    skel = {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "t", "questions": {"Q1": "q"},
        "objects": [
            {"id": "cfg54", "kind": "baseline", "name": "54 个配置", "aliases": ["54 个对照配置"]},
            {"id": "grp12", "kind": "baseline", "name": "12 组对照"},
        ],
        "sections": [
            {"ref": "sec:setup", "title": "实验设置", "level": "section", "kind": "setup", "question": "q", "answer": "a",
             "paras": [{"id": "setup-12", "zh": shas["setup-12"], "role": "设定", "claim": "c"}]},
            {"ref": "sec:res", "title": "实验结果", "level": "section", "kind": "results", "question": "q", "answer": "a",
             "paras": [{"id": "res-01", "zh": shas["res-01"], "role": "结果", "claim": "c"}]},
        ],
    }
    issues = sk.check(skel, sections)
    assert not any(i["code"] == "object_used_before_setup" for i in issues)
    data = json.loads(sk.inventory.format_inventory(skel, sections, as_json=True, chains_fn=sk.chains, depth_fn=sk.depth))
    by_id = {o["id"]: o for o in data["objects"]}
    assert by_id["cfg54"]["counts_by_kind"]["setup"] == 2
    assert by_id["grp12"]["counts_by_kind"]["setup"] == 1


def test_mixed_setup_para_without_sentences_and_patterns(tmp_path):
    """无句级骨架时按正文句子判断 mixed_setup_para，并识别 200 条×100 步与中英文设置词。"""
    tex = r"""\documentclass{article}
\begin{document}
\section{实验结果}
\label{sec:res}
%%¶ r-zh
测试采用 200 条×100 步轨迹。每次重复 5 次并固定种子，迭代上限为 50 轮。精度提升明显。

%%¶ r-en
We use batch size 64 and learning rate 1e-3 for 20 epochs. We run 50 iterations with 3 repeats and 5 seeds. Accuracy improves.

%%¶ r-mix-ok
批大小设为 32，学习率为 1e-4。误差降低一半。发散次数为零。

%%¶ r-stale
采用 200 条×100 步轨迹。迭代上限 50 轮。
\end{document}
"""
    _, ms = _write_inventory_paper(tmp_path, tex)
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    skel = {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "t", "questions": {"Q1": "q"},
        "sections": [{
            "ref": "sec:res", "title": "实验结果", "level": "section", "kind": "results", "question": "q", "answer": "a",
            "paras": [
                {"id": "r-zh", "zh": shas["r-zh"], "role": "结果", "claim": "c"},
                {"id": "r-en", "zh": shas["r-en"], "role": "结果", "claim": "c"},
                {"id": "r-mix-ok", "zh": shas["r-mix-ok"], "role": "结果", "claim": "c"},
                {"id": "r-stale", "zh": shas["r-stale"], "role": "结果", "claim": "c",
                 "sentences_zh": "00000000", "sentences": [{"role": "主张", "gist": "设定种子与迭代"}]},
            ],
        }],
    }
    mixed = [i for i in sk.check(skel, sections) if i["code"] == "mixed_setup_para"]
    assert {i["para"] for i in mixed} == {"r-zh", "r-en"}
    assert all("正文" in i["message"] for i in mixed)


def test_object_scope_undefined_per_system(tmp_path):
    """指标/other 的 per 检查：每个目标系统需在 setup 或 method 节与指标同段出现。"""
    tex = r"""\documentclass{article}
\begin{document}
\section{实验设置}
\label{sec:setup}
%%¶ setup-04
四状态线性模型末 50 步位置 RMSE 超过 100\,m 记为发散。

%%¶ setup-18
Lorenz-96 系统取 $F=8$，以四阶 RK 积分。

\section{方法}
\label{sec:method}
%%¶ meth-01
四状态线性模型和 Lorenz-96 均计时统计。

\section{实验结果}
\label{sec:res}
%%¶ res-01
四状态线性模型与 Lorenz-96 的发散和计时统计均显著更优。
\end{document}
"""
    _, ms = _write_inventory_paper(tmp_path, tex)
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    skel = {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "t", "questions": {"Q1": "q"},
        "objects": [
            {"id": "four", "kind": "system", "name": "四状态线性模型", "per": ["l96"]},  # system 写 per 不检查
            {"id": "l96", "kind": "system", "name": "Lorenz-96"},
            {"id": "diverge", "kind": "metric", "name": "发散", "per": ["four", "l96"]},
            {"id": "timing", "kind": "other", "name": "计时统计", "per": ["four", "l96"]},
        ],
        "sections": [
            {"ref": "sec:setup", "title": "实验设置", "level": "section", "kind": "setup", "question": "q", "answer": "a",
             "paras": [{"id": "setup-04", "zh": shas["setup-04"], "role": "设定", "claim": "c"},
                       {"id": "setup-18", "zh": shas["setup-18"], "role": "设定", "claim": "c"}]},
            {"ref": "sec:method", "title": "方法", "level": "section", "kind": "method", "question": "q", "answer": "a",
             "paras": [{"id": "meth-01", "zh": shas["meth-01"], "role": "方法", "claim": "c"}]},
            {"ref": "sec:res", "title": "实验结果", "level": "section", "kind": "results", "question": "q", "answer": "a",
             "paras": [{"id": "res-01", "zh": shas["res-01"], "role": "结果", "claim": "c"}]},
        ],
    }
    undef = [i for i in sk.check(skel, sections) if i["code"] == "object_scope_undefined"]
    assert len(undef) == 1
    assert undef[0]["level"] == "warn"
    assert undef[0]["message"] == "指标 发散 在系统 Lorenz-96 上没有交代定义"
    assert undef[0]["object"] == "diverge" and undef[0]["section"] == "sec:setup"

    # 在 Lorenz-96 设置段补写“分量 MSE>9”定义发散后消警
    fixed_tex = tex.replace("以四阶 RK 积分。", "以四阶 RK 积分；分量 MSE>9 记为发散。")
    (ms / "zh" / "main.tex").write_text(fixed_tex, encoding="utf-8")
    fixed_sections = parse(ms / "zh" / "main.tex")
    assert not any(i["code"] == "object_scope_undefined" for i in sk.check(skel, fixed_sections))


def test_object_coverage_imbalance(tmp_path):
    """同 kind primary 对象在 setup+method 段数比值 >=4 且最少 <=2 时报 object_coverage_imbalance。"""
    def run_case(n_a: int, n_b: int, rank_b: str = "primary"):
        paras_tex = "\n".join(
            [f"%%¶ s-a{k}\n甲系统设定 {k}。" for k in range(n_a)]
            + [f"%%¶ s-b{k}\n乙系统设定 {k}。" for k in range(n_b)]
        )
        tex = f"\\documentclass{{article}}\n\\begin{{document}}\n\\section{{设置}}\n\\label{{sec:setup}}\n{paras_tex}\n\\end{{document}}\n"
        _, ms = _write_inventory_paper(tmp_path / f"{n_a}_{n_b}_{rank_b}", tex)
        sections = parse(ms / "zh" / "main.tex")
        shas = {p.id: p.sha for s in sections for p in s.paras}
        skel = {
            "schema": sk.SCHEMA, "doc": "main", "thesis": "t", "questions": {"Q1": "q"},
            "objects": [
                {"id": "a", "kind": "system", "name": "甲系统", "rank": "primary"},
                {"id": "b", "kind": "system", "name": "乙系统", "rank": rank_b},
            ],
            "sections": [{"ref": "sec:setup", "title": "设置", "level": "section", "kind": "setup", "question": "q", "answer": "a",
                          "paras": [{"id": p.id, "zh": shas[p.id], "role": "设定", "claim": "c"} for s in sections for p in s.paras]}],
        }
        return [i for i in sk.check(skel, sections) if i["code"] == "object_coverage_imbalance"]

    hit_4_1 = run_case(4, 1)
    assert len(hit_4_1) == 1 and hit_4_1[0]["level"] == "info"
    assert "甲系统 4 段" in hit_4_1[0]["message"] and "乙系统 1 段" in hit_4_1[0]["message"]
    assert len(run_case(8, 2)) == 1
    assert run_case(3, 1) == []      # 比值 < 4
    assert run_case(12, 3) == []     # 最少 > 2
    assert run_case(4, 1, rank_b="secondary") == []  # secondary 不参与


def test_summary_sections_display_kind_and_table_opt_in(tmp_path):
    """summary 节在 inventory 表按 kind/标题推断/summary 归类且不参与检查；未写 table 不显示 ✗。"""
    tex = r"""\documentclass{article}
\begin{document}
%%¶ front-01
摘要提到甲模型。

\section{Introduction}
\label{sec:intro}
%%¶ intro-01
引言提到甲模型。

\section{结论}
\label{sec:concl}
%%¶ concl-01
结论提到甲模型。

\section{全文总览}
\label{sec:ov}
%%¶ ov-01
总览提到甲模型。

\section{带显式类型的综述}
\label{sec:custom}
%%¶ custom-01
这里提到甲模型。

\section{实验设置}
\label{sec:setup}
%%¶ setup-01
设置提到甲模型。

%%¶ tab-1
\begin{table}[!t]
\caption{概览}\label{tab:one}
\begin{tabular}{ll}
\toprule
对象 & 说明\\
\midrule
乙模型 & 仅出现在表中\\
\bottomrule
\end{tabular}
\end{table}

\section{实验结果}
\label{sec:res}
%%¶ res-01
结果提到甲模型与乙模型。
\end{document}
"""
    _, ms = _write_inventory_paper(tmp_path, tex)
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    skel = {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "t", "questions": {"Q1": "q"},
        "objects": [
            {"id": "a", "kind": "system", "name": "甲模型", "table": "tab:one"},  # 显式写 table 但不在表中 → ✗
            {"id": "b", "kind": "system", "name": "乙模型"},                      # 未写 table → 不核对、不显示 ✗、不报 object_table_only
        ],
        "sections": [
            {"ref": "front", "title": "前置", "level": "section", "summary": True, "question": "q", "answer": "a",
             "paras": [{"id": "front-01", "zh": shas["front-01"], "role": "总结", "claim": "c"}]},
            {"ref": "sec:intro", "title": "Introduction", "level": "section", "summary": True, "question": "q", "answer": "a",
             "paras": [{"id": "intro-01", "zh": shas["intro-01"], "role": "结果", "claim": "c"}]},
            {"ref": "sec:concl", "title": "结论", "level": "section", "summary": True, "question": "q", "answer": "a",
             "paras": [{"id": "concl-01", "zh": shas["concl-01"], "role": "设定", "claim": "c"}]},
            {"ref": "sec:ov", "title": "全文总览", "level": "section", "summary": True, "question": "q", "answer": "a",
             "paras": [{"id": "ov-01", "zh": shas["ov-01"], "role": "设定", "claim": "c"}]},
            {"ref": "sec:custom", "title": "带显式类型的综述", "level": "section", "summary": True, "kind": "discussion",
             "question": "q", "answer": "a", "paras": [{"id": "custom-01", "zh": shas["custom-01"], "role": "设定", "claim": "c"}]},
            {"ref": "sec:setup", "title": "实验设置", "level": "section", "kind": "setup", "question": "q", "answer": "a",
             "paras": [{"id": "setup-01", "zh": shas["setup-01"], "role": "设定", "claim": "c"}]},
            {"ref": "sec:res", "title": "实验结果", "level": "section", "kind": "results", "question": "q", "answer": "a",
             "paras": [{"id": "res-01", "zh": shas["res-01"], "role": "结果", "claim": "c"}]},
        ],
    }
    inv_json = json.loads(sk.inventory.format_inventory(skel, sections, as_json=True, chains_fn=sk.chains, depth_fn=sk.depth))
    by_id = {o["id"]: o for o in inv_json["objects"]}
    counts_a = by_id["a"]["counts_by_kind"]
    assert counts_a == {"front": 1, "intro": 1, "conclusion": 1, "summary": 1, "discussion": 1, "setup": 1, "results": 1}
    assert "unknown" not in counts_a
    assert by_id["a"]["in_table"] is False
    assert by_id["b"]["table"] is None and by_id["b"]["in_table"] is None

    inv_text = sk.inventory.format_inventory(skel, sections, as_json=False, chains_fn=sk.chains, depth_fn=sk.depth)
    assert "unknown" not in inv_text and "summary" in inv_text and "conclusion" in inv_text
    assert "表 tab:one ✗" in inv_text
    line_b = next(line for line in inv_text.splitlines() if "乙模型 (b)" in line and line.startswith("- "))
    assert "✗" not in line_b and "表" not in line_b

    # summary 节仍不参与检查，未写 table 的乙模型不报 object_table_only
    issues = sk.check(skel, sections)
    assert not any(i["code"] in ("role_in_results", "result_in_setup", "object_table_only") for i in issues)


def test_default_object_scope_coverage_method_missing_and_lint(tmp_path):
    """默认主体消除 scope 误报、计入 coverage 与 method 节段数、捕获 object_method_missing 与 default 校验错误。"""
    tex = r"""\documentclass{article}
\begin{document}
\section{方法}
\label{sec:method}
%%¶ meth-01
我们把滤波器当作被控对象，策略读取新息统计量。

%%¶ meth-02
状态预测与量测更新均采用解析形式。

\section{实验设置}
\label{sec:setup}
%%¶ setup-01
位置误差超过 100\,m 记为发散。

%%¶ setup-02
所有实验采用相同随机种子与评测协议。

%%¶ setup-03
Lorenz-96 系统取 $F=8$，以四阶 RK 积分。

\section{实验结果}
\label{sec:res}
%%¶ res-01
四状态线性模型与 Lorenz-96 的发散显著更少。
\end{document}
"""
    _, ms = _write_inventory_paper(tmp_path, tex)
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    skel = {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "t", "questions": {"Q1": "q"},
        "objects": [
            {"id": "four", "kind": "system", "name": "四状态线性模型", "rank": "primary", "default": True},
            {"id": "l96", "kind": "system", "name": "Lorenz-96", "rank": "primary"},
            {"id": "diverge", "kind": "metric", "name": "发散", "per": ["four", "l96"]},
        ],
        "sections": [
            {"ref": "sec:method", "title": "方法", "level": "section", "kind": "method", "question": "q", "answer": "a",
             "paras": [{"id": "meth-01", "zh": shas["meth-01"], "role": "方法", "claim": "c"},
                       {"id": "meth-02", "zh": shas["meth-02"], "role": "方法", "claim": "c"}]},
            {"ref": "sec:setup", "title": "实验设置", "level": "section", "kind": "setup", "question": "q", "answer": "a",
             "paras": [{"id": "setup-01", "zh": shas["setup-01"], "role": "设定", "claim": "c"},
                       {"id": "setup-02", "zh": shas["setup-02"], "role": "设定", "claim": "c"},
                       {"id": "setup-03", "zh": shas["setup-03"], "role": "设定", "claim": "c"}]},
            {"ref": "sec:res", "title": "实验结果", "level": "section", "kind": "results", "question": "q", "answer": "a",
             "paras": [{"id": "res-01", "zh": shas["res-01"], "role": "结果", "claim": "c"}]},
        ],
    }
    issues = sk.check(skel, sections)
    # 1. 默认系统不点名、setup-01 定义发散 → four 不报 scope，仅 l96 报 scope；
    #    若指标只在点名了 l96 的 setup-03 出现，则不计入默认系统 four → 仍报 four
    undef = [i for i in issues if i["code"] == "object_scope_undefined"]
    assert len(undef) == 1 and undef[0]["scope"] == "l96"
    only_l96 = {**skel, "objects": [*skel["objects"], {"id": "rk", "kind": "metric", "name": "四阶 RK", "per": ["four", "l96"]}]}
    rk_undef = [i for i in sk.check(only_l96, sections) if i["code"] == "object_scope_undefined" and i["object"] == "rk"]
    assert len(rk_undef) == 1 and rk_undef[0]["scope"] == "four"
    # 2. default 计入未点名其他系统的段：four=4 段（meth-01/02 + setup-01/02），l96=1 段（setup-03）→ 触发失衡
    imb = [i for i in issues if i["code"] == "object_coverage_imbalance"]
    assert len(imb) == 1 and "四状态线性模型 4 段" in imb[0]["message"] and "Lorenz-96 1 段" in imb[0]["message"]
    # 3. l96 在 method 节 0 段，four 按默认规则有 2 段 → 报 object_method_missing
    mm = [i for i in issues if i["code"] == "object_method_missing"]
    assert len(mm) == 1 and mm[0]["level"] == "warn" and mm[0]["object"] == "l96"
    assert mm[0]["message"] == "Lorenz-96 在方法节没有交代" and mm[0]["section"] == "sec:method"

    # 4. 两个同 kind default → lint error；非 system/dataset 标 default → lint error
    dup_skel = {
        **skel,
        "objects": [
            {"id": "four", "kind": "system", "name": "四状态线性模型", "default": True},
            {"id": "l96", "kind": "system", "name": "Lorenz-96", "default": True},
            {"id": "diverge", "kind": "metric", "name": "发散", "default": True},
        ],
    }
    dup_issues = sk.check(dup_skel, sections)
    assert any(i["level"] == "error" and i["code"] == "object_default_duplicate" for i in dup_issues)
    assert any(i["level"] == "error" and i["code"] == "object_default_invalid" and i["object"] == "diverge" for i in dup_issues)


def test_setup_sentence_in_results_rule(tmp_path):
    """results / analysis 节中单句同时命中硬件与规模数字时，即使占比低于阈值也报 setup_sentence_in_results。"""
    tex = r"""\documentclass{article}
\begin{document}
\section{实验设置}
\label{sec:setup}
%%¶ setup-01
同一 GPU 上并行计时 200 条轨迹。

\section{实验结果}
\label{sec:res}
%%¶ res-01
Example 在全部场景中误差最低。同一 GPU 上并行计时 200 条轨迹。STM32H743 上短于 20 个对照。精度稳定提升。

\section{分析}
\label{sec:ana}
%%¶ ana-01
误差下降来自有界动作。RTX 5090 显卡跑 100 步迭代并设上限 50。结构解释清晰。
\end{document}
"""
    _, ms = _write_inventory_paper(tmp_path, tex)
    sections = parse(ms / "zh" / "main.tex")
    shas = {p.id: p.sha for s in sections for p in s.paras}
    skel = {
        "schema": sk.SCHEMA, "doc": "main", "thesis": "t", "questions": {"Q1": "q"},
        "sections": [
            {"ref": "sec:setup", "title": "实验设置", "level": "section", "kind": "setup", "question": "q", "answer": "a",
             "paras": [{"id": "setup-01", "zh": shas["setup-01"], "role": "设定", "claim": "c"}]},
            {"ref": "sec:res", "title": "实验结果", "level": "section", "kind": "results", "question": "q", "answer": "a",
             "paras": [{"id": "res-01", "zh": shas["res-01"], "role": "结果", "claim": "c"}]},
            {"ref": "sec:ana", "title": "分析", "level": "section", "kind": "analysis", "question": "q", "answer": "a",
             "paras": [{"id": "ana-01", "zh": shas["ana-01"], "role": "分析", "claim": "c"}]},
        ],
    }
    issues = sk.check(skel, sections)
    assert not any(i["code"] == "mixed_setup_para" for i in issues)
    hits = [i for i in issues if i["code"] == "setup_sentence_in_results"]
    assert len(hits) == 2
    by_para = {i["para"]: i for i in hits}
    assert set(by_para) == {"res-01", "ana-01"}  # setup-01 不报，STM32H743+20个不误报
    for pid, it in by_para.items():
        assert it["level"] == "info" and "sentence" not in it
        assert "第 2 句" in it["message"]





def test_old_skeleton_keys_are_renamed_on_read():
    old = {"story_zh": "x", "sections": [{"paras": [{"id": "p1", "zh": "aaaa1111", "sentences_zh": "bbbb2222"}]}]}
    got = sk.normalize(old)
    para = got["sections"][0]["paras"][0]
    assert para["sha"] == "aaaa1111" and para["sentences_sha"] == "bbbb2222"
    assert got["story"] == "x" and "story_zh" not in got and "zh" not in para


def test_old_skeleton_keys_renamed_on_read():
    from marglot.ext.skeleton import skeleton as sk

    old = sk.parse_yaml("story_zh: 主线\nsections:\n- id: s1\n  paras:\n  - id: p1\n    zh: abc123\n    sentences_zh: def456\n")
    para = old["sections"][0]["paras"][0]
    assert old["story"] == "主线" and "story_zh" not in old
    assert para["sha"] == "abc123" and para["sentences_sha"] == "def456"
    assert "zh" not in para and "sentences_zh" not in para
    assert sk.skeleton_lang(old) == "zh"
    new = sk.parse_yaml("lang: es\nstory: x\nsections:\n- id: s1\n  paras:\n  - id: p1\n    sha: aa\n")
    assert sk.skeleton_lang(new) == "es" and new["sections"][0]["paras"][0]["sha"] == "aa"


def test_split_sentences_spanish_marks_and_decimal_comma():
    from marglot.ext.skeleton.source import split_sentences

    text = "La tasa fue 3,5 por ciento. ¿Cada idioma es igual? ¡Sí! El Dr. Pérez lo confirmó."
    assert split_sentences(text, "es") == ["La tasa fue 3,5 por ciento.", "¿Cada idioma es igual?", "¡Sí!", "El Dr. Pérez lo confirmó."]
    assert split_sentences("Fin.¿Otra? Sí.", "es") == ["Fin.", "¿Otra?", "Sí."]


def test_reader_flow_uses_source_order_and_only_explicit_boundaries(paper):
    from marglot.ext.skeleton import flow

    _, ms = paper
    skel = filled(ms)
    sec = skel["sections"][1]
    first, second = sec["paras"]
    first.update(reader={"expects": "为什么要换？", "learns": "代价高", "next": "如何降代价？", "answer_at": "intro-03"},
                 focus="交代代价", stop_when="知道代价高", stop_after=1,
                 defer=["复杂度推导放在附录", {"match": "代价", "to": "方法节"}])
    secs = parse(ms / "zh" / "main.tex")
    issues = sk.check(skel, secs)
    assert {(i["code"], i.get("sentence")) for i in issues} == {
        ("reader_wait", None), ("reader_overrun", 2), ("reader_deferred", 2)}
    assert all(i["level"] == "info" and i["para"] == "intro-01" for i in issues)
    first["reader"]["bridge"] = "先介绍思路"
    assert "reader_wait" not in {i["code"] for i in sk.check(skel, secs)}
    sec["paras"] = [second, first]   # 骨架顺序已旧，现稿为准
    result = flow.select(flow.build(skel, secs), section="sec:intro")
    assert [r["id"] for r in result] == ["intro-01", "intro-02", "intro-03"]
    assert result[2]["incoming"] == [{"id": "intro-01", "question": "如何降代价？"}]
    assert result[0]["following"]["lead"] == "我们提出新方法；"
    assert "先介绍思路" in flow.describe(result)
    first["zh"] = "00000000"
    first["reader"]["answer_at"] = "intro-01"
    names = {i["code"] for i in sk.check(skel, secs)}
    assert "reader_target" in names and "reader_overrun" not in names
    first.update(reader="坏格式", focus=["跑偏"], defer=[{"match": "x"}], stop_after=True)
    assert [i["code"] for i in sk.check(skel, secs)].count("reader_plan") == 4


def test_flow_planned_and_legacy_cli(paper, capsys):
    config, ms = paper
    skel = filled(ms)
    intro = skel["sections"][1]
    intro["paras"][0]["reader"] = {"next": "怎么算？"}
    intro["paras"].insert(1, dict(id="future", planned=True, focus="算一次看看", claim="只算一半",
                                  reader={"learns": "少了一半", "next": "能更快吗？"}))
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    args = ["skeleton", "flow", "--config", str(config), "--paper", "x"]
    code, out = run(capsys, *args, "--section", "sec:intro")
    assert code == 0 and out.index("怎么算？") < out.index("〔待写〕") < out.index("少了一半") < out.index("[intro-02]")
    assert "intro-03" in out and "fig-01" not in out and "res-01" not in out
    code, out = run(capsys, *args, "--para", "intro-02", "--json")
    row, = json.loads(out)
    assert row["incoming"][0]["id"] == "future"
    assert row["following"]["lead"] == "贡献一。"
    assert run(capsys, *args, "--para", "nosuch")[0] == 2


def test_blind_steps_cli_mcp_and_report(paper, tmp_path, capsys):
    config, ms = paper
    state = tmp_path / "state"
    args = ["--paper", "x", "--config", str(config), "--state-dir", str(state), "--section", "sec:intro", "--session", "one"]

    def advance(**answer):
        extra = ["--response", json.dumps(answer)] if answer else []
        code, out = run(capsys, "skeleton", "blind-step", *args, *extra)
        assert code == 0
        return json.loads(out)

    first = advance()   # 无需骨架文件
    assert first["total"] == 3 and first["id"] == "intro-01" and first["pending"] == {}
    assert not (state / "x" / "skeleton" / "steps.sqlite").is_file()
    assert "新方法" not in str(first) and "intro-02" not in str(first)
    skel = filled(ms)
    skel["sections"][1]["paras"][0]["reader"] = {"next": "骨架的预期"}
    path = ms / "skeleton.yaml"
    path.write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    before = path.read_bytes()
    box = mcp.Toolbox(config, None, state)
    keys = {"paper": "x", "section": "sec:intro", "session": "one"}
    response = json.dumps(dict(id=first["id"], token=first["token"], learns="费时", next="怎样加快？"))
    res = box.call("skeleton", dict(keys, action="blind-step", response=response))
    assert not res["isError"] and json.loads(res["content"][0]["text"]) == advance()
    second = advance()
    assert second["id"] == "intro-02" and "骨架的预期" not in str(second) and "贡献一" not in str(second)
    assert second["pending"] == {"intro-01": "怎样加快？"}
    assert run(capsys, "skeleton", "blind-step", *args, "--response", response)[0] == 2  # 重放
    assert run(capsys, "skeleton", "flow", *args)[0] == 2
    third = advance(id=second["id"], token=second["token"], learns="有办法", why="插了一句结果")
    assert third["pending"] == second["pending"]
    end = advance(id=third["id"], token=third["token"], learns="只算一半", resolved=["intro-01"], next="还有吗？")
    assert end == {"done": True, "count": 3, "total": 3, "pending": {"intro-03": "还有吗？"}}
    result = box.call("skeleton", dict(keys, action="flow", json=True))
    assert not result["isError"]
    rows = json.loads(result["content"][0]["text"])
    assert rows[0]["next"] == "骨架的预期" and rows[0]["read"]["answered_at"] == "intro-03"
    assert rows[1]["read"]["why"] == "插了一句结果" and rows[2]["read"]["answered_at"] is None
    assert before == path.read_bytes() and not (state / "x" / "skeleton" / "blind-main.json").exists()


def test_blind_step_http_version_and_isolation(paper, tmp_path):
    config, ms = paper
    app = create_app(configmod.load(config), "x", tmp_path / "state")
    url = "/api/papers/x/skeleton/blind-step?section=sec:intro&session=a"
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-Paper-Review": "1"}) as client:
        first = client.get(url).raise_for_status().json()
        response = dict(id=first["id"], token=first["token"], learns="代价")
        assert client.post(url, json=dict(response, learns=" ")).status_code == 400
        assert client.post(url, json=dict(response, resolved=["intro-02"])).status_code == 400
        assert client.post(url + "b", json=response).status_code == 400
        assert client.post(url, json=response).raise_for_status().json()["id"] == "intro-02"
        assert client.get(url + "b").json()["id"] == first["id"]
        assert client.get(url.replace("sec:intro", "sec:res")).json()["count"] == 0
        path = ms / "zh" / "sections" / "intro.tex"
        path.write_text(INTRO.replace("贡献一。", "贡献二。"), encoding="utf-8")
        assert client.get(url).status_code == 400
        path.write_text(INTRO, encoding="utf-8")
        assert client.get(url).json()["id"] == "intro-02"


def test_blind_step_english_keeps_english_text_and_chinese_plan(paper, tmp_path):
    config, ms = paper
    write_en(ms)
    skel = filled(ms)
    skel["sections"][1]["paras"][0].update(reader={"next": "怎样加快？"}, stop_after=1)
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True), encoding="utf-8")
    app = create_app(configmod.load(config), "x", tmp_path / "state")
    url = "/api/papers/x/skeleton/blind-step?section=sec:intro&session=s&lang=en"
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-Paper-Review": "1"}) as client:
        page = client.get(url).raise_for_status().json()
        assert page["sentences"][0] == "Filters matter."
        for _ in range(page["total"]):
            response = dict(id=page["id"], token=page["token"], learns="要点")
            page = client.post(url, json=response).raise_for_status().json()
        assert page["done"]
        assert client.get(url.replace("lang=en", "lang=zh")).json()["count"] == 0
        first = client.get(url.replace("blind-step", "flow")).raise_for_status().json()[0]
        assert first["lead"] == "Filters matter." and first["next"] == "怎样加快？"
        assert not first["stale"] and not first["issues"]
