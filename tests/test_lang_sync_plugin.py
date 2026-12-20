"""lang-sync：三语稿的 N 语同步状态、对齐、“以 X 为准”、旧格式拒绝、语言规则文件与命令行。"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from marglot import cli, document
from marglot import config as configmod
from marglot.ext.lang_sync import rules as langrules
from marglot.ext.lang_sync import state as langstate

TRI = Path(__file__).parent / "fixtures" / "trilingual-repo"
INTRO = "sections/intro.tex"


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def make_tri(tmp_path):
    repo = tmp_path / "tri-repo"
    shutil.copytree(TRI, repo)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "demo")
    config = tmp_path / "config.toml"
    config.write_text(f'repo = "{repo}"\n[[papers]]\nid = "tri"\nname = "三语示例"\ndir = "2026-tri-paper"\n'
                      'manuscript = "manuscript"\n', encoding="utf-8")
    cfg = configmod.load(config)
    return cfg, cfg.paper("tri").doc("main").root, config


@pytest.fixture
def tri(tmp_path):
    """三语虚构稿（临时副本）。返回 (cfg, 稿件根目录, 配置路径)。"""
    return make_tri(tmp_path)


def states(cfg, tmp_path):
    _state, built = document.build_doc(cfg, cfg.paper("tri"), tmp_path / "state")
    return {r["id"]: r["sync"] for r in built.doc["rows"] if r.get("id") and r.get("sync")}


def sync(config, *argv):
    return cli.main(["sync", *argv, "--paper", "tri", "--config", str(config)])


def edit(root, lang, old, new, path=INTRO):
    f = root / "langs" / lang / path
    text = f.read_text(encoding="utf-8")
    assert old in text
    f.write_text(text.replace(old, new), encoding="utf-8")


def aligned(tri, capsys):
    cfg, root, config = tri
    assert sync(config, "align", "--all", "--by", "测试") in (0, 1)
    capsys.readouterr()
    return cfg, root, config


def test_three_lang_without_state_is_taken_by_lang_sync(tri, tmp_path):
    cfg, _root, _ = tri
    assert langstate.version(cfg.paper("tri").doc("main")) is None
    got = states(cfg, tmp_path)
    assert got["intro-01"]["state"] == "unaligned" and "langs" in got["intro-01"]
    assert got["intro-02"]["state"] == "missing" and got["intro-02"]["missing"] == ["es"]
    assert set(got["intro-01"]["langs"]) == {"zh", "en", "es"}


def test_align_makes_synced_and_missing_stays(tri, tmp_path, capsys):
    cfg, root, _ = aligned(tri, capsys)
    assert langstate.version(cfg.paper("tri").doc("main")) == 2
    data = json.loads(langstate.sync_file(cfg.paper("tri").doc("main")).read_text(encoding="utf-8"))
    assert data["schema"] == "paper.lang_sync.v2"
    got = states(cfg, tmp_path)
    assert {got[i]["state"] for i in ("title-01", "abs-01", "intro-00", "intro-01")} == {"synced"}
    assert got["intro-02"]["state"] == "missing"


def test_ahead_behind_diverged_and_deleted(tri, tmp_path, capsys):
    cfg, root, _ = aligned(tri, capsys)
    edit(root, "zh", "地位对等", "地位完全对等")
    got = states(cfg, tmp_path)["intro-01"]
    assert got["state"] == "ahead" and got["langs"] == {"zh": "ahead", "en": "behind", "es": "behind"}
    edit(root, "en", "an equal", "an equal peer")
    got = states(cfg, tmp_path)["intro-01"]
    assert got["state"] == "diverged" and got["langs"]["zh"] == got["langs"]["en"] == "diverged"
    assert got["langs"]["es"] == "behind"
    # 在 es 里删掉已对齐的段：该语言为“已删于”
    f = root / "langs" / "es" / INTRO
    f.write_text(f.read_text(encoding="utf-8").replace("%%¶ intro-00\n\\section{Introducción}\n", ""), encoding="utf-8")
    after = states(cfg, tmp_path)
    assert any(v["langs"].get("es") in ("deleted_in", "missing") for v in after.values())


def test_prefer_marks_other_languages_without_editing_text(tri, tmp_path, capsys):
    cfg, root, config = aligned(tri, capsys)
    edit(root, "zh", "地位对等", "地位完全对等")
    edit(root, "en", "an equal", "an equal peer")
    before = {lang: (root / "langs" / lang / INTRO).read_bytes() for lang in ("zh", "en", "es")}
    assert sync(config, "align", "intro-01", "--prefer", "zh", "--by", "审阅者") in (0, 1)
    capsys.readouterr()
    after = {lang: (root / "langs" / lang / INTRO).read_bytes() for lang in ("zh", "en", "es")}
    assert before == after
    got = states(cfg, tmp_path)["intro-01"]
    assert got["langs"]["zh"] == "ahead" and got["langs"]["en"] == "behind"
    text = langstate.sync_file(cfg.paper("tri").doc("main")).read_text(encoding="utf-8")
    assert "以 zh 为准" in text and "审阅者" in text


def test_prefer_requires_diverged(tri, tmp_path, capsys):
    cfg, root, config = aligned(tri, capsys)
    edit(root, "zh", "地位对等", "地位完全对等")  # 只有 zh 变：ahead
    assert sync(config, "align", "intro-01", "--prefer", "zh") == 2


def test_web_routes_align_and_prefer_record_user(tri, tmp_path, capsys):
    from fastapi.testclient import TestClient

    from conftest import tbl
    from marglot.server import create_app

    cfg, root, _ = aligned(tri, capsys)
    client = TestClient(create_app(cfg, "tri", tmp_path / "st", plugin_table=tbl()), base_url="http://127.0.0.1")
    h = {"X-Paper-Review": "1"}
    url = "/api/papers/tri/docs/main/sync"
    assert client.post(url + "/align", json={"ids": ["intro-01"]}).status_code in (400, 403)  # 无防护头
    edit(root, "zh", "地位对等", "地位完全对等")
    edit(root, "en", "an equal", "an equal peer")
    assert client.post(url + "/prefer", json={"id": "intro-01", "prefer": "en"}, headers=h).status_code == 200
    assert client.post(url + "/align", json={"ids": ["intro-01"]}, headers=h).status_code == 200
    assert client.post(url + "/align", json={"ids": []}, headers=h).status_code == 422
    assert states(cfg, tmp_path)["intro-01"]["state"] == "synced"
    assert "用户" in langstate.sync_file(cfg.paper("tri").doc("main")).read_text(encoding="utf-8")


def test_v1_requires_migration(tmp_path):
    from marglot.ext.lang_sync import LangSync

    cfg, root, _config = make_tri(tmp_path)
    doc = cfg.paper("tri").doc("main")
    (root / "SYNC.json").write_text(json.dumps({"schema": "paper.zh_en_sync.v1", "paragraphs": {}}), encoding="utf-8")
    assert langstate.version(doc) == 1 and not langstate.owned(doc)
    with pytest.raises(ValueError, match="migrate-langs"):
        LangSync(None).call(doc, "align", ["--all"])
    (root / "SYNC.json").write_text(json.dumps({"schema": "paper.lang_sync.v2", "paragraphs": {}}), encoding="utf-8")
    assert langstate.version(doc) == 2 and langstate.owned(doc)


def test_rules_file_comes_from_language_profile():
    def profile():
        return {"es": {"number": "dot-thousands", "term_match": "word-boundary"}}

    rules = langrules.build([("p", profile)], ["es"])
    assert rules["es"]["decimal"] == "," and rules["es"]["term_match"] == "word"
    with langrules.rules_file([("p", profile)], ["es"]) as name:
        assert json.loads(Path(name).read_text(encoding="utf-8"))["es"]["decimal"] == ","
    assert not Path(name).exists()


def test_cli_status_tasks_check_mark(tri, capsys):
    _cfg, _root, config = aligned(tri, capsys)
    assert sync(config, "status") in (0, 1)
    assert "intro-01" in capsys.readouterr().out
    assert sync(config, "check") in (0, 1)
    capsys.readouterr()
    assert sync(config, "tasks", "--since", "HEAD") in (0, 1)
