"""用独立三语稿件验证交叉引用、全局搜索、MCP 和阅读窗口。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from conftest import serve, single_doc_layout, tbl
from test_lang_sync_plugin import make_tri
from marglot import cli, mcp
from marglot.server import create_app

API = "/api/papers/tri/crossrefs"
SOURCE = r"""%%¶ intro-00
\section{Overview}\label{sec:intro}
%%¶ intro-01
See \ref{fig:arch}, again \autoref{fig:arch}, and \cref{tab:data, eq:cost}.
Plain Figure 3. % \ref{fig:arch}
\verb|\ref{fig:arch}|
\begin{verbatim}
\ref{fig:arch}
\end{verbatim}
%%¶ fig-01
\begin{figure}
\caption{System architecture}\label{fig:arch}
\end{figure}
%%¶ tab-01
\begin{table}\caption{Data}\label{tab:data}\end{table}
%%¶ eq-01
\begin{equation} a=b \label{eq:cost}\end{equation}
%%¶ intro-02
See \eqref{eq:cost} and \ref{sec:intro}. Missing \ref{fig:absent}.
"""


@pytest.fixture
def project(tmp_path):
    cfg, root, config = make_tri(tmp_path)
    manifest = root.parent / "paper-review.toml"
    manifest.write_text(
        manifest.read_text()
        + """
[[docs]]
id = "supp"
kind = "supplement"
root = "manuscript"
files = {en = "supplementary.tex"}
"""
    )
    en = root / "langs/en"
    src = en / "sections/intro.tex"
    src.write_text(SOURCE)
    (root / "langs/es/sections/intro.tex").write_text(
        "%%¶ intro-01\n"
        + r"\begin{figure}\caption{Arquitectura}\label{fig:arch}\end{figure}"
    )
    (root / "supplementary.tex").write_text(r"""\documentclass{article}
