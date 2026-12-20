"""marglot migrate-langs：用虚构稿件验证计划、迁移、拒绝与路径重算。"""

import json
import subprocess
import tomllib
from pathlib import Path

import pytest

from marglot import cli
from marglot.migrate_langs import strip_zh_marks, widen_graphicspath

EN_MAIN = r"""\documentclass{article}
\graphicspath{{../figures/}{zh/}}
\input{lang-en}
\externaldocument[][nocite]{build/supplementary}
\begin{document}
%%¶ p1 zh=abcd1234 kind=claim
Hello world.

%%¶ p2 zh=ffff0000
Second.
\input{sections/intro}
\end{document}
"""
ZH_MAIN = r"""\documentclass{ctexart}
\graphicspath{{../../figures/}{./}}
\input{lang-zh}
\begin{document}
%%¶ p1
你好。

%%¶ p2
第二。
\input{sections/intro}
\end{document}
"""
RC_EN = "use Cwd qw(abs_path);\nensure_path('BIBINPUTS', abs_path('.'));\n$pdf_mode = 1;\n$out_dir = 'build';\n"
RC_ZH = ("use Cwd qw(abs_path);\n$ENV{'TEXINPUTS'} = '.' . $search_path_separator . abs_path('..') . "
         "$search_path_separator . ($ENV{'TEXINPUTS'} // '');\nensure_path('BIBINPUTS', abs_path('..'));\n"
         "$pdf_mode = 5;\n$out_dir = 'build';\n")
TOML = """[[docs]]
id = "main"
name = "正文"
kind = "manuscript"
root = "manuscript"
zh = "zh/main.tex"
en = "main.tex"
build = { zh = "latexmk -xelatex main.tex", en = "latexmk -pdf main.tex" }
page_limit = 10

[render]
x = 1
"""


@pytest.fixture(autouse=True)
def _no_enclosing_git(tmp_path, monkeypatch):
    """pytest 临时目录可能落在某个 git 仓库里（被忽略）；不让非 git 稿件的测试误认到它。"""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))


def make_paper(repo: Path, git: bool) -> Path:
    paper = repo / "2026-fake"
    ms = paper / "manuscript"
    (ms / "zh" / "sections").mkdir(parents=True)
    (ms / "sections").mkdir()
    (ms / "figures").mkdir()
    (ms / "main.tex").write_text(EN_MAIN, encoding="utf-8")
    (ms / "sections" / "intro.tex").write_text("%%¶ i1 zh=aaaa1111\nIntro.\n", encoding="utf-8")
    (ms / "zh" / "sections" / "intro.tex").write_text("%%¶ i1\n引言。\n", encoding="utf-8")
    (ms / "zh" / "main.tex").write_text(ZH_MAIN, encoding="utf-8")
    (ms / "lang-en.tex").write_text("% en\n", encoding="utf-8")
    (ms / "zh" / "lang-zh.tex").write_text("% zh\n", encoding="utf-8")
    (ms / "latexmkrc").write_text(RC_EN, encoding="utf-8")
    (ms / "zh" / "latexmkrc").write_text(RC_ZH, encoding="utf-8")
    (ms / "glossary.tsv").write_text("中文\t英文\t备注\n你好\thello\t\n", encoding="utf-8")
    (ms / "refs.bib").write_text("@article{a,title={t}}\n", encoding="utf-8")
    (paper / "paper-review.toml").write_text(TOML, encoding="utf-8")
    if git:
        for cmd in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"]):
            subprocess.run(["git", "-C", str(repo), *cmd], check=True, capture_output=True)
    return paper


def run(repo, state, *extra, capsys):
    code = cli.main(["migrate-langs", "--repo", str(repo), "--state-dir", str(state), "--paper", "2026-fake", *extra])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_strip_zh_marks_keeps_other_metadata():
    text, n = strip_zh_marks("%%¶ p1 zh=abcd1234 kind=claim\nbody\n")
    assert n == 1 and text == "%%¶ p1 kind=claim\nbody\n"


def test_plan_does_not_write(tmp_path, capsys):
    paper = make_paper(tmp_path / "repo", git=False)
    before = sorted(p.relative_to(paper).as_posix() for p in paper.rglob("*"))
    code, out, _ = run(tmp_path / "repo", tmp_path / "st", capsys=capsys)
    assert code == 0 and "预览" in out and "langs/zh" in out
    assert sorted(p.relative_to(paper).as_posix() for p in paper.rglob("*")) == before


