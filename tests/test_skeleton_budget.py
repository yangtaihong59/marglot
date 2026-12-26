# SPDX-License-Identifier: MPL-2.0

"""骨架的篇幅预算与定稿锁：计数、区间判断、套画像、锁定后的改动，以及命令行、MCP、网页三处一致。"""

from __future__ import annotations

import json

import pytest
import yaml
from fastapi.testclient import TestClient
from test_skeleton import filled, run, write_paper

from marglot import config as configmod
from marglot import mcp
from marglot.ext.skeleton import budget, desk, length, lock
from marglot.ext.skeleton.source import parse
from marglot.server import create_app

EN_MAIN = r"""\documentclass{article}
\begin{document}
%%¶ abs-00
\title{Title words here}
\begin{abstract}
%%¶ abs-01
First abstract sentence. Second one.
\end{abstract}
\input{sections/intro}
\end{document}
"""
EN_INTRO = r"""\section{Introduction}
\label{sec:intro}
%%¶ intro-01
Filters matter a lot. Their cost is $O(n^3)$.

%%¶ intro-02
We propose a new method; it is faster, see~\ref{sec:intro}.

\subsection{Contributions}
%%¶ intro-03
One contribution.

%%¶ fig-01
\begin{figure}[!t]
\caption{A figure.}
\end{figure}

\section{Results}
\label{sec:res}
%%¶ res-01
\subsection{Detail}
\label{sec:res-detail}
Result one.

%%¶ res-02
\subsubsection{Small}
Small results.
"""
HEAD = {"X-Paper-Review": "1"}


@pytest.fixture
def paper(tmp_path):
    config, ms = write_paper(tmp_path)
    (ms / "en" / "sections").mkdir(parents=True)
    (ms / "en" / "main.tex").write_text(EN_MAIN, encoding="utf-8")
    (ms / "en" / "sections" / "intro.tex").write_text(EN_INTRO, encoding="utf-8")
    (ms.parent / configmod.DECLARATION).write_text(
        'schema = "marglot.paper.v1"\n[[docs]]\nid = "main"\nroot = "manuscript-ieee"\n'
        'files = { zh = "zh/main.tex", en = "en/main.tex" }\n', encoding="utf-8")
    save(ms, filled(ms))
    return config, ms


def save(ms, skel):
    (ms / "skeleton.yaml").write_text(yaml.safe_dump(skel, allow_unicode=True, sort_keys=False), encoding="utf-8")


def load(ms) -> dict:
    return yaml.safe_load((ms / "skeleton.yaml").read_text(encoding="utf-8"))


def texts(ms) -> dict:
    return {lang: parse(ms / lang / "main.tex") for lang in ("zh", "en")}


def edit(ms, old, new, lang="en"):
    path = ms / lang / "sections" / "intro.tex"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def rows(rep) -> dict:
    return {r["ref"]: r for r in rep["sections"]}


def skeleton(capsys, config, action, *argv):
    return run(capsys, "skeleton", action, "--config", str(config), "--paper", "x", *argv)


# ---------------------------------------------------------------------------- 计数

@pytest.mark.parametrize("lang, tex, text", [
    ("en", r"State-of-the-art filters don't \emph{always} work~\cite{a,b}.", 5),
    ("en", r"Cost is $O(n^3)$, see Eq.~\eqref{eq:x} % not counted", 4),
    ("en", r"One \begin{equation} x = \text{many words here} \end{equation} two", 2),
    ("zh", r"滤波器 Kalman 很\textbf{重要}，见\ref{a}。% 注释", 7),
])
def test_count_prose_only(lang, tex, text):
    assert length.count(tex, lang)["text"] == text


def test_count_keeps_kinds_apart():
    body = r"""Two words.
\begin{table}\caption{Three more words}\begin{tabular}{lc} a & b \\ c & d \end{tabular}\end{table}
\[ x \] and $y$"""
    assert length.count(body, "en") == {"text": 3, "caption": 3, "table": 4, "equation": 1}


