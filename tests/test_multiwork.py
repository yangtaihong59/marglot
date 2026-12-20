"""多工作（论文自动发现）、多文档（paper-review.toml / 自动猜测）、批注 doc 维度迁移与切换不串库。

合成论文与批注库都放在临时目录。
"""

from __future__ import annotations

import sqlite3
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marglot import cli, config as configmod
from marglot.document import PaperState
from conftest import tbl
from marglot.server import create_app
from marglot.store import Store

H = {"X-Paper-Review": "1"}


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def mini_paper(root: Path, name: str, letter: bool = True) -> Path:
    """一篇最小论文：中英正文（带 %%¶ 编号）与只有英文的 cover letter。"""
    paper = root / name
    ms = paper / "manuscript-ieee"
    write(ms / "main.tex", r"""
        \documentclass{article}
        \begin{document}
        %%¶ intro-01 zh=00000000
        Hello world.
        \end{document}
        """)
    write(ms / "zh" / "main.tex", r"""
        \documentclass{article}
        \begin{document}
        %%¶ intro-01
        你好，世界。
        \end{document}
        """)
    if letter:
        write(paper / "letters" / "cover_letter.tex", r"""
            \documentclass{letter}
            \begin{document}
            Dear Editor,

            We submit our manuscript.
            \end{document}
            """)
    return paper


@pytest.fixture()
def sandbox(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "tools").mkdir()
    mini_paper(repo, "2030-a")
    mini_paper(repo, "2030-b", letter=False)
    cfg_path = write(tmp_path / "config.toml", f"""
        repo = "{repo}"
        [plugins]
        enable = ["builds", "lang-sync", "evidence", "evidence-ui", "round-events"]
        [server]
        port = 8790
        """)
    return repo, configmod.load(cfg_path), tmp_path / "state"


def test_discovery_and_guess(sandbox):
    repo, cfg, _ = sandbox
    assert [p.name for p in cfg.papers] == ["2030-a", "2030-b"]
    docs, info = cfg.paper("2030-a").docs()
    assert not info["declared"]
    assert [(d.id, d.kind, tuple(d.langs())) for d in docs] == [
        ("main", "manuscript", ("zh", "en")), ("cover_letter", "cover-letter", ("en",))]
    assert all(d.source == "guessed" for d in docs)
    # 新增论文：刷新即识别；删除同理。
    mini_paper(repo, "2030-c", letter=False)
    assert "2030-c" in [p.name for p in cfg.papers]
    import shutil
    shutil.rmtree(repo / "2030-c")
    assert "2030-c" not in [p.name for p in cfg.papers]


def test_declaration_overrides_guess_and_roundtrip(sandbox):
    repo, cfg, _ = sandbox
    paper = cfg.paper("2030-a")
    text = configmod.declaration_toml(paper)
    write(repo / "2030-a" / "paper-review.toml", text.replace('name = "Cover letter"', 'name = "致编辑信"'))
    docs, info = paper.docs()
    assert info["declared"] and [d.name for d in docs] == ["正文", "致编辑信"]
    assert all(d.source == "declared" for d in docs)
    # 越界路径被拒绝，退回猜测并给出提示。
    write(repo / "2030-a" / "paper-review.toml", '[[docs]]\nid = "x"\nen = "../../etc/passwd.tex"\n')
    docs, info = paper.docs()
    assert not info["declared"] and info["errors"] and docs[0].id == "main"


