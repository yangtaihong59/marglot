# SPDX-License-Identifier: MPL-2.0

"""旧论文接入脚本 skills/marglot/scripts/onboard_paper.py：snapshot / number / verify，以及编号后 Marglot 能读出块。

稿件都在临时目录里现造，不碰真实论文。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import textwrap
from pathlib import Path

from conftest import TOOL
from marglot.ext.latex.structure import Block, WorktreeProvider, walk_language

SCRIPT = TOOL / "skills" / "marglot" / "scripts" / "onboard_paper.py"
spec = importlib.util.spec_from_file_location("onboard_paper", SCRIPT)
onboard = importlib.util.module_from_spec(spec)
sys.modules["onboard_paper"] = onboard
spec.loader.exec_module(onboard)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return path


def run(capsys, *argv: str) -> tuple[int, str]:
    code = onboard.main(list(argv))
    return code, capsys.readouterr().out


def first_json(out: str) -> dict:
    """number --write 会在报告后再打印一份 verify 的 JSON，只取第一份。"""
    return json.JSONDecoder().raw_decode(out)[0]


def git(path: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout


MAIN_ZH = r"""
\documentclass{ctexart}
\usepackage{amsmath}
\begin{document}
\title{示例稿件}
\maketitle
\begin{abstract}
这是摘要。
\end{abstract}
\input{sections/intro}
\input{sections/method}
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""
INTRO_ZH = r"""
\section{引言}
\label{sec:intro}

第一段，说明背景。

第二段，更新规则为

\begin{equation}
x_{k+1} = x_k + g_k .
\end{equation}

其中 $g_k$ 是梯度。

\begin{figure}[t]
\centering
\caption{示意图}

\label{fig:a}
\end{figure}
"""
METHOD_ZH = r"""
\section{方法}
\label{sec:method}

\subsection{设定}
\label{sec:setup}

设定段落。% 行内注释

\begin{itemize}
\item 条目一

\item 条目二
\end{itemize}

\begin{verbatim}
code

more code
\end{verbatim}
"""


def mono_paper(root: Path) -> Path:
    """单语（中文）、不在 git 里的旧稿。"""
    paper = root / "mono"
    write(paper / "main.tex", MAIN_ZH)
    write(paper / "sections" / "intro.tex", INTRO_ZH)
    write(paper / "sections" / "method.tex", METHOD_ZH)
    write(paper / "refs.bib", "@article{a, title={t}}\n")
    return paper