def test_write_non_git_makes_backup_and_migrates(tmp_path, capsys):
    paper = make_paper(tmp_path / "repo", git=False)
    ms = paper / "manuscript"
    backup = tmp_path / "bk" / "backup-fake"
    code, out, err = run(tmp_path / "repo", tmp_path / "st", "--write", "--backup-dir", str(backup), capsys=capsys)
    assert code == 0, out + err
    assert (backup / "manuscript" / "main.tex").is_file() or (backup / "manuscript").is_dir()
    manifest = (tmp_path / "bk" / "backup-fake.sha256").read_text(encoding="utf-8")
    assert "manuscript/main.tex" in manifest
    assert not (ms / "main.tex").exists() and not (ms / "zh").exists()
    en, zh = (ms / "langs/en/main.tex").read_text(encoding="utf-8"), (ms / "langs/zh/main.tex").read_text(encoding="utf-8")
    assert "\\input{lang}" in en and "\\input{lang}" in zh and "lang-en" not in en
    assert "zh=" not in en and "kind=claim" in en
    assert "{../../../figures/}" in en and "{../zh/}" in en  # manuscript/../figures -> langs/en 下 ../../../figures
    assert (ms / "langs/en/lang.tex").is_file() and (ms / "langs/zh/lang.tex").is_file()
    assert "abs_path('../..')" in (ms / "langs/zh/latexmkrc").read_text(encoding="utf-8")
    assert (ms / "glossary.tsv").read_text(encoding="utf-8").startswith("zh\ten\tnote")
    state = json.loads((ms / "SYNC.json").read_text(encoding="utf-8"))
    assert state["schema"] == "paper.lang_sync.v2" and state["langs"] == ["zh", "en"]
    cfg = tomllib.loads((paper / "paper-review.toml").read_text(encoding="utf-8"))
    doc = cfg["docs"][0]
    assert cfg["langs"] == ["zh", "en"] and doc["main"] == "main.tex" and "zh" not in doc and doc["page_limit"] == 10
    assert cfg["render"] == {"x": 1}


def test_write_git_uses_git_mv(tmp_path, capsys):
    paper = make_paper(tmp_path / "repo", git=True)
    code, out, err = run(tmp_path / "repo", tmp_path / "st", "--write", capsys=capsys)
    assert code == 0, out + err
    status = subprocess.run(["git", "-C", str(tmp_path / "repo"), "status", "--porcelain"], capture_output=True, text=True).stdout
    assert "R " in status and "manuscript/langs/zh/main.tex" in status


def test_dirty_git_refuses(tmp_path, capsys):
    paper = make_paper(tmp_path / "repo", git=True)
    (paper / "manuscript" / "main.tex").write_text(EN_MAIN + "% dirty\n", encoding="utf-8")
    code, out, err = run(tmp_path / "repo", tmp_path / "st", "--write", capsys=capsys)
    assert code == 2 and (paper / "manuscript" / "main.tex").is_file() and "未提交" in out


def test_already_migrated_reports_only(tmp_path, capsys):
    make_paper(tmp_path / "repo", git=False)
    run(tmp_path / "repo", tmp_path / "st", "--write", "--backup-dir", str(tmp_path / "bk"), capsys=capsys)
    code, out, _ = run(tmp_path / "repo", tmp_path / "st", "--write", capsys=capsys)
    assert code == 0 and "already-migrated" in out


def test_monolingual_config_only(tmp_path, capsys):
    paper = tmp_path / "repo" / "2026-fake"
    paper.mkdir(parents=True)
    (paper / "main.tex").write_text("\\documentclass{ctexart}\n", encoding="utf-8")
    (paper / "paper-review.toml").write_text(
        '[[docs]]\nid = "main"\nname = "论文"\nkind = "manuscript"\nroot = "."\nzh = "main.tex"\nbuild_dir = "."\n'
        'build = { zh = "latexmk -xelatex main.tex" }\n', encoding="utf-8")
    code, out, err = run(tmp_path / "repo", tmp_path / "st", "--write", "--backup-dir", str(tmp_path / "bk"), capsys=capsys)
    assert code == 0, out + err
    cfg = tomllib.loads((paper / "paper-review.toml").read_text(encoding="utf-8"))
    assert cfg["langs"] == ["zh"] and cfg["docs"][0]["files"] == {"zh": "main.tex"}
    assert (paper / "main.tex").is_file() and not (paper / "langs").exists()


def test_mismatched_basename_refuses(tmp_path, capsys):
    paper = make_paper(tmp_path / "repo", git=False)
    toml = (paper / "paper-review.toml").read_text(encoding="utf-8").replace('zh = "zh/main.tex"', 'zh = "zh/other.tex"')
    (paper / "paper-review.toml").write_text(toml, encoding="utf-8")
    code, out, _ = run(tmp_path / "repo", tmp_path / "st", "--write", "--backup-dir", str(tmp_path / "bk"), capsys=capsys)
    assert code == 2 and (paper / "manuscript" / "zh" / "main.tex").is_file()


def test_widen_graphicspath_for_shared_macros():
    src = "\\graphicspath{{../figures/}{../../figures/}}\n% \\graphicspath{{../x/}}\n"
    out, changes = widen_graphicspath(src)
    assert "{../../../figures/}{../../../../figures/}" in out
    assert "../../../x/" not in out
    assert len(changes) == 2
    again, _ = widen_graphicspath(out)
    assert again.count("../../../figures/") == 1 or "../../../../figures/" in again


