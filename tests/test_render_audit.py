# SPDX-License-Identifier: MPL-2.0

"""渲染调校脚本 skills/marglot/scripts/render_audit.py：列出未识别的宏与环境及其定义，写入 [render] 后未识别数归零。

稿件现造在临时目录，批注库与缓存放临时 --state-dir。
"""

from __future__ import annotations

import importlib.util
import json
import sys
import textwrap
from pathlib import Path

from conftest import TOOL

SCRIPT = TOOL / "skills" / "marglot" / "scripts" / "render_audit.py"
spec = importlib.util.spec_from_file_location("render_audit", SCRIPT)
audit = importlib.util.module_from_spec(spec)
sys.modules["render_audit"] = audit
spec.loader.exec_module(audit)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")


def paper(tmp: Path, cls: str = "mytpl") -> Path:
    """带本地 .cls、一个定义在未被导言引入的文件里的宏、一个什么地方都没定义的宏。"""
    ms = tmp / "repo" / "tp" / "manuscript"
    write(ms / "main.tex", "\\documentclass{%s}\n\\begin{document}\n\\input{sections/a}\n\\end{document}\n" % cls)
    write(ms / "mytpl.cls", "\\LoadClass{article}\n\\newenvironment{callout}{\\begin{center}\\bfseries}{\\end{center}}\n")
    write(ms / "extras.tex", "\\newcommand{\\fancybox}[1]{\\fbox{\\vspace{2pt}#1}}\n")
    write(ms / "sections" / "a.tex", """
        \\section{Intro}

        Plain with \\fancybox{boxed words} inside.

        \\begin{callout}
        Callout text.
        \\end{callout}

        Another \\sparkle paragraph.
        """)
    write(tmp / "repo" / "tp" / "paper-review.toml",
          '# 保留我\n[[docs]]\nid = "main"\nname = "正文"\nkind = "manuscript"\nroot = "manuscript"\nen = "main.tex"\n')
    return tmp / "repo" / "tp"


def run_audit(tmp: Path, capsys) -> dict:
    argv = ["--paper", "tp", "--repo", str(tmp / "repo"), "--state-dir", str(tmp / "state")]
    assert audit.main(["audit", *argv, "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def test_audit_lists_names_definitions_then_render_rules_zero_them(tmp_path, capsys):
    tp = paper(tmp_path)
    report = run_audit(tmp_path, capsys)
    items = {i["name"]: i for i in report["docs"][0]["langs"]["en"]["unknown"]}
    assert set(items) == {"fancybox", "sparkle", "callout"} and report["unknown_total"] == 3
    assert items["callout"]["type"] == "env" and items["callout"]["definition"]["file"] == "manuscript/mytpl.cls"
    assert items["fancybox"]["definition"]["file"] == "manuscript/extras.tex"
    assert items["fancybox"]["first_use"]["file"] == "manuscript/sections/a.tex", "用法不是定义行本身"
    assert items["sparkle"]["definition"] is None and items["sparkle"]["first_use"]["line"] == 9
    assert items["callout"]["suggest"]["kind"] == "wrap" and items["fancybox"]["suggest"]["kind"] == "text"
    assert audit.main(["apply", "--paper", "tp", "--repo", str(tmp_path / "repo"),
                       "callout=wrap", "fancybox=text", "sparkle=drop"]) == 0
    toml = (tp / "paper-review.toml").read_text(encoding="utf-8")
    assert toml.startswith("# 保留我\n") and 'wrap = ["callout"]' in toml, "写入保留已有内容"
    capsys.readouterr()
    after = run_audit(tmp_path, capsys)
    assert after["unknown_total"] == 0, "写入 [render] 后未识别数归零"


def test_audit_reports_missing_template(tmp_path, capsys):
    paper(tmp_path, cls="absent-journal")
    report = run_audit(tmp_path, capsys)
    assert report["missing_templates"] == ["absent-journal.cls"]