def test_api_docs_documents_and_isolation(sandbox):
    repo, cfg, state = sandbox
    client = TestClient(create_app(cfg, "2030-a", state), base_url="http://127.0.0.1")
    papers = client.get("/api/papers").json()
    assert [p["id"] for p in papers["papers"]] == ["2030-a", "2030-b"]
    docs = client.get("/api/papers/2030-a/docs").json()
    assert [d["id"] for d in docs["docs"]] == ["main", "cover_letter"] and docs["declared"] is False
    assert "toml" in client.get("/api/papers/2030-a/docs/declaration").json()

    main = client.get("/api/papers/2030-a/document").json()
    assert main["document"]["id"] == "main" and main["stats"]["aligned"] == 1
    letter = client.get("/api/papers/2030-a/document?doc=cover_letter").json()
    assert letter["document"]["monolingual"] == "en"
    rows = [r for r in letter["rows"] if r["type"] == "block"]
    assert rows and all("sync" not in r and not r["cells"].get("zh") for r in rows), [r["cells"] for r in rows]
    assert client.get("/api/papers/2030-a/document?doc=nope").status_code == 404

    # 批注按文档分开；论文之间各有各的库。
    note_main = client.post("/api/papers/2030-a/annotations", headers=H,
                            json={"para_id": "intro-01", "text": "正文批注"}).json()
    note_letter = client.post("/api/papers/2030-a/annotations", headers=H,
                              json={"doc": "cover_letter", "para_id": rows[0]["id"], "text": "信的批注"}).json()
    assert note_main["doc"] == "main" and note_letter["doc"] == "cover_letter"
    assert client.post("/api/papers/2030-a/annotations", headers=H,
                       json={"doc": "nope", "para_id": "x", "text": "t"}).status_code == 404
    listed = client.get("/api/papers/2030-a/annotations?doc=cover_letter").json()
    assert [n["text"] for n in listed["annotations"]] == ["信的批注"]
    assert listed["doc_counts"]["main"]["current"] == 1 and listed["doc_counts"]["cover_letter"]["current"] == 1
    assert client.get("/api/papers/2030-b/annotations").json()["annotations"] == []
    assert (state / "2030-a" / "annotations.sqlite").is_file() and (state / "2030-b" / "annotations.sqlite").is_file()

    # 已读也按文档分开。
    client.put("/api/papers/2030-a/reads?doc=cover_letter", headers=H, json={"para_id": rows[0]["id"], "read": True})
    assert client.get("/api/papers/2030-a/reads").json()["reads"] == {}
    assert rows[0]["id"] in client.get("/api/papers/2030-a/reads?doc=cover_letter").json()["reads"]

    # 轮次按论文：一次提交覆盖两个文档。
    sub = client.post("/api/papers/2030-a/rounds/submit", headers=H, json={}).json()
    assert sub["submitted"]["count"] == 2
    events = list((state / "2030-a" / "events").glob("round-1-*.json"))
    assert events and '"cover_letter": 1' in events[0].read_text(encoding="utf-8")

    # 重建：单个文档、全部文档、全部论文。
    assert client.post("/api/papers/2030-a/rebuild?doc=cover_letter", headers=H).json()["ok"]
    res = client.post("/api/papers/2030-a/rebuild?doc=all", headers=H).json()
    assert res["ok"] and [r["doc"] for r in res["results"]] == ["main", "cover_letter"]
    assert len(client.post("/api/rebuild-all", headers=H).json()["results"]) == 3
    status = client.get("/api/papers/2030-a/docs").json()["docs"][1]["status"]
    assert status["parsed"]["ok"] and status["state"] == "missing"  # 没有 PDF


def test_compile_runs_declared_command(sandbox):
    repo, cfg, state = sandbox
    write(repo / "2030-b" / "paper-review.toml", """
        [[docs]]
        id = "main"
        root = "manuscript-ieee"
        zh = "zh/main.tex"
        en = "main.tex"
        build = { en = ["python3", "-c", "import pathlib; pathlib.Path('build').mkdir(exist_ok=True); pathlib.Path('build/main.pdf').write_text('x')"] }
        """)
    # python3 不在 builds 默认允许的编译命令里，须在 [plugins.builds] tools 中显式追加（P2 外部命令白名单）
    client = TestClient(create_app(cfg, "2030-b", state, plugin_table=tbl(builds={"tools": ["python3"]})),
                        base_url="http://127.0.0.1")
    res = client.post("/api/papers/2030-b/rebuild?compile=1", headers=H).json()
    assert res["compile"]["ok"] and (repo / "2030-b" / "manuscript-ieee" / "build" / "main.pdf").is_file()
    st = client.get("/api/papers/2030-b/docs").json()["docs"][0]["status"]
    assert st["can_compile"] and st["compile"]["ok"] and st["pdf"]["en"]["built_at"]