def bilingual_paper(repo: Path, mismatch: bool = False) -> Path:
    """双语、在 git 仓库里、有未提交改动；method 只在中文侧已有编号。"""
    paper = repo / "bi"
    ms = paper / "manuscript"
    write(ms / "zh" / "main.tex", MAIN_ZH)
    write(ms / "zh" / "sections" / "intro.tex", INTRO_ZH)
    write(ms / "zh" / "sections" / "method.tex", "%%¶ meth-01\n" + METHOD_ZH.strip() + "\n")
    write(ms / "main.tex", MAIN_ZH.replace("示例稿件", "Demo").replace("这是摘要。", "Abstract."))
    en_intro = INTRO_ZH.replace("引言", "Introduction").replace("第一段，说明背景。", "First paragraph.") \
        .replace("第二段，更新规则为", "Second paragraph, the rule is").replace("其中 $g_k$ 是梯度。", "Here $g_k$ is the gradient.")
    if mismatch:
        en_intro = en_intro.replace("Here $g_k$ is the gradient.\n\n", "")
    write(ms / "sections" / "intro.tex", en_intro)
    write(ms / "sections" / "method.tex", METHOD_ZH.replace("方法", "Method"))
    write(repo / "other.txt", "别处的文件\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    with (ms / "zh" / "sections" / "intro.tex").open("a", encoding="utf-8") as fh:
        fh.write("% 接入前未提交的改动\n")
    write(paper / "notes.txt", "未跟踪的新文件\n")
    (repo / "other.txt").write_text("别处有未提交改动\n", encoding="utf-8")
    return paper


def ids_in(path: Path) -> list[str]:
    return [m[1] for line in path.read_text(encoding="utf-8").splitlines() if (m := onboard.MARKER.match(line))]


def blocks(manuscript: Path, lang: str) -> list[Block]:
    walk = walk_language(WorktreeProvider(manuscript), lang)
    return [i for i in walk.items if isinstance(i, Block)]


# ---------------------------------------------------------------------------


def test_snapshot_refuses_without_backup_dir_outside_git(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    code, _ = run(capsys, "snapshot", str(paper))
    assert code == 2
    assert not (paper / ".git").exists(), "拒绝时不能动目录"


def test_snapshot_non_git_makes_repo_tag_and_backup(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    (paper / "build").mkdir()
    (paper / "build" / "main.aux").write_text("x", encoding="utf-8")
    code, out = run(capsys, "snapshot", str(paper), "--backup-dir", str(tmp_path / "bak"))
    result = json.loads(out)
    assert code == 0 and result["git_init"]
    assert result["tag"] == "marglot-onboard/mono/original"
    archive = Path(result["backup"]["archive"])
    assert archive.is_file() and (archive.parent / (archive.name + ".sha256")).is_file()
    tracked = git(paper, "ls-files").split()
    assert "main.tex" in tracked and "sections/intro.tex" in tracked and "build/main.aux" not in tracked
    assert "build/" in (paper / ".gitignore").read_text(encoding="utf-8")
    code, _ = run(capsys, "snapshot", str(paper), "--backup-dir", str(tmp_path / "bak"))
    assert code == 2, "tag 已存在时拒绝覆盖"


def test_snapshot_backup_dir_inside_paper_rejected(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    code, _ = run(capsys, "snapshot", str(paper), "--backup-dir", str(paper / "bak"))
    assert code == 2


def test_snapshot_in_git_commits_only_paper_dir(tmp_path, capsys):
    paper = bilingual_paper(tmp_path / "repo")
    before = git(paper, "rev-parse", "HEAD").strip()
    code, out = run(capsys, "snapshot", str(paper))
    result = json.loads(out)
    assert code == 0 and result["committed_changes"] and result["commit"] != before
    assert "notes.txt" in git(paper, "show", "--stat", "--format=", "HEAD")
    status = git(paper, "status", "--porcelain")
    assert "other.txt" in status and "notes.txt" not in status, "别处的改动不进快照提交"
    code, _ = run(capsys, "snapshot", str(paper))
    assert code == 2


def test_snapshot_in_git_clean_uses_head(tmp_path, capsys):
    paper = bilingual_paper(tmp_path / "repo")
    git(paper, "checkout", "--", ".")
    (paper / "notes.txt").unlink()
    head = git(paper, "rev-parse", "HEAD").strip()
    code, out = run(capsys, "snapshot", str(paper))
    assert code == 0 and json.loads(out)["commit"] == head


def test_number_dry_run_does_not_write(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    run(capsys, "snapshot", str(paper), "--backup-dir", str(tmp_path / "bak"))
    before = {p: p.read_bytes() for p in paper.rglob("*.tex")}
    code, out = run(capsys, "number", str(paper))
    assert code == 0 and not first_json(out)["written"]
    assert before == {p: p.read_bytes() for p in paper.rglob("*.tex")}


def test_number_requires_snapshot(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    code, _ = run(capsys, "number", str(paper), "--write")
    assert code == 2
    assert not ids_in(paper / "sections" / "intro.tex")


def test_mono_number_write_verify_and_marglot_reads_blocks(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    run(capsys, "snapshot", str(paper), "--backup-dir", str(tmp_path / "bak"))
    code, out = run(capsys, "number", str(paper), "--write")
    assert code == 0, out
    assert ids_in(paper / "main.tex") == ["front-01", "abs-01"]
    assert ids_in(paper / "sections" / "intro.tex") == ["intro-01", "intro-02", "intro-03", "intro-04"]
    assert ids_in(paper / "sections" / "method.tex") == ["meth-01", "meth-02", "meth-03"]
    intro = (paper / "sections" / "intro.tex").read_text(encoding="utf-8")
    assert intro.index("%%¶ intro-01") < intro.index("\\section{引言}"), "标题随下一段，编号行放在标题前"
    assert "%%¶ intro-04\n\\begin{figure}" in intro, "浮动体整体成一块"
    method = (paper / "sections" / "method.tex").read_text(encoding="utf-8")
    assert "%%¶ meth-01\n\\section{方法}" in method and "%%¶ meth-02\n\\subsection{设定}" not in method
    assert "%%¶ meth-02\n\\begin{itemize}" in method and "\\item 条目二" in method.split("%%¶ meth-03")[0]
    assert "code\n\nmore code" in method, "verbatim 内部不插入"
    walked = walk_language(WorktreeProvider(paper), "zh", main="main.tex", lang_root="")
    marked = [b.id for b in walked.blocks if not b.unmarked]
    assert marked == ids_in(paper / "main.tex") + ids_in(paper / "sections" / "intro.tex") \
        + ids_in(paper / "sections" / "method.tex"), "Marglot 读出的块与编号一一对应"
    assert not [w for w in walked.warnings if w["code"] == "unmarked_text"], "编号后不应再有无编号文字"
    code, out = run(capsys, "verify", str(paper))
    assert code == 0 and json.loads(out)["ok"]


def test_display_math_stays_in_paragraph_and_followup_is_own_block(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    run(capsys, "snapshot", str(paper), "--backup-dir", str(tmp_path / "bak"))
    run(capsys, "number", str(paper), "--write")
    text = (paper / "sections" / "intro.tex").read_text(encoding="utf-8")
    second = text.split("%%¶ intro-02\n")[1].split("%%¶ intro-03")[0]
    assert "\\begin{equation}" in second, "独立成段的公式并入上一段"
    third = text.split("%%¶ intro-03\n")[1].split("%%¶ intro-04")[0]
    assert third.startswith("其中")


def test_verify_fails_after_manual_edit(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    run(capsys, "snapshot", str(paper), "--backup-dir", str(tmp_path / "bak"))
    run(capsys, "number", str(paper), "--write")
    target = paper / "sections" / "intro.tex"
    target.write_text(target.read_text(encoding="utf-8").replace("背景", "背景！"), encoding="utf-8")
    code, out = run(capsys, "verify", str(paper))
    assert code == 1
    assert any("intro.tex" in p for p in json.loads(out)["problems"])


def test_verify_fails_when_file_deleted(tmp_path, capsys):
    paper = mono_paper(tmp_path)
    run(capsys, "snapshot", str(paper), "--backup-dir", str(tmp_path / "bak"))
    (paper / "refs.bib").unlink()
    code, out = run(capsys, "verify", str(paper))
    assert code == 1 and "refs.bib" in out


def test_bilingual_pairs_ids_and_skips_marked_file(tmp_path, capsys):
    paper = bilingual_paper(tmp_path / "repo")
    run(capsys, "snapshot", str(paper))
    code, out = run(capsys, "number", str(paper), "--write")
    report = first_json(out)
    assert code == 0
    assert [m["file"] for m in report["manual_align"]] == ["sections/method.tex"], "中文已有编号而英文没有：不猜"
    zh_intro = ids_in(paper / "manuscript" / "zh" / "sections" / "intro.tex")
    assert zh_intro and zh_intro == ids_in(paper / "manuscript" / "sections" / "intro.tex"), "中英同一段同一编号"
    assert ids_in(paper / "manuscript" / "zh" / "main.tex") == ids_in(paper / "manuscript" / "main.tex")
    assert ids_in(paper / "manuscript" / "zh" / "sections" / "method.tex") == ["meth-01"], "已有编号的文件不动"
    statuses = {r["file"]: r["status"] for r in report["files"]}
    assert statuses["manuscript/zh/sections/method.tex"] == "skipped_has_markers"
    zh = [b.id for b in blocks(paper / "manuscript", "zh") if not b.unmarked]
    en = [b.id for b in blocks(paper / "manuscript", "en") if not b.unmarked]
    assert set(en) <= set(zh) and "meth-01" in zh, "英文块的编号都来自中文"
    used = [i for p in paper.rglob("*.tex") for i in ids_in(p) if "zh" not in p.parts]
    assert len(used) == len(set(used)), "英文一侧编号不重复"
    code, _ = run(capsys, "verify", str(paper))
    assert code == 0


def test_bilingual_mismatch_numbers_only_zh(tmp_path, capsys):
    paper = bilingual_paper(tmp_path / "repo", mismatch=True)
    run(capsys, "snapshot", str(paper))
    code, out = run(capsys, "number", str(paper), "--write")
    report = first_json(out)
    assert code == 0
    assert [m["file"] for m in report["manual_align"]] == ["sections/intro.tex", "sections/method.tex"]
    assert ids_in(paper / "manuscript" / "zh" / "sections" / "intro.tex")
    assert not ids_in(paper / "manuscript" / "sections" / "intro.tex"), "对不上的英文文件不编，不猜"


def test_inspect_reports_structure(tmp_path, capsys):
    paper = bilingual_paper(tmp_path / "repo")
    code, out = run(capsys, "inspect", str(paper), "--json")
    info = json.loads(out)
    assert code == 0 and info["git"]["in_repo"] and not info["git"]["clean"]
    doc = info["docs"][0]
    assert doc["zh"] == "manuscript/zh/main.tex" and doc["en"] == "manuscript/main.tex"
    files = {(f["lang"], f["file"]): f for f in doc["files"]}
    assert files[("zh", "manuscript/zh/sections/method.tex")]["markers"] == 1
    assert any("paper-review.toml" in g for g in info["gaps"])


def test_crlf_preserved(tmp_path, capsys):
    paper = tmp_path / "crlf"
    (paper / "sections").mkdir(parents=True)
    (paper / "main.tex").write_bytes("\\documentclass{article}\r\n\\begin{document}\r\n\\input{sections/a}\r\n\\end{document}\r\n".encode())
    (paper / "sections" / "a.tex").write_bytes("\\section{Intro}\r\n\r\nHello there.\r\n\r\nSecond.\r\n".encode())
    run(capsys, "snapshot", str(paper), "--backup-dir", str(tmp_path / "bak"))
    code, _ = run(capsys, "number", str(paper), "--write")
    data = (paper / "sections" / "a.tex").read_bytes()
    assert code == 0 and b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
