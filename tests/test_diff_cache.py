"""用独立 demo 仓库核对整页、单段、读时指纹和磁盘缓存。"""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

from fastapi.testclient import TestClient

from marglot import document, gitinfo, render_cache, tools
from marglot.builtin import BUILTIN
from marglot.ext import diff_rounds
from marglot.ext.latex import diff
from marglot.providers import GitProvider
from marglot.server import create_app

API = "/api/papers/demo/"
READ = API + "read-base?para=intro-01"
PARA = API + "para-diff?para=intro-01&base=HEAD"


def client_for(cfg, root, **kw):
    return TestClient(create_app(cfg, "demo", root, **kw), base_url="http://127.0.0.1")


def spy_renders(monkeypatch):
    calls = []
    original = document.Pipeline.render_at

    def spy(pipe, provider):
        calls.append(provider.commit)
        return original(pipe, provider)

    monkeypatch.setattr(document.Pipeline, "render_at", spy)
    return calls


def test_paragraph_matches_page_and_restart(demo_cfg, tmp_path, monkeypatch):
    path = demo_cfg.papers[0].manuscript / "zh/sections/intro.tex"
    path.write_text(path.read_text().replace("1 & 2", "1 & 3").replace("引言", "前言").replace("审阅者", "读者"))
    page = client_for(demo_cfg, tmp_path / "oracle").get(API + "document?base=HEAD").json()
    expected = {}
    for row in page["rows"]:
        pid = row.get("id") or row["key"]
        expected[pid] = {"para": pid, "base": "HEAD", "diff": row.get("diff"),
                         "changed": row["changed"], "base_note": page["header"]["base"]["note"]}
    assert '<ins class="d">3</ins>' in expected["intro-03"]["diff"]["zh"]
    calls = spy_renders(monkeypatch)
    root = tmp_path / "state"

    def unexpected(*args, **kwargs):
        raise AssertionError("单段请求不能生成整页")

    monkeypatch.setattr(document, "assemble", unexpected)
    for _ in range(2):
        client = client_for(demo_cfg, root)
        for pid, want in expected.items():
            for _ in range(2):
                res = client.get(API + "para-diff", params={"para": pid, "base": "HEAD"})
                assert res.json() == want
        assert client.get(API + "para-diff?para=none&base=HEAD").status_code == 404
        assert len(calls) == 1
    cache, = (root / "demo/diff-bases/main").glob("*.zlib")
    cache.write_bytes(b"corrupted")
    assert client_for(demo_cfg, root).get(PARA).json() == expected["intro-01"]
    assert len(calls) == 2
    assert client_for(demo_cfg, root).get(PARA).json() == expected["intro-01"]
    assert len(calls) == 2


def test_note_diff_shows_deleted_heading_and_block(demo_cfg, tmp_path):
    manuscript = demo_cfg.paper("demo").manuscript
    for base in (manuscript, manuscript / "zh"):
        path = base / "sections/intro.tex"
        source = path.read_text()
        path.write_text(source[source.index("%%¶ intro-02"):])
    client = client_for(demo_cfg, tmp_path)
    for pid, original in (("intro-00", "引言"), ("intro-01", "审阅者")):
        result = client.get(API + "para-diff", params={"para": pid, "base": "HEAD"}).json()
        assert result["changed"] == {"zh": "deleted", "en": "deleted"}
        assert original in result["diff"]["zh"] and "<del" in result["diff"]["zh"]


def test_signature_changes_and_eviction(demo_cfg, tmp_path, monkeypatch):
    calls = spy_renders(monkeypatch)
    monkeypatch.setattr(render_cache, "DISK_LIMIT", 2)
    client = client_for(demo_cfg, tmp_path)
    assert client.get(PARA).json()["diff"] == {}
    path = demo_cfg.papers[0].manuscript / "zh/sections/intro.tex"
    path.write_text(path.read_text().replace("审阅者", "读者"))
    edited = client.get(PARA).json()
    assert edited["changed"]["zh"] == "modified"
    assert len(calls) == 2
    plugins = [replace(p, version="changed") if p.name == "render-latex" else p for p in BUILTIN]
    assert client_for(demo_cfg, tmp_path, plugins=plugins).get(PARA).json() == edited
    assert len(calls) == 3
    assert client_for(demo_cfg, tmp_path, plugins=plugins).get(PARA).json() == edited
    assert len(calls) == 3
    assert len(list((tmp_path / "demo/diff-bases/main").glob("*.zlib"))) == 2
    (demo_cfg.papers[0].dir / "paper-review.toml").write_text("[render]\n")
    assert client.get(PARA).json() == edited
    assert len(calls) == 4