def make_v1_db(path: Path, paper: str) -> None:
    """旧版（无 doc 列）批注库。"""
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE annotations (id INTEGER PRIMARY KEY AUTOINCREMENT, paper TEXT NOT NULL, para_id TEXT NOT NULL,
            lang TEXT NOT NULL DEFAULT 'auto' CHECK (lang IN ('zh', 'en', 'both', 'auto')),
            category TEXT NOT NULL DEFAULT '其他', quote TEXT, text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'addressed', 'declined', 'closed')),
            reply TEXT, round INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            author TEXT NOT NULL DEFAULT 'user', zh_sha TEXT, en_sha TEXT, replied_at TEXT, client_request_id TEXT,
            parent_id INTEGER, tags TEXT, para_ids TEXT);
        CREATE TABLE reads (paper TEXT NOT NULL, para_id TEXT NOT NULL, zh_sha TEXT, en_sha TEXT, read_at TEXT NOT NULL,
            PRIMARY KEY (paper, para_id));
        CREATE TABLE rounds (paper TEXT NOT NULL, round INTEGER NOT NULL, started_at TEXT NOT NULL, submitted_at TEXT,
            commit_sha TEXT, sync_tag TEXT, note TEXT, PRIMARY KEY (paper, round));
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    conn.execute("INSERT INTO rounds VALUES (?, 1, '2026-01-01T00:00:00+00:00', '2026-01-02T00:00:00+00:00', 'abc', NULL, NULL)",
                 (paper,))
    for i in range(3):
        conn.execute("INSERT INTO annotations (paper, para_id, text, round, created_at, updated_at, reply) "
                     "VALUES (?, ?, ?, 1, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00', ?)",
                     (paper, f"intro-0{i}", f"旧批注 {i}", "已改" if i else None))
    conn.execute("INSERT INTO reads VALUES (?, 'intro-01', 'a', 'b', '2026-01-01T00:00:00+00:00')", (paper,))
    conn.commit()
    conn.close()


def test_v1_store_migrates_to_main_with_backup(tmp_path):
    path = tmp_path / "annotations.sqlite"
    make_v1_db(path, "p")
    store = Store(path, "p")
    backups = list(tmp_path.glob("annotations.backup-*.sqlite"))
    assert len(backups) == 1
    old = sqlite3.connect(backups[0])
    assert "doc" not in [r[1] for r in old.execute("PRAGMA table_info(annotations)")]
    notes = store.list()
    assert [n["doc"] for n in notes] == ["main"] * 3 and notes[1]["reply"] == "已改"
    assert store.reads() == {"intro-01": {"shas": {"zh": "a", "en": "b"},
                                          "read_at": "2026-01-01T00:00:00+00:00", "commit_sha": None}}
    assert store.reads("supp") == {}
    # 迁移后同段同内容在不同文档不算重复。
    a = store.create(para_id="x", text="同一句", doc="main")
    b = store.create(para_id="x", text="同一句", doc="supp")
    assert a["id"] != b["id"]
    store.set_read("x", True, doc="supp")
    assert "x" in store.reads("supp") and "x" not in store.reads()
    # 再打开不会重复迁移。
    Store(path, "p")
    assert len(list(tmp_path.glob("annotations.backup-*.sqlite"))) == 1


def test_export_groups_by_doc(sandbox):
    repo, cfg, state = sandbox
    paper = cfg.paper("2030-a")
    store = Store(paper.state_dir(state) / "annotations.sqlite", paper.name)
    store.create(para_id="intro-01", text="正文")
    letter = PaperState(paper, cfg.repo, paper.state_dir(state), "cover_letter").get()
    pid = next(r["id"] for r in letter.doc["rows"] if r["type"] == "block")
    store.create(para_id=pid, text="信", doc="cover_letter")
    out = state / "out"
    assert cli.main(["export", "--config", str(cfg.path), "--state-dir", str(state), "--paper", "2030-a",
                     "--round", "current", "--out", str(out)]) == 0
    md = next(out.glob("*.md")).read_text(encoding="utf-8")
    assert "## intro-01" in md and f"## [Cover letter] {pid}" in md and "文档：" in md
    assert cli.main(["export", "--config", str(cfg.path), "--state-dir", str(state), "--paper", "2030-a",
                     "--round", "current", "--doc", "cover_letter", "--out", str(out / "l")]) == 0
    md = next((out / "l").glob("*.md")).read_text(encoding="utf-8")
    assert "intro-01" not in md and pid in md


