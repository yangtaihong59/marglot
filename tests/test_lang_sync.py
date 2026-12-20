"""lang_sync：N 方对等同步门禁（zh/en/es 虚构稿件，临时目录与临时 git 仓库）。"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "marglot" / "ext" / "lang_sync" / "lang_sync.py"
_spec = importlib.util.spec_from_file_location("lang_sync_under_test", SCRIPT)
ls = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = ls
_spec.loader.exec_module(ls)

BODY = {
    "zh": {"a": "实验重复 3.5 次，见\\ref{fig:x}。", "b": "特权监督提高了稳定性。", "c": "第三段。"},
    "en": {"a": "The experiment is repeated 3.5 times, see \\ref{fig:x}.", "b": "Privileged supervision improves stability.", "c": "Third."},
    "es": {"a": "El experimento se repite 3,5 veces, véase \\ref{fig:x}.", "b": "La supervisión privilegiada mejora la estabilidad.", "c": "Tercera."},
}


def write_lang(base: Path, lang: str, bodies: dict[str, str]) -> None:
    base.mkdir(parents=True, exist_ok=True)
    text = "\\begin{document}\n" + "".join(f"%%¶ {k}\n{v}\n\n" for k, v in bodies.items())
    (base / "main.tex").write_text(text, encoding="utf-8")


@pytest.fixture()
def ms(tmp_path):
    root = tmp_path / "ms"
    for lang, bodies in BODY.items():
        write_lang(root / "langs" / lang, lang, bodies)
    (root / "glossary.tsv").write_text("zh\ten\tes\tnote\n特权监督\tprivileged supervision\tsupervisión privilegiada\t\n", encoding="utf-8")
    return root


def run(capsys, *argv):
    code = ls.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def jrun(capsys, cmd, root, *extra):
    code, out, err = run(capsys, cmd, "--root", str(root), "--json", *extra)
    return code, (json.loads(out) if out.strip() else None), err


def status_map(result):
    return {r["id"]: r for r in result["paragraphs"]}


def test_unaligned_then_synced(ms, capsys):
    code, res, _ = jrun(capsys, "status", ms)
    assert code == 1
    assert {r["status"] for r in res["paragraphs"]} == {"unaligned"}
    assert run(capsys, "align", "--root", str(ms), "--all")[0] == 0
    code, res, _ = jrun(capsys, "status", ms)
    assert code == 0
    assert {r["status"] for r in res["paragraphs"]} == {"synced"}


def test_ahead_behind_diverged(ms, capsys):
    run(capsys, "align", "--root", str(ms), "--all")
    write_lang(ms / "langs" / "en", "en", {**BODY["en"], "a": "Changed English."})
    _, res, _ = jrun(capsys, "status", ms)
    a = status_map(res)["a"]
    assert a["status"] == "ahead"
    assert a["langs"]["en"]["status"] == "ahead" and a["langs"]["zh"]["status"] == "behind" and a["langs"]["es"]["status"] == "behind"
    write_lang(ms / "langs" / "es", "es", {**BODY["es"], "a": "Cambiado."})
    _, res, _ = jrun(capsys, "status", ms)
    assert status_map(res)["a"]["status"] == "diverged"


def test_missing_deleted_retired(ms, capsys):
    run(capsys, "align", "--root", str(ms), "--all")
    write_lang(ms / "langs" / "es", "es", {k: v for k, v in BODY["es"].items() if k != "c"})
    _, res, _ = jrun(capsys, "status", ms)
    assert status_map(res)["c"]["status"] == "deleted_in"
    for lang in ("zh", "en"):
        write_lang(ms / "langs" / lang, lang, {k: v for k, v in BODY[lang].items() if k != "c"})
    _, res, _ = jrun(capsys, "status", ms)
    assert "c" in res["retired_pending"]
    code, res, _ = jrun(capsys, "align", ms, "c")
    assert code == 0
    state = json.loads((ms / "SYNC.json").read_text(encoding="utf-8"))
    assert "c" in state["retired_ids"] and "c" not in state["paragraphs"]


def test_missing_in_new_language(ms, capsys):
    run(capsys, "align", "--root", str(ms), "--all")
    write_lang(ms / "langs" / "en", "en", {**BODY["en"], "d": "New."})
    _, res, _ = jrun(capsys, "status", ms)
    assert status_map(res)["d"]["status"] == "missing"


def test_align_only_requires_note_and_updates_one_language(ms, capsys):
    run(capsys, "align", "--root", str(ms), "--all")
    write_lang(ms / "langs" / "en", "en", {**BODY["en"], "b": "Privileged supervision improves stability a lot."})
    code, _, err = run(capsys, "align", "--root", str(ms), "--only", "en", "b")
    assert code == 2 and "note" in err
    assert run(capsys, "align", "--root", str(ms), "--only", "en", "--note", "仅措辞", "b")[0] == 0
    _, res, _ = jrun(capsys, "status", ms)
    assert status_map(res)["b"]["status"] == "synced"
    state = json.loads((ms / "SYNC.json").read_text(encoding="utf-8"))
    assert state["paragraphs"]["b"]["only"] == "en" and state["paragraphs"]["b"]["note"] == "仅措辞"


def test_check_numbers_localized_and_clean(ms, capsys):
    code, res, _ = jrun(capsys, "check", ms)
    assert code == 0, res["warnings"]
    assert res["paragraphs"] == {"zh": 3, "en": 3, "es": 3}


def test_check_number_mismatch_and_structure(ms, capsys):
    write_lang(ms / "langs" / "es", "es", {**BODY["es"], "a": "El experimento se repite 4,5 veces, véase \\ref{fig:y}."})
    code, res, _ = jrun(capsys, "check", ms)
    assert code == 1
    codes = {w["code"] for w in res["warnings"]}
    assert any("number" in c for c in codes) and any("ref" in c for c in codes)
    write_lang(ms / "langs" / "es", "es", {"b": BODY["es"]["b"], "a": BODY["es"]["a"], "c": BODY["es"]["c"]})
    _, res, _ = jrun(capsys, "check", ms)
    assert "order_mismatch" in {w["code"] for w in res["warnings"]}


def _terms(res):
    return [w for w in res["warnings"] if w["code"] == "terminology"], [h for h in res["terminology_hints"] if h["code"] == "terminology_hint"]


def test_terminology_default_is_hint_only(ms, capsys):
    write_lang(ms / "langs" / "zh", "zh", {**BODY["zh"], "b": "稳定性提高了。"})
    code, res, _ = jrun(capsys, "check", ms)
    warns, hints = _terms(res)
    assert not warns and hints and hints[0]["id"] == "b" and hints[0]["missing_in"] == ["zh"]
    assert code == 0


def test_terminology_required_is_warning(ms, capsys):
    (ms / "glossary.tsv").write_text("zh\ten\tes\tnote\n特权监督\tprivileged supervision\tsupervisión privilegiada\t[必需] 全文统一\n", encoding="utf-8")
    write_lang(ms / "langs" / "zh", "zh", {**BODY["zh"], "b": "稳定性提高了。"})
    code, res, _ = jrun(capsys, "check", ms)
    warns, hints = _terms(res)
    assert warns and warns[0]["id"] == "b" and not hints
    assert code == 1


def test_terminology_generic_stays_hint(ms, capsys):
    (ms / "glossary.tsv").write_text("zh\ten\tes\tnote\n特权监督\tprivileged supervision\tsupervisión privilegiada\t[泛词] 常见词\n", encoding="utf-8")
    write_lang(ms / "langs" / "zh", "zh", {**BODY["zh"], "b": "稳定性提高了。"})
    _, res, _ = jrun(capsys, "check", ms)
    warns, hints = _terms(res)
    assert not warns and hints


def test_terminology_only_canonical_triggers_alternates_count_as_present(ms, capsys):
    (ms / "glossary.tsv").write_text(
        "zh\ten\tes\tnote\n特权监督\tprivileged supervision | privileged\tsupervisión privilegiada\t[必需]\n", encoding="utf-8"
    )
    # 只有备选写法 privileged 出现、中文缺术语：备选写法不触发
    write_lang(ms / "langs" / "zh", "zh", {**BODY["zh"], "b": "稳定性提高了。"})
    write_lang(ms / "langs" / "en", "en", {**BODY["en"], "b": "Privileged data improves stability."})
    write_lang(ms / "langs" / "es", "es", {**BODY["es"], "b": "Mejora la estabilidad."})
    _, res, _ = jrun(capsys, "check", ms)
    warns, hints = _terms(res)
    assert not warns and not hints
    # 规范写法触发；es 缺失才报
    write_lang(ms / "langs" / "en", "en", {**BODY["en"], "b": "Privileged supervision improves stability."})
    _, res, _ = jrun(capsys, "check", ms)
    warns, _ = _terms(res)
    assert warns and set(warns[0]["missing_in"]) == {"zh", "es"} and warns[0]["present_in"] == ["en"]
    # 对方只用备选写法，也算已出现
    write_lang(ms / "langs" / "es", "es", {**BODY["es"], "b": "La supervisión privilegiada mejora la estabilidad."})
    write_lang(ms / "langs" / "zh", "zh", {**BODY["zh"], "b": "特权监督提高了稳定性。"})
    write_lang(ms / "langs" / "en", "en", {**BODY["en"], "b": "Privileged data improves stability."})
    _, res, _ = jrun(capsys, "check", ms)
    warns, hints = _terms(res)
    assert not warns and not hints


def test_legacy_three_column_glossary(ms, capsys):
    (ms / "glossary.tsv").write_text("中文\t英文\t备注\n特权监督\tprivileged supervision\t\n", encoding="utf-8")
    code, res, _ = jrun(capsys, "check", ms, "--langs", "zh,en")
    assert code == 0, res["warnings"]


def test_lang_rules_override(ms, capsys, tmp_path):
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps({"es": {"decimal": ".", "thousands": ","}}), encoding="utf-8")
    code, res, _ = jrun(capsys, "check", ms, "--lang-rules", str(rules))
    assert code == 1
    assert any("number" in w["code"] for w in res["warnings"])


def test_lang_dir_option_and_errors(ms, capsys):
    code, _, err = run(capsys, "status", "--root", str(ms), "--langs", "zh,xx")
    assert code == 2 and "error" in err
    code, _, _ = run(capsys, "status", "--root", str(ms / "nonexistent"))
    assert code == 2


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def test_mark_and_tasks_in_temp_repo(ms, capsys, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}.items():
        monkeypatch.setenv(k, v)
    repo = ms.parent
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    git(repo, "tag", "lang-sync/3")
    run(capsys, "align", "--root", str(ms), "--all")
    code, res, err = jrun(capsys, "mark", ms)
    assert code == 0 and res["tag"] == "lang-sync/4", (code, res, err)
    assert "lang-sync/4" in git(repo, "tag", "--list").split()
    assert "lang-sync/4" in (ms / "SYNC.md").read_text(encoding="utf-8")
    # 已有标签后改一段，tasks --since 列出需要跟进的目标语言
    write_lang(ms / "langs" / "en", "en", {**BODY["en"], "a": "The experiment is repeated 3.5 times again, see \\ref{fig:x}."})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "edit en")
    code, res, _ = jrun(capsys, "tasks", ms, "--since", "lang-sync/4")
    assert "a" in json.dumps(res, ensure_ascii=False)
    out = ms.parent / "tasks.md"
    run(capsys, "tasks", "--root", str(ms), "--since", "lang-sync/4", "--to", "zh", "--output", str(out))
    assert out.is_file()
    # 未同步时 mark 不打标签
    code, res, _ = jrun(capsys, "mark", ms)
    assert code == 1 and "tag" not in res


def test_import_v1(tmp_path, capsys):
    root = tmp_path / "old"
    zh = {"a": "中文甲。", "b": "中文乙。"}
    en = {"a": "English A.", "b": "English B."}
    write_lang(root / "zh", "zh", zh)
    sha = {k: ls.fingerprint(v + "\n\n") for k, v in zh.items()}
    (root / "main.tex").write_text(
        "\\begin{document}\n" + "".join(f"%%¶ {k} zh={sha[k]}\n{v}\n\n" for k, v in en.items()), encoding="utf-8"
    )
    out = tmp_path / "v2.json"
    code, text, err = run(capsys, "import-v1", "--root", str(root), "--output", str(out), "--json")
    assert code == 0, err
    res = json.loads(text)
    assert res["paragraphs"] == 2 and res["zh_marker_missing"] == []
    state = json.loads(out.read_text(encoding="utf-8"))
    assert state["schema"] == "paper.lang_sync.v2"
    assert state["paragraphs"]["a"]["agreed"]["zh"] == sha["a"]
    assert not (root / "SYNC.json").exists()  # 只写 --output
    code, text, _ = run(capsys, "status", "--root", str(root), "--lang-dir", f"zh={root/'zh'}", "--lang-dir", f"en={root}", "--state", str(out), "--json")
    assert code == 0, text