# ---------------------------------------------------------------------------- 区间

@pytest.mark.parametrize("now, spec, state, diff", [
    (100, {"min": 90, "max": 110}, "合适", 0),
    (115, {"min": 90, "max": 110}, "合适", 5),        # 差 5% 以内不提醒
    (116, {"min": 90, "max": 110}, "偏长", 6),
    (86, {"min": 90, "max": 110}, "合适", -4),
    (85, {"min": 90, "max": 110}, "偏短", -5),
    (251, {"max": 250, "hard": True}, "偏长", 1),     # 硬上限没有宽限
    (100, {"target": 100}, "合适", 0),
    (130, {"target": 100}, "偏长", 15),
    (500, None, "", None),
])
def test_judge(now, spec, state, diff):
    got = budget.judge(now, spec)
    assert (got["state"], got.get("diff")) == (state, diff)


def test_items_of_a_list():
    body = r"""Our contributions are as follows.
\begin{enumerate}
\item One short item.
\item A longer item with $x$ here.
\end{enumerate}"""
    assert length.items(body, "en") == [3, 5] and length.items("No list.", "en") == []


def test_written_language_is_judged_with_converted_range(paper):
    """正在写的中文按 convert 折算后的区间判断，英文稿按原区间对照。"""
    _, ms = paper
    skel, by_lang = load(ms), texts(ms)
    skel["lang"] = "zh"
    skel["budget"] = {"max": 1000, "convert": {"zh": 1.5}}
    skel["sections"][1]["budget"] = {"min": 10, "target": 20, "max": 40, "convert": {"zh": 2}}
    skel["sections"][1]["paras"][0]["budget"] = {"max": 20}
    rep = budget.report(skel, by_lang, set())
    intro = rows(rep)["sec:intro"]
    zh = sum(length.count(p.body, "zh")["text"] for s in by_lang["zh"] for p in s.paras if p.id.startswith("intro"))
    assert (rep["counted"], rep["max"], rep["ratio"]) == ("zh", 1500, 1.5)
    assert (intro["now"], intro["words"]) == (zh, round(zh / 2))
    assert (intro["min"], intro["target"], intro["max"]) == (20, 40, 80)
    assert intro["langs"]["en"]["now"] == 18 and intro["langs"]["en"]["max"] == 40
    assert rep["paras"]["intro-01"]["max"] == 40                       # 段沿用所在节的比例


def test_gap_and_percent():
    row = budget.judge(920, {"min": 500, "max": 800})
    assert budget.gap(row) == "多 120，约 +15%"
    assert budget.gap(budget.judge(400, {"min": 500, "max": 800})) == "少 100，约 -20%"
    assert budget.gap(budget.judge(600, {"min": 500, "max": 800})) == ""


def test_hard_limit_is_checked_on_the_submitted_language(paper):
    _, ms = paper
    skel = load(ms)
    skel["lang"] = "zh"
    skel["sections"][0]["budget"] = {"max": 4, "hard": True, "convert": {"zh": 100}}
    issue, = budget.check(budget.report(skel, texts(ms), set()))
    assert issue["level"] == "warn" and "en 稿现有 5 词" in issue["message"] and "硬上限 4" in issue["message"]


def test_long_paragraphs_use_the_sections_typical_length(paper):
    _, ms = paper
    skel = load(ms)
    skel["lang"] = "en"
    skel["sections"][1]["budget"] = {"max": 100, "para": {"min": 2, "max": 6, "long": 8}}
    paras = budget.report(skel, texts(ms), set())["paras"]
    long = {i: p["long"] for i, p in paras.items() if "long" in p}
    assert long and all(v == (paras[i]["now"] > 10) for i, v in long.items())   # 门槛 8 取整到 10