def test_init_docs_cli(sandbox, capsys):
    repo, cfg, state = sandbox
    assert cli.main(["init-docs", "--config", str(cfg.path), "--paper", "2030-a"]) == 0
    assert 'id = "cover_letter"' in capsys.readouterr().out
    assert cli.main(["init-docs", "--config", str(cfg.path), "--paper", "2030-a", "--write"]) == 0
    assert (repo / "2030-a" / "paper-review.toml").is_file()
    assert cli.main(["init-docs", "--config", str(cfg.path), "--paper", "2030-a", "--write"]) == 2  # 不覆盖
    assert cfg.paper("2030-a").docs()[1]["declared"]


@pytest.mark.parametrize("preamble", [
    r"\documentclass[UTF8]{ctexart}",
    r"\usepackage{ctex}",
    r"\usepackage[AutoFakeBold]{xeCJK}",
    r"\RequirePackage{graphicx, fontspec}",
])
def test_init_docs_detects_outputs_and_engines(sandbox, capsys, preamble):
    repo, cfg, state = sandbox
    paper = cfg.paper("2030-a")
    ms = paper.manuscript
    write(ms / "zh/main.tex", preamble + "\n" + r"\begin{document}中文\end{document}")
    write(ms / "main.tex", "% \\usepackage{fontspec}\n" + r"\begin{document}ctex\end{document}")
    write(ms / "build/main.pdf", "")
    write(ms / "zh/build/main.pdf", "")
    write(paper.dir / "letters/cover_letter.pdf", "")
    write(paper.dir / "reply draft.tex", r"\documentclass{article}\begin{document}Reply.\end{document}")
    write(paper.dir / "build/reply draft.pdf", "")
    write(paper.dir / "reply draft.pdf", "")
    write(paper.dir / "reply draft.synctex.gz", "")
    client = TestClient(create_app(cfg, paper.id, state), base_url="http://127.0.0.1")
    preview = client.get(f"/api/papers/{paper.id}/docs/declaration").json()["toml"]
    assert "builds" in preview and "latexmk -xelatex" in preview
    assert not (paper.dir / "paper-review.toml").exists()
    assert cli.main(["init-docs", "--config", str(cfg.path), "--paper", paper.id, "--write"]) == 0
    assert "builds" in capsys.readouterr().err
    main = paper.doc()
    assert main.build_dir == "build" and main.pdf("zh").is_file() and main.pdf("en").is_file()
    assert main.build["zh"][:2] == ["latexmk", "-xelatex"]
    assert main.build["en"][:3] == ["latexmk", "-pdf", "-interaction=nonstopmode"]
    assert all("-outdir=build" in cmd for cmd in main.build.values())
    for did in ("cover_letter", "reply-draft"):
        doc = paper.doc(did)
        assert doc.build_dir == "." and doc.pdf("en").is_file()
        assert "-outdir=." in doc.build["en"] and doc.build["en"][-1] == Path(doc.files["en"]).name


def test_init_docs_respects_custom_command_and_directory(sandbox):
    _, cfg, _ = sandbox
    paper = cfg.paper("2030-a")
    write(paper.dir / "paper-review.toml", """
        [[docs]]
        id = "main"
        en = "manuscript-ieee/main.tex"
        build_dir = "out"
        build = ["latexmk", "-lualatex", "-outdir=out", "main.tex"]
    """)
    write(paper.manuscript / "main.pdf", "")
    before = paper.doc()
    write(paper.dir / "paper-review.toml", configmod.declaration_toml(paper))
    assert paper.doc() == before