def test_classify_ref_three_classes():
    from marglot.migrate_langs import classify_ref
    assert classify_ref("manuscript/build_all.sh", "$L main.tex") == "a"
    assert classify_ref("paper-review.toml", 'zh = "zh/main.tex"') == "a"
    assert classify_ref("manuscript/extended/e.tex", r"\externaldocument{build/main}") == "a"
    assert classify_ref("README.md", "中文稿在 zh/ 下") == "b"
    assert classify_ref("manuscript/x.tex", "% see zh/main.tex") == "b"
    assert classify_ref("manuscript/SYNC-changes-r3.md", "zh/main.tex") == "c"
    assert classify_ref("tools/zh_en_sync.py", "zh/") == "c"
    assert classify_ref("记录/round1.txt", "zh/") == "c"


def test_rewrite_unmoved_script_and_extended():
    from marglot.migrate_langs import rewrite_unmoved
    from types import SimpleNamespace
    m = SimpleNamespace(ms=Path("."), rebase=lambda e, a, b: e)
    sh = "L=latexmk\n$L -pdf main.tex\n# $L main.tex\n$L -outdir=build/x e.tex\n"
    new, lines = rewrite_unmoved("build_all.sh", sh, set(), m)
    assert "(cd langs/en && $L -pdf main.tex)" in new and "# $L main.tex" in new
    assert "$L -outdir=build/x e.tex" in new and lines == [2]
    tex = "\\externaldocument[][nocite]{build/main}\n\\externaldocument{build/ext}\n\\input{lang-en}\n% \\input{lang-zh}\n"
    new, lines = rewrite_unmoved("e.tex", tex, {"ext"}, m)
    assert "{langs/en/build/main}" in new and "{build/ext}" in new
    assert "\\input{langs/en/lang}" in new and "% \\input{lang-zh}" in new


def _extra_files(paper: Path) -> None:
    ms = paper / "manuscript"
    (ms / "build_all.sh").write_text("L=latexmk\n$L -pdf main.tex\n", encoding="utf-8")
    (paper / "README.md").write_text("中文是唯一源头，见 zh/main.tex\n", encoding="utf-8")
    (ms / "SYNC-changes-r1.md").write_text("zh/main.tex 改了\n", encoding="utf-8")


def test_plan_counts_per_class_and_rewrites(tmp_path, capsys):
    paper = make_paper(tmp_path / "repo", git=False)
    _extra_files(paper)
    code, out, _ = run(tmp_path / "repo", tmp_path / "st", "--json", capsys=capsys)
    refs = json.loads(out)["old_refs"]
    assert refs["counts"]["a_auto"] >= 1 and refs["counts"]["a_manual"] == 0
    assert refs["counts"]["b"] >= 1 and refs["counts"]["c"] >= 1
    code, out, err = run(tmp_path / "repo", tmp_path / "st", "--write", "--backup-dir", str(tmp_path / "bk"), capsys=capsys)
    assert code == 0, out + err
    assert "(cd langs/en && $L -pdf main.tex)" in (paper / "manuscript" / "build_all.sh").read_text(encoding="utf-8")
    assert "zh/main.tex" in (paper / "README.md").read_text(encoding="utf-8")  # 类 b 不改
    assert "zh/main.tex" in (paper / "manuscript" / "SYNC-changes-r1.md").read_text(encoding="utf-8")  # 类 c 不改


def test_unrewritable_class_a_refuses_write(tmp_path, capsys):
    paper = make_paper(tmp_path / "repo", git=False)
    (paper / "manuscript" / "tool.py").write_text("open('zh/main.tex')\n", encoding="utf-8")
    code, out, _ = run(tmp_path / "repo", tmp_path / "st", "--write", "--backup-dir", str(tmp_path / "bk"), capsys=capsys)
    assert code == 2 and "tool.py" in out and (paper / "manuscript" / "zh" / "main.tex").is_file()


def test_ignored_and_outside_manuscript_refs_are_not_class_a(tmp_path, capsys):
    paper = make_paper(tmp_path / "repo", git=True)
    (tmp_path / "repo" / ".gitignore").write_text("paper-session/\n", encoding="utf-8")
    (paper / "paper-session").mkdir()
    (paper / "paper-session" / "start.sh").write_text("cd zh/ && latexmk\n", encoding="utf-8")
    (paper / "materials").mkdir()
    (paper / "materials" / "gen.py").write_text("print('zh/main.tex')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path / "repo"), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path / "repo"), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                   check=True, capture_output=True)
    (paper / "paper-session" / "ignored.sh").write_text("cd zh/\n", encoding="utf-8")
    code, out, _ = run(tmp_path / "repo", tmp_path / "st", "--json", capsys=capsys)
    refs = json.loads(out)["old_refs"]
    assert refs["counts"]["a_manual"] == 0
    assert any("paper-session/" in x for x in refs["c"]) and any("materials/gen.py" in x for x in refs["b"])
    assert any(x.startswith("paper-review.toml") for x in refs["a_auto"])