def test_report_and_reminders(paper):
    _, ms = paper
    skel, by_lang = load(ms), texts(ms)
    skel["lang"] = "en"
    skel["budget"] = {"journal": "J", "target": 30, "max": 100}
    skel["sections"][1]["budget"] = {"min": 5, "max": 10}
    rep = budget.report(skel, by_lang, set())
    intro = rows(rep)["sec:intro"]
    assert intro["now"] == 7 + 9 + 2 and intro["counts"]["caption"] == 2   # 含子节，图注另计
    assert (intro["state"], intro["diff"]) == ("偏长", 8)
    assert [x["para"] for x in intro["longest"]] == ["intro-02", "intro-01", "intro-03"]
    assert rows(rep)["贡献"]["state"] == ""                                 # 没写预算的子节只显示字数
    assert "zh" in intro["langs"] and intro["langs"]["zh"]["max"] > 0
    issue, = budget.check(rep)
    assert (issue["code"], issue["section"]) == ("length_over", "sec:intro")
    assert "intro-02 9" in issue["message"] and "不要逐句压缩" in issue["message"]

    skel["sections"][1]["budget"] = {"min": 15, "max": 25}
    assert budget.check(budget.report(skel, by_lang, set())) == []


def test_weak_paragraphs_are_named(paper):
    _, ms = paper
    skel = load(ms)
    skel["lang"] = "en"
    skel["sections"][1]["budget"] = {"max": 5}
    del skel["sections"][1]["paras"][0]["home"]
    assert rows(budget.report(skel, texts(ms), set()))["sec:intro"]["weak"] == ["intro-01"]


def test_locked_section_is_not_asked_to_shrink(paper):
    _, ms = paper
    skel, by_lang = load(ms), texts(ms)
    skel["lang"] = "en"
    skel["budget"] = {"target": 30}
    skel["sections"][1]["budget"] = {"max": 5}
    rep = budget.report(skel, by_lang, {"intro-01", "intro-02", "intro-03"})
    assert rows(rep)["sec:intro"]["state"] == "已定稿" and not [i for i in budget.check(rep) if i.get("section")]
    assert (rep["locked_words"], rep["left"]) == (18, 12)
    partly = rows(budget.report(skel, by_lang, {"intro-02"}))["sec:intro"]
    assert partly["state"] == "偏长" and "intro-02" not in [x["para"] for x in partly["longest"]]


def test_missing_submission_language(paper):
    _, ms = paper
    skel = load(ms)
    skel["sections"][1]["budget"] = {"max": 1}
    skel["lang"] = "zh"
    only = {"zh": texts(ms)["zh"]}
    issue, = budget.check(budget.report(skel, only, set()))
    assert issue["code"] == "length_basis" and "convert" in issue["message"]
    skel["budget"] = {"convert": {"zh": 1.5}}                          # 写了比例就能判断
    assert "length_over" in [i["code"] for i in budget.check(budget.report(skel, only, set()))]


# ---------------------------------------------------------------------------- 套画像