def test_read_cache_and_batch(demo_cfg, tmp_path, monkeypatch):
    client = client_for(demo_cfg, tmp_path)
    store = client.app.state.registry.store("demo")
    rows = client.get(API + "document").json()["rows"]
    sha = next(r["cells"]["zh"]["sha"] for r in rows if r.get("id") == "intro-01")
    head = gitinfo.resolve(demo_cfg.repo, "HEAD")
    calls = []
    run = tools.run

    def spy(owner, argv, **kw):
        calls.append(argv[3])
        return run(owner, argv, **kw)

    monkeypatch.setattr(tools, "run", spy)
    rounds = [{"snapshot_sha": "missing", "commit_sha": head[:10]}, {"snapshot_sha": "-bad", "commit_sha": "HEAD"}]
    assert diff_rounds.read_candidates(demo_cfg.repo, ".", {"commit_sha": head}, rounds) == [(head, None)]
    assert calls == ["cat-file", "log"]
    calls.clear()
    store.set_read("intro-01", True, shas={"zh": sha}, commit_sha=head)
    exact = client.get(READ).json()
    assert exact["base"] == head and exact["exact"]
    assert client.get(READ).json() == exact
    assert "log" not in calls
    store.set_read("intro-01", True, shas={"zh": "bad"}, commit_sha=head)
    fallback = client.get(READ).json()
    assert not fallback["exact"] and fallback["base"] == head
    assert client.get(READ).json() == fallback
    assert calls.count("log") == 1
    resolve = gitinfo.resolve
    monkeypatch.setattr(gitinfo, "resolve", lambda repo, ref: "new" if ref == "HEAD" else resolve(repo, ref))
    assert client.get(READ).json() == fallback
    assert calls.count("log") == 2
    store.set_read("intro-01", False)
    assert client.get(READ).status_code == 404


def test_concurrent_warm_and_click_share_render(demo_cfg, tmp_path, monkeypatch):
    client = client_for(demo_cfg, tmp_path)
    original = document.Pipeline.render_at
    started, release, joined = Event(), Event(), Event()
    calls = []

    def slow(pipe, provider):
        calls.append(provider.commit)
        started.set()
        assert release.wait(10)
        return original(pipe, provider)

    class ObservedFuture(render_cache.Future):
        def result(self, *a, **kw):
            joined.set()
            return super().result(*a, **kw)

    monkeypatch.setattr(document.Pipeline, "render_at", slow)
    monkeypatch.setattr(render_cache, "Future", ObservedFuture)
    with ThreadPoolExecutor(2) as pool:
        warm = pool.submit(client.get, API + "diff-warm")
        try:
            assert started.wait(5)
            click = pool.submit(client.get, PARA)
            assert joined.wait(5)
            assert client.get(API + "version").status_code == 200
        finally:
            release.set()
        assert warm.result().status_code == 200
        assert click.result().json()["base_note"] == ""
    assert len(calls) == 1


def test_image_tokens_keep_figure():
    image = diff.ImgToken("IMG:x", "placeholder", "<img>")
    restored, = diff.unpack_tokens(json.loads(json.dumps(diff.pack_tokens([image]))))
    assert restored == image and restored.figure == image.figure


def test_batch_files_match_git_show(demo_cfg):
    prefix = demo_cfg.papers[0].manuscript.relative_to(demo_cfg.repo).as_posix()
    single = GitProvider(demo_cfg.repo, "HEAD", prefix)
    batch = GitProvider(demo_cfg.repo, "HEAD", prefix, prefetch=(".tex",))
    assert single.files == batch.files
    assert set(batch.cache) == {f for f in batch.files if f.endswith(".tex")}
    assert "zh/main.tex" in batch.cache and "glossary.tsv" not in batch.cache
    for rel in sorted(batch.files):
        assert batch.read(rel) == single.read(rel)
