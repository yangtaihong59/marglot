"""三语（zh / en / es）langs/<lang>/ 布局：配置解析、行模型 cells、语言档案、对齐统计。"""

import shutil
import subprocess
from pathlib import Path

import pytest

from marglot import config as configmod
from marglot import document

TRI = Path(__file__).parent / "fixtures" / "trilingual-repo"


@pytest.fixture
def tri_cfg(tmp_path):
    repo = tmp_path / "tri-repo"
    shutil.copytree(TRI, repo)
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-qm", "demo"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    config = tmp_path / "config.toml"
    config.write_text(f'repo = "{repo}"\n[[papers]]\nid = "tri"\nname = "三语示例"\ndir = "2026-tri-paper"\n'
                      'manuscript = "manuscript"\n', encoding="utf-8")
    return configmod.load(config)


def test_config_resolves_three_langs(tri_cfg):
    doc = tri_cfg.paper("tri").doc("main")
    assert doc.langs() == ["zh", "en", "es"]
    assert doc.main("es") == "langs/es/main.tex"
    assert doc.lang_dir("es").name == "es"


def test_payload_has_all_three_languages(tri_cfg, tmp_path):
    state, built = document.build_doc(tri_cfg, tri_cfg.paper("tri"), tmp_path / "state")
    payload = built.doc
    assert payload["langs"] == ["zh", "en", "es"]
    rows = {r["id"]: r for r in payload["rows"] if r.get("id")}
    cells = rows["intro-01"]["cells"]
    assert set(cells) == {"zh", "en", "es"} and all(cells.values())
    assert payload["profiles"]["es"]["name"] == "Spanish"
    two = rows["intro-02"]["cells"]
    assert two["zh"] and two["en"] and two["es"] is None
    stats = built.stats
    assert stats["blocks"]["es"] < stats["blocks"]["zh"]
    assert "intro-02" in stats["missing"]["es"]


def test_spanish_english_review_without_chinese(tri_cfg, tmp_path):
    paper = tri_cfg.paper("tri")
    manifest = paper.dir / "paper-review.toml"
    manifest.write_text(manifest.read_text().replace('["zh", "en", "es"]', '["es", "en"]'))
    _, built = document.build_doc(tri_cfg, paper, tmp_path / "state")
    assert built.doc["langs"] == ["es", "en"]
    row = next(r for r in built.doc["rows"] if r.get("id") == "intro-01")
    assert set(row["cells"]) == {"es", "en"}
    assert set(row["sync"]["langs"]) == {"es", "en"}