def test_apply_writes_profile_and_never_overwrites(paper):
    _, ms = paper
    path = ms / "skeleton.yaml"
    skel = load(ms)
    skel["sections"][0]["budget"] = {"max": 200, "note": "手写"}
    save(ms, skel)
    path.write_text("# 手写注释\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    profile, by_lang = budget.load_profile("tnnls"), texts(ms)
    mapping = {"front": "abstract", "sec:intro": "introduction", "intro-03": "contributions"}

    got = budget.apply(path, profile, mapping, by_lang)
    assert got["skipped"] == ["front"] and {"全文", "sec:intro"} <= set(got["written"])
    after = load(ms)
    assert after["sections"][0]["budget"] == {"max": 200, "note": "手写"}
    intro = after["sections"][1]["budget"]
    spec = profile["parts"]["introduction"]
    assert abs(intro["min"] - spec["q1"]) <= 5 and abs(intro["max"] - spec["q3"]) <= 5 and intro["para"]["long"] == spec["para"]["p90"]
    assert "convert" not in intro  # 公开画像的语言折算以本稿计数为准
    assert path.read_text(encoding="utf-8").startswith("# 手写注释\n")
    assert next(p for s in after["sections"] for p in s["paras"] if p["id"] == "intro-03")["budget"]["part"] == "contributions"
    for sec in after["sections"]:
        for x in (sec, *(sec.get("paras") or [])):
            x.pop("budget", None)
    for sec in skel["sections"]:
        sec.pop("budget", None)
    assert after["sections"] == skel["sections"]                                  # 其余内容原样

    before = path.read_bytes()
    assert budget.apply(path, profile, mapping, by_lang)["written"] == {}
    assert path.read_bytes() == before
    assert "front" in budget.apply(path, profile, mapping, by_lang, overwrite=True)["written"]
    assert load(ms)["sections"][0]["budget"]["max"] == 250


# ---------------------------------------------------------------------------- 定稿锁

def locked(ms, **what):
    lock.lock(ms / "skeleton.yaml", load(ms), texts(ms), "用户", **what)


def problems(ms) -> list[dict]:
    return lock.check(lock.load(ms / "skeleton.yaml"), load(ms), texts(ms))


def test_lock_keeps_original_and_reports_change(paper):
    _, ms = paper
    locked(ms, para="intro-01")
    entry, = lock.load(ms / "skeleton.yaml")["locks"]
    assert entry["counts"] == {"zh": 11, "en": 7} and set(entry["shas"]) == {"zh", "en"}
    assert entry["by"] == "用户" and entry["at"] and "样本需要编号" in entry["text"]["zh"]
    assert problems(ms) == []

    edit(ms, "matter a lot", "are crucial")
    issue, = problems(ms)
    assert (issue["level"], issue["code"], issue["para"]) == ("error", "lock_changed", "intro-01")
    assert "matter a lot" in issue["message"] and "are crucial" in issue["message"] and "用户同意" in issue["message"]
    shown = lock.describe(lock.load(ms / "skeleton.yaml"), load(ms), texts(ms), "intro-01")
    assert "Filters matter a lot. Their cost is $O(n^3)$." in shown


def test_whitespace_and_moves_are_not_changes(paper):
    _, ms = paper
    locked(ms, section="sec:intro")
    edit(ms, "Filters matter a lot. Their", "Filters   matter\na lot.\nTheir")
    path = ms / "en" / "sections" / "intro.tex"
    text = path.read_text(encoding="utf-8")
    one, two = text.index("%%¶ intro-01"), text.index("%%¶ intro-02")
    end = text.index("\\subsection{Contributions}")
    path.write_text(text[:one] + text[two:end] + text[one:two] + text[end:], encoding="utf-8")
    assert problems(ms) == []


def test_locked_section_reports_new_and_missing_paragraphs(paper):
    _, ms = paper
    locked(ms, section="sec:intro")
    edit(ms, "\\subsection{Contributions}", "%%¶ intro-09\nAn extra paragraph.\n\n\\subsection{Contributions}")
    issue, = problems(ms)
    assert issue["section"] == "sec:intro" and "intro-09" in issue["message"]
    edit(ms, "%%¶ intro-09\nAn extra paragraph.\n\n", "")
    edit(ms, "%%¶ intro-03\nOne contribution.\n", "")
    issue, = problems(ms)
    assert issue["para"] == "intro-03" and "不见了" in issue["message"]


def test_relock_and_unlock_need_a_reason(paper):
    _, ms = paper
    path = ms / "skeleton.yaml"
    locked(ms, section="sec:intro")
    edit(ms, "matter a lot", "are crucial")
    with pytest.raises(ValueError, match="理由"):
        locked(ms, para="intro-01")
    locked(ms, para="intro-01", reason="用户改了措辞")
    assert problems(ms) == []
    assert "matter a lot" in lock.load(path)["history"][0]["paras"][0]["text"]["en"]    # 旧原文仍可查

    with pytest.raises(ValueError, match="理由"):
        lock.unlock(path, load(ms), texts(ms), "用户", " ", para="intro-02")
    got = lock.unlock(path, load(ms), texts(ms), "用户", "补一句", para="intro-02")
    assert got == {"unlocked": ["intro-02"], "opened": ["sec:intro"]}
    data = lock.load(path)
    assert "intro-01" in lock.locked_ids(data) and data["sections"] == [] and data["history"][-1]["reason"] == "补一句"
    with pytest.raises(KeyError):
        lock.unlock(path, load(ms), texts(ms), "用户", "再解一次", para="intro-02")


def test_section_unlock_covers_nested_lock(paper):
    _, ms = paper
    path = ms / "skeleton.yaml"
    locked(ms, section="贡献")
    locked(ms, section="sec:intro")
    lock.unlock(path, load(ms), texts(ms), "用户", "重写", section="sec:intro")
    data = lock.load(path)
    assert data["locks"] == [] and data["sections"] == []


# ---------------------------------------------------------------------------- 命令行、MCP、网页

def test_nothing_changes_without_budget_or_lock(paper, capsys):
    config, ms = paper
    _, before = skeleton(capsys, config, "check", "--json")
    assert "length" not in before and "lock" not in before
    app = create_app(configmod.load(config), "x", ms / "state")
    with TestClient(app, base_url="http://127.0.0.1") as c:
        got = c.get("/api/papers/x/skeleton").json()
    assert not {"length", "locks"} & set(got)
    assert not [i for i in got["issues"] if i["code"].startswith(("length", "lock"))]
    assert not lock.locks_path(ms / "skeleton.yaml").exists()


def test_cli_flow(paper, capsys):
    config, ms = paper
    code, out = skeleton(capsys, config, "budget-apply", "--profile", "tnnls", "--map", "sec:intro=introduction")
    assert code == 0 and "写入 sec:intro" in out
    code, out = skeleton(capsys, config, "budget-apply", "--profile", "tnnls", "--map", "sec:intro=introduction")
    assert code == 0 and "跳过 sec:intro" in out and "--overwrite" in out
    code, out = skeleton(capsys, config, "lock", "--section", "sec:intro", "--by", "用户")
    assert code == 0
    code, out = skeleton(capsys, config, "budget", "--section", "sec:intro")
    assert code == 0 and "已定稿" in out and "不得改动：intro-01、intro-02、intro-03" in out
    code, out = skeleton(capsys, config, "check")
    assert "lock_changed" not in out
    edit(ms, "matter a lot", "are crucial")
    code, out = skeleton(capsys, config, "check", "--para", "intro-01")
    assert code == 1 and "matter a lot" in out and "are crucial" in out
    code, out = skeleton(capsys, config, "locks", "--para", "intro-01")
    assert code == 0 and "Filters matter a lot" in out
    code, _ = skeleton(capsys, config, "unlock", "--para", "intro-01")
    assert code != 0 and "intro-01" in lock.locked_ids(lock.load(ms / "skeleton.yaml"))
    code, _ = skeleton(capsys, config, "unlock", "--para", "intro-01", "--reason", "用户同意换措辞")
    assert code == 0 and "intro-01" not in lock.locked_ids(lock.load(ms / "skeleton.yaml"))


@pytest.mark.parametrize("extra", [{}, {"section": "sec:intro"}, {"para": "intro-01"}])
@pytest.mark.parametrize("action", ["budget", "locks"])
def test_mcp_matches_cli(paper, capsys, tmp_path, action, extra):
    config, ms = paper
    locked(ms, section="sec:intro")
    argv = [x for k, v in extra.items() for x in (f"--{k}", v)]
    code, out = skeleton(capsys, config, action, "--json", *argv) if action == "budget" else \
        skeleton(capsys, config, action, *argv)
    assert code == 0
    box = mcp.Toolbox(config, None, tmp_path / "state")
    got = str(box.call("skeleton", {"action": action, "paper": "x", **extra}))
    # 下一步的写法两处不同（命令行给命令，MCP 给动作），比较正文
    facts = [r["title"] for r in json.loads(out).get("table", [])] if action == "budget" else \
        [line for line in out.splitlines() if line.startswith("intro-")]
    assert facts or extra
    assert all(f in got for f in facts)


def test_mcp_locks_are_signed_by_agent(paper, tmp_path):
    config, ms = paper
    box = mcp.Toolbox(config, None, tmp_path / "state")
    box.call("skeleton", {"action": "lock", "paper": "x", "para": "intro-01"})
    entry, = lock.load(ms / "skeleton.yaml")["locks"]
    assert entry["by"] == "Agent"
    for action in ("lock", "unlock"):
        assert "用户同意" in str(box.call("skeleton", {"action": "help", "topic": action}))
    assert "用户" in desk.CONSENT


def test_http(paper):
    config, ms = paper
    app = create_app(configmod.load(config), "x", ms / "state")
    url = "/api/papers/x/skeleton"
    with TestClient(app, base_url="http://127.0.0.1", headers=HEAD) as c:
        got = c.get(url + "/budget").json()
        assert [p["name"] for p in got["profiles"]] == ["tnnls"]
        assert [s["ref"] for s in got["sections"]] == ["front", "sec:intro", "sec:res"]
        body = {"profile": "tnnls", "mapping": {"sec:intro": "introduction"}}
        assert "sec:intro" in c.post(url + "/budget", json=body).json()["written"]
        assert c.post(url + "/budget", json=body).json()["skipped"]
        assert c.post(url + "/budget", json={**body, "mapping": {"sec:none": "introduction"}}).status_code == 404

        assert c.post(url + "/lock", json={"section": "sec:intro"}).status_code < 300
        res = c.get(url).json()
        assert res["length"]["paras"]["intro-01"]["locked"] and res["locks"]["paras"]["intro-01"]["by"] == "用户（网页）"
        edit(ms, "matter a lot", "are crucial")
        assert "lock_changed" in [i["code"] for i in c.get(url).json()["issues"]]
        assert c.post(url + "/lock", json={"para": "intro-01"}).status_code == 409
        assert c.post(url + "/unlock", json={"para": "intro-01"}).status_code >= 400
        assert c.post(url + "/unlock", json={"para": "nope", "reason": "改"}).status_code == 404
        assert c.post(url + "/unlock", json={"para": "intro-01", "reason": "改措辞"}).status_code < 300
        assert not c.get(url).json()["length"]["paras"]["intro-01"]["locked"]


def test_only_prose_profiles_are_accepted(tmp_path):
    path = tmp_path / "old.yaml"
    path.write_text(f"schema: {budget.SCHEMA}\nname: old\nmethod: pdf\nparts: {{}}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="只算正文段落"):
        budget.load_profile(str(path))


def test_table_is_the_same_everywhere(paper, capsys, tmp_path):
    """命令行、JSON 与 MCP 出同一张表，含单独写了预算的段。"""
    config, ms = paper
    skel = load(ms)
    skel["sections"][1]["paras"][0]["budget"] = {"max": 2, "convert": {"zh": 1.5}}
    save(ms, skel)
    _, out = skeleton(capsys, config, "budget")
    rows_ = [x for x in out.splitlines() if x.startswith("|")]
    assert any("intro-01" in x and "偏长 多" in x and "约 +" in x for x in rows_) and "合英文词" in rows_[0]
    got = str(mcp.Toolbox(config, None, tmp_path / "state").call("skeleton", {"action": "budget", "paper": "x"}))
    assert all(x.replace("\u3000", "") in got.replace("\\u3000", "").replace("\u3000", "") for x in rows_)
