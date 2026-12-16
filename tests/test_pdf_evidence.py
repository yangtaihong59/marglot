"""合成的多页 PDF + 临时论文。无模型、无真实稿件、无外部网络。"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from marglot import cli
from marglot.builtin import BUILTIN
from marglot.plugins import Plugin
from marglot.server import create_app
from test_evidence import claim

API = "/api/papers/demo/pdf/reference/evidence"
QUERY = {"bib": "sample", "doc": "main", "para": "intro-01", "claim": "c0001"}
HEADERS = {"X-Paper-Review": "1"}
QUOTE = "Our method compares multiple samples."


def pdf(lines):
    """使用内置 Helvetica 的纯文本小 PDF，逐页、逐行写入合成文字。"""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(lines)))
    objects = ["<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{kids}] /Count {len(lines)} >>",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, page in enumerate(lines):
        objects.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                       f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>")
        if isinstance(page, dict):
            stream = " ".join(f"BT /F1 11 Tf {x} {y} Td ({line}) Tj ET" for (x, y), line in page.items())
        else:
            stream = "BT /F1 12 Tf 60 730 Td 22 TL " + " ".join(f"({line}) Tj T*" for line in page) + " ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    result, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(result))
        result += f"{n} 0 obj\n{body}\nendobj\n".encode()
    xref = len(result)
    result += f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode()
    result += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    return result + f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


@pytest.fixture
def literature(demo_cfg):
    root = demo_cfg.paper("demo").dir
    folder = root / "paper-session/evidence/pdfs"
    folder.mkdir(parents=True)
    source = folder / "sample.pdf"
    source.write_bytes(pdf([["We study a simple problem.", QUOTE],
                            ["Our method compares", "multiple samples.", "Results show lower errors."],
                            ["One limitation is the sample size."]]))
    claims = root / "evidence/claims"
    claims.mkdir(parents=True)
    data = claim(id="c0001", doc="main", anchor={"para": "intro-01", "quote": {"zh": "主张"}, "cite": ["sample"]},
                 evidence=[{"kind": "excerpt", "source": {"bib": "sample", "page": 2},
                            "original": QUOTE, "translation": "我们比较多个样本。", "notes": "原注"},
                           {"kind": "excerpt", "source": {"bib": "other"}, "original": "Another source."}])
    (claims / "c0001.json").write_text(json.dumps(data))
    (root / "evidence/attestations.jsonl").write_text("")
    return source


def client(cfg, state, enabled=("evidence",), *extra, disable=()):
    app = create_app(cfg, "demo", state, plugins=(*BUILTIN, *extra),
                     plugin_table={"enable": list(enabled), "disable": list(disable)})
    return TestClient(app, base_url="http://127.0.0.1")


def test_first_open_and_versions(demo_cfg, tmp_path, literature):
    state = tmp_path / "state"
    base = demo_cfg.paper("demo").dir / "evidence"
    before = {p: p.read_bytes() for p in base.rglob("*") if p.is_file()}
    with client(demo_cfg, state) as http:
        assert http.get(API.removesuffix("/evidence"), params={"bib": "sample"}).status_code == 200
        assert http.get("/api/links/resolve", params={"url": "marglot:ref/demo/main/sample"}).json()["ok"]
        assert not (state / "demo/pdf-evidence").exists()
        data = http.get(API, params=QUERY).json()
        assert len(data["tasks"]) == 1 and data["summary"]["pending"]
        assert data["summary"]["kind"] == "extract" and data["summary"]["method"] == QUOTE
        assert data["summary"]["limitations"] == "One limitation is the sample size."
        assert data["summary"]["relation"] == ""
        assert len(data["items"]) == 1
        item, = data["items"]
        assert item["current"] and item["notes"] == "原注" and item["translation"]
        assert item["page"] == 2 and len(item["rects"]) == 2 and item["location"] == "matched"
        assert item["verdict"] == "pending" and item["overall"]["status_name"]
        assert http.get(API, params=QUERY).json() == data
        assert not http.get(API, params={**QUERY, "claim": "c0002"}).json()["items"][0]["current"]
        assert http.post(API, params=QUERY, json={}).status_code == 403
        old = dict(fingerprint=data["fingerprint"], id=item["id"], action="agree")
        assert http.post(API, params=QUERY, json=old, headers=HEADERS).status_code == 200
        literature.write_bytes(pdf([["Different version."]]))
        assert http.post(API, params=QUERY, json=old, headers=HEADERS).status_code == 409
        fresh = http.get(API, params=QUERY).json()
        assert fresh["fingerprint"] != data["fingerprint"]
        assert fresh["tasks"][0]["id"] != data["tasks"][0]["id"]
        assert not fresh["items"][0]["rects"] and not fresh["items"][0]["history"]
    assert before == {p: p.read_bytes() for p in base.rglob("*") if p.is_file()}


def test_providers(demo_cfg, tmp_path, literature):
    def plugin(name, rows):
        return Plugin(name, "1", "测试来源", lambda ctx: ctx.add_hook("doc.reference_excerpts", lambda p, bib: rows))

    state = tmp_path / "state"
    with client(demo_cfg, state, ()) as http:
        data = http.get(API, params=QUERY).json()
        assert data["items"] == [] and data["summary"]["method"]
    row = dict(id="stable", original=QUOTE, para="intro-01")
    with client(demo_cfg, state, (), plugin("first", [row]), plugin("second", [dict(row, prefix="problem.")])) as http:
        a, b = http.get(API, params={"bib": "sample", "para": "intro-01"}).json()["items"]
        assert a["id"] != b["id"] and a["current"] and b["current"]
        assert a["location"] == "ambiguous" and not a["rects"]
        assert b["page"] == 1 and b["location"] == "matched"
    def broken(paper, bib):
        raise ValueError("sensitive")

    failed = Plugin("failed", "1", "异常来源", lambda ctx: ctx.add_hook("doc.reference_excerpts", broken))
    with client(demo_cfg, state, (), plugin("conflict", [row, row]), failed, plugin("ok", [row])) as http:
        response = http.get(API, params=QUERY)
        assert len(response.json()["warnings"]) == 2 and "sensitive" not in response.text
        assert [item["provider"] for item in response.json()["items"]] == ["ok"]
    with client(demo_cfg, state, disable=("pdf-view",)) as http:
        assert http.get(API, params=QUERY).status_code == 404
        assert http.get("/api/papers/demo/evidence").status_code == 200


def test_agent_loop(demo_cfg, tmp_path, literature, capsys):
    state = tmp_path / "state"

    def command(action, *args, code=0):
        argv = ["pdf-evidence", action, "--config", str(demo_cfg.path), "--paper", "demo",
                "--state-dir", str(state), *args]
        result = cli.main(argv)
        logs = capsys.readouterr()
        assert result == code, logs.err
        return json.loads(logs.out) if code == 0 else logs.err

    assert command("tasks") == {"tasks": []}
    with client(demo_cfg, state) as http:
        data = http.get(API, params=QUERY).json()
        fp = data["fingerprint"]
        item = data["items"][0]["id"]
        request = {"action": "request", "id": item, "fingerprint": fp, "text": "判断支持程度", "kind": "judge"}
        assert http.post(API, params=QUERY, headers=HEADERS, json=request).status_code == 200
        invalid = {"action": "create", "fingerprint": fp, "original": QUOTE, "page": 1,
                   "rects": [{"x": 1, "y": 0, "w": .2, "h": .1}]}
        assert http.post(API, params=QUERY, headers=HEADERS, json=invalid).status_code == 400
    common = ("--bib", "sample")
    assert command("show", *common, "--page", "2")["page_text"].startswith(QUOTE)
    pending = command("tasks")["tasks"]
    assert {task["kind"] for task in pending} == {"summary", "judge"}
    write = (*common, "--fingerprint", fp, "--data")
    reply = dict(id=item, text="已核对", translation="本方法比较多个样本。", verdict="partial",
                 reason="原文只涉及部分样本", suggestion="补充适用条件")
    command("reply", *write, json.dumps(reply))
    summary = dict(question="研究问题", method="比较样本", conclusion="误差较低", limitations="样本数少",
                   relation="只支持部分结论", sources=[{"field": "method", "quote": QUOTE, "page": 2}])
    command("summary", *write, json.dumps(summary))
    assert command("tasks")["tasks"] == []
    command("annotate", *write, json.dumps({"original": QUOTE, "page": 1, "verdict": "direct", "reason": "原文有述"}))
    with client(demo_cfg, state) as http:
        fresh = http.get(API, params=QUERY).json()
        assert fresh["summary"]["kind"] == "agent" and fresh["summary"]["method"] == "比较样本"
        projected, added = fresh["items"]
        assert projected["verdict"] == "partial" and projected["history"][-1]["author"] == "agent"
        assert projected["overall"] == data["items"][0]["overall"] and projected["translation"] == reply["translation"]
        assert added["location"] == "matched" and added["page"] == 1
    literature.write_bytes(pdf([["Other version."]]))
    assert "版本" in command("reply", *write, json.dumps(reply), code=2)


def test_user_actions_and_discovery(demo_cfg, tmp_path, literature, capsys):
    state = tmp_path / "state"
    assert cli.main(["plugins", "--id", "pdf-view", "--config", str(demo_cfg.path)]) == 0
    assert "pdf-evidence tasks" in json.loads(capsys.readouterr().out)["summary"]
    with client(demo_cfg, state, ()) as http:
        result = http.get(API, params=QUERY).json()
        fp = result["fingerprint"]

        def post(action, **kw):
            response = http.post(API, params=QUERY, headers=HEADERS,
                                 json=dict(action=action, fingerprint=fp, **kw))
            assert response.status_code == 200, response.text
            return response.json()

        for kind in ("note", "evidence", "translate", "judge", "explain"):
            result = post("create", kind=kind, original=QUOTE, page=1, text="用户意见")
            item = result["items"][-1]
            assert item["pending"] == (kind != "note")
            assert item["kind"] == kind and item["location"] == "matched"
            assert item["history"][0]["text"] == "用户意见"
        uid = result["items"][0]["id"]
        post("agree", id=uid)
        post("question", id=uid, text="请核实")
        result = post("locate", id=uid, page=1, rects=[dict(x=.1, y=.2, w=.3, h=.1)])
        assert result["items"][0]["location"] == "manual"
        assert result["items"][0]["pending"]
        assert not (demo_cfg.paper("demo").dir / "paper-session/review").exists()


def test_auto_summary_layout(demo_cfg, tmp_path, literature):
    """临近页眉、同栏换行、双栏相同纵坐标、单独标题均使用真实 PDF 文本层。"""
    from marglot.ext.pages.text import document, locate
    from marglot.ext.pdf_view.abstract import extract
    from marglot.tools import run

    def inspect(*pages):
        layout = document(pdf(pages), lambda *args, **kw: run("pages", *args, **kw))
        summary = extract(layout)
        for source in summary["sources"]:
            assert locate(layout, source["quote"], source["page"])["location"] == "matched"
        return layout, summary

    motion = "As observations accumulate, the residual decreases and both curves approach a steady state."
    layout, summary = inspect(
        ["Abstract. We study the effect of missing sensor readings.",
         "As observations accumulate, the residual decreases and", "both curves approach a steady state."],
        ["Results. Fewer samples reduced communication costs."],
        {(40, 710): "A. Chen, R. Rivera and T. Ito", (227, 710): "|", (255, 710): "Example research group",
         (40, 683): "Conclusion. This method requires synchronized clocks."},
    )
    assert summary["method"] == ""
    assert summary["conclusion"] == "This method requires synchronized clocks."
    assert summary["question"] == "We study the effect of missing sensor readings."
    assert len(locate(layout, motion)["rects"]) == 2
    assert locate(layout, "Ito | Example research group Conclusion.")["location"] == "missing"

    left = ["A. Example and B. Sample", "We propose a calibration method.",
            "A small trial used seven sensors.", "The final error was measured"]
    right = ["Conclusion.", "Results indicate rapid estimates.",
             "A larger test may be required.", "Future work should include field trials."]
    columns = {(x, 680 - i * 17): line for x, lines in [(35, left), (315, right)] for i, line in enumerate(lines)}
    layout, summary = inspect(columns)
    assert (summary["method"], summary["conclusion"], summary["limitations"]) == (left[1], right[1], right[-1])
    assert locate(layout, "Sample Conclusion.")["location"] == "missing"
    assert locate(layout, left[-1] + " " + right[-1])["location"] == "missing"
    assert locate(layout, left[1])["rects"][0]["x"] < .5 < locate(layout, right[1])["rects"][0]["x"]

    _, summary = inspect(["Methods", "We propose a test of", "three candidate configurations.",
                          "Our results indicate increased stability."])
    assert summary["method"] == "We propose a test of three candidate configurations."
    assert summary["conclusion"] == "Our results indicate increased stability."


def test_only_refresh_outdated_auto_summary(demo_cfg, tmp_path, literature):
    from marglot.ext.pdf_view.reader import records

    state = tmp_path / "state"
    with client(demo_cfg, state) as http:
        first = http.get(API, params=QUERY).json()
        fp = first["fingerprint"]
        store = records(state / "demo")
        with store.edit("sample", fp) as record:
            record.pop("extract_version")
            record["summary"]["method"] = "Obsolete automatic summary."
        refreshed = http.get(API, params=QUERY).json()
        assert refreshed["summary"]["method"] == QUOTE and refreshed["tasks"] == first["tasks"]
        with store.edit("sample", fp) as record:
            record.pop("extract_version")
            record["summary"].update(kind="agent", method="人工核实过的方法", pending=False)
        after = http.get(API, params=QUERY).json()
        assert after["summary"]["method"] == "人工核实过的方法" and after["summary"]["kind"] == "agent"
