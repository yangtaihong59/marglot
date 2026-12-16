"""仅构建索引才提取文字层。浏览搜索结果不打开 PDF 阅读器或创建任务。"""

import json
import os

from test_pdf_annotations import builds  # noqa: F401
from test_pdf_evidence import client, pdf, HEADERS, literature  # noqa: F401


def test_sources(demo_cfg, tmp_path, builds, literature, monkeypatch):
    from marglot.ext.pages import text

    state = tmp_path / "state"
    builds.write_bytes(pdf([["first page"], ["manuscript unmarked phrase"]]))
    root = demo_cfg.paper("demo").dir
    folder = root / "materials" / "references"
    folder.mkdir(parents=True)
    raw = folder / "paper.pdf"
    raw.write_bytes(pdf([["first page"], ["second page"], ["untouched appendix"]]))
    (folder / "broken.pdf").write_bytes(b"not a document")
    (tmp_path / "outside.pdf").write_bytes(pdf([["forbidden"]]))
    (folder / "unsafe.pdf").symlink_to(tmp_path / "outside.pdf")
    entries = [
        dict(key="broken", local_file="broken.pdf"),
        dict(key="unsafe", local_file="unsafe.pdf"),
        dict(key="article", local_file=raw.name, alias=["second-name"]),
    ]
    (folder / "manifest.json").write_text(json.dumps(dict(entries=entries)))
    with client(demo_cfg, state, ()) as c:
        reg = c.app.state.registry
        rows = list(reg.plugins.search_sources["pdf"].scan(reg, "demo"))
        assert len(rows) == 10, [(r["title"], r["text"]) for r in rows]
        assert not any("forbidden" in row["text"] for row in rows)
        (one,) = [r for r in rows if "untouched" in r["text"]]
        assert (
            one["ref"]["anchor"] == {"page": "3"}
            and one["ref"]["identity"]["bib"] == "article"
        )
        (second,) = [r for r in rows if "unmarked" in r["text"]]
        assert second["ref"]["anchor"] == {"page": "2", "lang": "en"}
        assert {r["ref"]["identity"]["doc"] for r in rows} == {"main", "supp"}
        assert all(r["ref"]["version"]["policy"] == "pinned" for r in rows)

    def no_extract(*args):
        raise AssertionError("不可在查询时提取整篇")

    monkeypatch.setattr(text, "document", no_extract)
    with client(demo_cfg, state, ()) as c:

        def resolve(row):
            return c.post(
                "/api/objects/resolve", json=row["ref"], headers=HEADERS
            ).json()

        assert all(resolve(row)["ok"] for row in rows)
        stamp = raw.stat().st_mtime_ns
        raw.write_bytes(pdf([["changed"]]))
        os.utime(raw, ns=(stamp, stamp))
        assert resolve(one)["status"] == "stale"
        assert not c.get("/api/papers/demo/tasks").json()["tasks"]
        assert not state.exists()
    with client(demo_cfg, state, (), disable=("pdf-view",)) as c:
        assert "pdf" not in c.app.state.registry.plugins.search_sources
