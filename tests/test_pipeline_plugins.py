"""文档流水线（P3）：源 → 渲染 → 同步 → 基准 → 组装/行变换 → 收尾，各步由内置插件提供；逐个关闭时对应功能整体消失。"""

from __future__ import annotations

import pytest
from conftest import tbl
from fastapi.testclient import TestClient
from test_plugins_each import closure

from marglot import config as configmod
from marglot import tools
from marglot.server import create_app

H = {"X-Paper-Review": "1"}


def doc_json(cfg, tmp_path, *off, **kw):
    disabled = sorted({n for name in off for n in closure(name)})
    table = tbl(disabled, **kw.pop("table", {}))
    client = TestClient(create_app(cfg, "example", tmp_path, plugin_table=table), base_url="http://127.0.0.1")
    return client, client.get("/api/papers/example/document")


def test_default_pipeline_fields(cfg, tmp_path):
    _, res = doc_json(cfg, tmp_path)
    doc = res.json()
    assert list(doc)[:11] == ["paper", "document", "header", "rows", "toc", "toc_langs", "bib", "katex_macros",
                              "sync_global", "stats", "options"]
    _, res = doc_json(cfg, tmp_path / "nokatex", "katex")  # 插件补的字段按插件顺序放在 bib 之后，核心字段顺序不变
    assert list(res.json())[:10] == ["paper", "document", "header", "rows", "toc", "toc_langs", "bib", "sync_global",
                                     "stats", "options"]
    assert "sync" in doc["header"] and not doc["header"]["base"].get("disabled")
    assert all("sync" in r for r in doc["rows"] if r["type"] == "block")


def test_source_off_reports_missing_pipeline(cfg, tmp_path):
    for name in ("source-latex", "render-latex"):
        client, res = doc_json(cfg, tmp_path / name, name)
        assert res.status_code == 422 and "文档源与渲染插件" in res.json()["detail"]
        assert client.get("/").status_code == 200 and client.get("/api/papers/example/docs").status_code == 200


def test_katex_off(cfg, tmp_path):
    client, res = doc_json(cfg, tmp_path, "katex")
    assert "katex_macros" not in res.json()
    assert "katex.min.js" not in client.get("/").text and "static/katex.js" not in client.get("/").text