\externaldocument[M-][nocite]{langs/en/build/main}
\begin{document}
%%¶ supp-01
See \ref{M-fig:arch}. \label{fig:arch}
\end{document}
""")
    (en / "build").mkdir(exist_ok=True)
    (en / "build/main.aux").write_text(
        r"\newlabel{fig:arch}{{3}{2}{Architecture}{figure.3}{}}"
    )
    return cfg, config, src


@pytest.fixture
def client(project, tmp_path):
    with TestClient(
        create_app(project[0], "tri", tmp_path / "state", plugin_table=tbl()),
        base_url="http://127.0.0.1",
    ) as c:
        yield c


def test_backlinks_and_locations(client, project):
    items = client.get(API, params={"key": "图 3"}).json()["items"]
    assert len(items) == 1 and items[0]["title"] == "System architecture"
    assert items[0]["number_status"] == "compiled"
    assert client.get(API, params={"key": "architecture"}).json()["items"] == items
    params = {"key": "fig:arch", "lang": "en", "doc": "main"}
    result = client.get(API, params=params).json()
    assert result["mode"] == "incoming" and result["total"] == 4
    obj, first, second, other = result["items"]
    assert (obj["count"], obj["paragraphs"]) == (3, 2)
    assert obj["ref"]["kind"] == "label" and obj["section"] == "Overview"
    assert (
        first["line"] == second["line"] == 4 and first["column"] == 5 < second["column"]
    )
    assert (
        first["para"] == "intro-01" and first["file"] == "langs/en/sections/intro.tex"
    )
    assert (
        other["doc"] == "supp"
        and other["para"] == "supp-01"
        and other["label"] == "M-fig:arch"
    )
    assert other["destination"] == {"doc": "main", "lang": "en", "label": "fig:arch"}
    assert other["link"] == "marglot:paper/tri/supp#supp-01"
    for row in result["items"]:
        res = client.get("/api/objects/resolve", params={"url": row["link"]}).json()
        assert res["ok"], res
    page = client.get(API, params=dict(params, limit=2)).json()
    assert page["next_offset"] == 2 and page["total"] == 4
    assert client.get(API, params=dict(params, offset=2)).json()["items"] == [
        second,
        other,
    ]
    project[2].write_text(SOURCE.replace(r"\autoref{fig:arch}", "it"))
    changed = client.get(API, params=params).json()["items"][0]
    assert changed["number_status"] == "stale" and changed["count"] == 2


def test_forward_and_diagnostics(client, project):
    result = client.get(API, params={"para": "intro-01", "lang": "en"}).json()
    assert [r["target"]["kind"] for r in result["items"]] == [
        "figure",
        "figure",
        "table",
        "equation",
    ]
    unused = client.get(API, params={"status": "unused"}).json()["items"]
    assert {(r["doc"], r["lang"]) for r in unused if r["label"] == "fig:arch"} == {
        ("supp", "en"),
        ("main", "es"),
    }
    broken = client.get(API, params={"status": "unresolved"}).json()["items"]
    assert client.get(API, params={"key": "fig:absent"}).json()["items"] == broken
    assert [r["label"] for r in broken] == ["fig:absent"]
    project[2].write_text(SOURCE + "\n%%¶ dup\n" + r"\label{eq:cost}")
    dup = client.get(API, params={"status": "ambiguous"}).json()["items"]
    assert len(dup) == 4 and all(
        d["label"] == "eq:cost" and "target" not in d for d in dup
    )
    assert client.get(API, params={"limit": 1000}).status_code == 422
    assert client.get("/api/papers/invalid/crossrefs").status_code == 404


def test_cli_mcp_and_disabled(project, capsys, tmp_path):
    cfg, config, _ = project
    assert (
        cli.main(
            ["xref", "--config", str(config), "--paper", "tri", "--para", "intro-02"]
        )
        == 0
    )
    expected = json.loads(capsys.readouterr().out)
    box = mcp.Toolbox(config)
    res = box.call("evidence", {"action": "xref", "paper": "tri", "para": "intro-02"})
    assert json.loads(res["content"][0]["text"]) == expected
    assert [r["status"] for r in expected["items"]] == [
        "resolved",
        "resolved",
        "unresolved",
    ]
    config.write_text(config.read_text() + '\n[plugins]\ndisable=["crossrefs"]\n')
    assert "xref" not in mcp.Toolbox(config).groups["evidence"]
    with TestClient(
        create_app(cfg, "tri", tmp_path / "off", plugin_table=tbl(["crossrefs"])),
        base_url="http://127.0.0.1",
    ) as c:
        assert c.get(API).status_code == 404
        assert "ext/crossrefs.js" not in c.get("/").text


def test_search_source(client):
    search = "/api/papers/tri/search"
    built = client.post(search + "/rebuild", headers={"X-Paper-Review": "1"}).json()
    assert "crossrefs" not in built["unavailable"]
    result = client.get(
        search, params={"source": "crossrefs", "q": "architecture"}
    ).json()
    assert result["items"][0]["ref"]["identity"]["label"] == "fig:arch"

    hidden = client.get(
        search, params={"exclude_source": "crossrefs", "q": "architecture"}
    ).json()
    assert "crossrefs" not in hidden["filters"]["source"]
    assert not any(item["source"] == "crossrefs" for item in hidden["items"])


def test_reader(project, tmp_path, browser):
    server, thread, url = serve(
        create_app(project[0], "tri", tmp_path / "state", plugin_table=tbl())
    )
    context = browser.new_context(viewport={"width": 1500, "height": 950})
    try:
        single_doc_layout(context, "tri")
        page = context.new_page()
        page.set_default_timeout(5000)
        page.goto(url + "?paper=tri", wait_until="networkidle")
        row = page.locator('.doc-root .row[data-pid="intro-01"]').first
        row.hover()
        assert row.locator(".act-crossrefs").is_hidden()
        page.keyboard.press("Alt+Enter")
        page.click('#launcher-list li:has(.li-label:text-is("设置"))')
        toggle = page.locator(".settings-pane [data-pref=showCrossrefs]")
        assert not toggle.is_checked()
        toggle.check()
        row.hover()
        row.locator(".act-crossrefs").click()
        modal = page.locator("dialog.cr-dialog")
        modal.get_by_text("被引 3 次 · 2 段").first.click()
        modal.get_by_text("打开引用段").nth(2).wait_for()
        modal.get_by_text("打开引用段").first.click()
        page.wait_for_selector('.row[data-pid="intro-01"].flash')
        row.hover()
        row.locator(".act-crossrefs").click()
        modal.get_by_text("未解析", exact=True).click()
        modal.get_by_text("找不到定义", exact=False).wait_for()
        modal.locator("input").fill("图 3")
        modal.locator("input").press("Enter")
        modal.get_by_text("System architecture", exact=True).wait_for()
        modal.get_by_text("打开定义").click()
        page.wait_for_selector('.row[data-pid="fig-01"].flash')
        toggle.uncheck()
        row.hover()
        assert row.locator(".act-crossrefs").is_hidden()
    finally:
        context.close()
        server.should_exit = True
        thread.join(timeout=10)


def test_section_in_marked_paragraph_without_aux(client, project):
    src = project[2]
    (src.parents[1] / "build/main.aux").unlink()
    src.write_text(SOURCE.replace("%%¶ intro-01", ""))
    result = client.get(API, params={"para": "intro-00", "lang": "en"}).json()
    assert [row["command"] for row in result["items"]] == [
        "label",
        "ref",
        "autoref",
        "cref",
        "cref",
    ]
    assert result["items"][1]["target"]["number"] == ""
    assert client.get(API, params={"status": "typo"}).status_code == 422