@pytest.fixture
def float_cfg(tmp_path):
    """图先于首次引用出现的小型虚构稿件（演示稿件里的图没有被引用，不会被移动）。"""
    import subprocess

    repo = tmp_path / "float-repo"
    ms = repo / "float-paper" / "manuscript"
    (ms / "zh").mkdir(parents=True)
    fig = r"\begin{figure}[t]\centering\caption{%s}\label{fig:x}\end{figure}"
    for root, lang in ((ms / "zh", "zh"), (ms, "en")):
        first, ref = ("第一段。", "见图~\\ref{fig:x}。") if lang == "zh" else ("First.", "See Fig.~\\ref{fig:x}.")
        body = (f"\\documentclass{{article}}\n\\begin{{document}}\n\\section{{S}}\n%%¶ intro-01\n{first}\n\n"
                f"%%¶ fig-01\n{fig % 'X'}\n\n%%¶ intro-02\n{ref}\n\n\\end{{document}}\n")
        (root / "main.tex").write_text(body, encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false",
                  "commit", "-qm", "demo"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    config = tmp_path / "config.toml"
    config.write_text(f'repo = "{repo}"\n[[papers]]\nid = "example"\ndir = "float-paper"\nmanuscript = "manuscript"\n',
                      encoding="utf-8")
    return configmod.load(config)


def test_floats_off_keeps_source_order(float_cfg, tmp_path):
    cfg = float_cfg
    _, on = doc_json(cfg, tmp_path / "on")
    _, off = doc_json(cfg, tmp_path / "off", "floats")
    rows_on, rows_off = on.json()["rows"], off.json()["rows"]
    assert any(r.get("relocated") for r in rows_on)
    assert not any(r.get("relocated") for r in rows_off)
    assert [r["source_order"] for r in rows_off] == list(range(len(rows_off)))
    assert off.json()["stats"]["float_warnings"] == []


def test_floats_source_config_still_effective(cfg, tmp_path):
    paper = cfg.paper("example")
    old = dict(paper.settings)
    paper.settings["floats"] = "source"
    try:
        _, res = doc_json(cfg, tmp_path)
    finally:
        paper.settings = old
    rows = res.json()["rows"]
    assert not any(r.get("relocated") for r in rows) and [r["source_order"] for r in rows] == list(range(len(rows)))


def test_sync_off(cfg, tmp_path, monkeypatch):
    from marglot.ext.zh_en_sync import check as syncstate

    calls = []
    monkeypatch.setattr(syncstate, "run_check", lambda *a, **k: calls.append(a) or {"ok": False})
    client, res = doc_json(cfg, tmp_path, "zh-en-sync")
    doc = res.json()
    assert "sync" not in doc["header"] and all("sync" not in r for r in doc["rows"])
    assert doc["sync_global"] == [] and doc["stats"]["sync_check"]["error"] == "本文档未参与同步检查"
    assert calls == []  # 没有运行同步脚本
    client.post("/api/papers/example/annotations", json={"para_id": "p1", "text": "x"}, headers=H)
    submitted = client.post("/api/papers/example/rounds/submit", json={}, headers=H).json()["submitted"]
    assert submitted["sync_tag"] is None


def test_sync_tool_bundled_default_and_override(cfg, tmp_path):
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(f'repo = "{cfg.repo}"\n[[papers]]\nid = "example"\ndir = "demo-paper"\nmanuscript = "manuscript"\n',
                        encoding="utf-8")
    loaded = configmod.load(cfg_path)
    from marglot.ext.zh_en_sync import BUNDLED_TOOL, tool_path

    paper = loaded.paper("example")
    assert tool_path(paper, loaded.repo) == BUNDLED_TOOL and BUNDLED_TOOL.is_file()
    paper.settings["sync_tool"] = "custom.py"
    assert tool_path(paper, loaded.repo) == loaded.repo / "custom.py"
    assert tool_path(paper, loaded.repo, "plugin.py") == loaded.repo / "plugin.py"
    calls = []
    real = tools.run

    def spy(owner, argv, **kw):
        calls.append((owner, argv))
        return real(owner, argv, **kw)

    pytest.MonkeyPatch().setattr(tools, "run", spy)
    try:
        client = TestClient(create_app(loaded, "example", tmp_path / "s",
                                       plugin_table=tbl(**{"zh-en-sync": {"tool": "missing/zh_en_sync.py"}})),
                            base_url="http://127.0.0.1")
        doc = client.get("/api/papers/example/document").json()
    finally:
        tools.run = real
    assert doc["header"]["sync"]["check_ok"] is False and "missing/zh_en_sync.py" in doc["header"]["sync"]["check_error"]
    assert not [c for c in calls if c[0] == "zh-en-sync"]  # 脚本不存在：不执行


def test_diff_rounds_off(cfg, tmp_path):
    client, res = doc_json(cfg, tmp_path, "diff-rounds")
    doc = res.json()
    assert doc["header"]["base"]["disabled"] and doc["header"]["base"]["ref"] == ""
    assert not any(any((r.get("changed") or {}).values()) for r in doc["rows"])
    assert not any(r.get("deleted") for r in doc["rows"])
    assert client.get("/api/papers/example/refs").status_code == 404
    assert client.get("/api/papers/example/para-diff", params={"para": "x", "base": "HEAD"}).status_code == 404
    # 轮次快照仍由核心写
    client.post("/api/papers/example/annotations", json={"para_id": "p1", "text": "x"}, headers=H)
    assert client.post("/api/papers/example/rounds/submit", json={}, headers=H).status_code == 200


def test_figures_off(cfg, tmp_path):
    client, res = doc_json(cfg, tmp_path, "figures")
    doc = res.json()
    assert not any(r.get("media") for r in doc["rows"])
    html = "".join((r.get("zh") or {}).get("html", "") + (r.get("en") or {}).get("html", "") for r in doc["rows"]
                   if r["type"] == "block")
    assert "fig-img" not in html and "missing-fig" in html
    assert "图片插件未启用" in html and "图片未找到" not in html  # 占位说明的是插件未启用，不是文件缺失
    assert client.get("/api/papers/example/figures/0123456789abcdef.png").status_code == 404
