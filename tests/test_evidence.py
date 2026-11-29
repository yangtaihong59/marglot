"""证据与双重核实：哈希失效、状态推导、记录校验、引文定位、路径边界、接口与候选抽取。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from marglot.ext.evidence import evidence as ev
from marglot.ext.evidence.extract import (
    cite_claims,
    dedupe_against,
    extract,
    ledger_matches,
    parse_ledger,
)
from marglot.server import create_app

HEADERS = {"X-Paper-Review": "1"}


def claim(**over) -> dict:
    base = {
        "type": "literature",
        "anchor": {"para": "rel-02", "quote": {"zh": "DemoKF [23] 调节 增益权重"}, "cite": ["doe2020demo"]},
        "statement": "DemoKF 调节 增益权重",
        "evidence": [{"kind": "excerpt", "source": {"bib": "doe2020demo", "page": 1},
                      "original": "adapts the gain weights online", "translation": "在线调整增益权重"}],
    }
    base.update(over)
    return base


@pytest.fixture()
def store(tmp_path):
    (tmp_path / "materials").mkdir()
    return ev.EvidenceStore(tmp_path / "paper", pdf_base=tmp_path)


def test_hash_ignores_notes_and_para_but_not_evidence():
    a = claim()
    h = ev.content_hash(a)
    b = json.loads(json.dumps(a))
    b["evidence"][0]["notes"] = "备注"
    b["anchor"]["para"] = "rel-09"
    b["notes"] = "x"
    assert ev.content_hash(b) == h
    b["evidence"][0]["translation"] = "改了翻译"
    assert ev.content_hash(b) != h
    # hash_v=2：英文引文不进哈希；中文引文仍进。
    c = json.loads(json.dumps(a))
    c["anchor"]["quote"]["en"] = "DemoKF sets the gain weights"
    assert ev.content_hash(c) == h and ev.hash_payload(c)["hash_v"] == ev.HASH_VERSION == 2
    c["anchor"]["quote"]["zh"] = "DemoKF 调节权重"
    assert ev.content_hash(c) != h
    # 没有中文时才以英文为锚点。
    only_en = claim(anchor={"para": "p", "quote": {"en": "A"}, "cite": []})
    assert ev.content_hash(only_en) != ev.content_hash(claim(anchor={"para": "p", "quote": {"en": "B"}, "cite": []}))


def test_english_change_is_hint_not_invalidation(store):
    (cid,) = store.save_claims([claim(anchor={"para": "rel-02", "cite": ["doe2020demo"],
                                              "quote": {"zh": "DemoKF [23] 调节 增益权重",
                                                        "en": "DemoKF [23] tunes the weights"}})])
    h = ev.content_hash(store.claim(cid))
    (rec,) = store.append([{"claim": cid, "kind": "ai", "model": "m", "verdict": "support", "reason": "r", "hash": h}])
    assert rec["hash_v"] == 2 and rec["en_hash"] == ev.en_hash(store.claim(cid))
    texts = {"rel-02": {"zh": "据称 DemoKF [23] 调节 增益权重。", "en": "DemoKF [23] tunes the weights."}}
    s = ev.summarize(store.claim(cid), store.attestations(), texts)
    assert s["status"] == "awaiting-author" and s["en_hint"] == "" and not s["unanchored"]
    changed = store.claim(cid)
    changed["anchor"]["quote"]["en"] = "DemoKF [23] adapts the gain weights"
    store.save_claims([changed])
    s = ev.summarize(store.claim(cid), store.attestations(), texts)
    # 签名仍有效；英文已变只作提示；英文不在英文段中也不算失锚。
    assert ev.content_hash(store.claim(cid)) == h and s["status"] == "awaiting-author"
    assert s["en_changed"] and s["en_hint"] == "英文引文已变" and s["anchors"]["en"] is False and not s["unanchored"]
    ok, notes = ev.mechanical_checks(store, store.claim(cid), texts)
    assert ok and any("英文未同步" in n for n in notes)
    blind = ev.payload(store, None, blind=True)["claims"][0]["check"]
    assert blind["en_changed"] is False


def test_status_lifecycle_and_invalidation(store):
    (cid,) = store.save_claims([claim()], by="t")
    h = ev.content_hash(store.claim(cid))
    summary = lambda: ev.summarize(store.claim(cid), store.attestations())  # noqa: E731
    assert summary()["status"] == "unverified"
    store.append([{"claim": cid, "kind": "ai", "model": "m1", "verdict": "support", "reason": "r", "hash": h}])
    assert summary()["status"] == "awaiting-author"
    store.append([{"claim": cid, "kind": "ai", "model": "m2", "verdict": "partial", "reason": "r", "hash": h}])
    assert summary()["status"] == "disputed"
    # 同一模型重签以最新为准。
    store.append([{"claim": cid, "kind": "ai", "model": "m2", "verdict": "support", "reason": "r2", "hash": h}])
    assert summary()["status"] == "awaiting-author" and len(summary()["ai"]) == 3
    store.append([{"claim": cid, "kind": "author", "verdict": "confirm", "hash": h}])
    assert summary()["status"] == "verified"
    store.append([{"claim": cid, "kind": "author", "verdict": "revoke", "hash": h}])
    assert summary()["status"] == "awaiting-author"
    # 证据一变，全部签名与确认失效。
    changed = store.claim(cid)
    changed["evidence"][0]["original"] = "other text"
    store.save_claims([changed])
    s = summary()
    assert s["status"] == "stale" and s["ai"] == [] and len(s["stale"]) == 3 and s["hash"] != h


def test_append_rejects_stale_hash_and_bad_records(store):
    (cid,) = store.save_claims([claim()])
    h = ev.content_hash(store.claim(cid))
    with pytest.raises(ev.EvidenceError, match="哈希"):
        store.append([{"claim": cid, "kind": "ai", "model": "m", "verdict": "support", "reason": "r", "hash": "0" * 64}])
    with pytest.raises(ev.EvidenceError, match="结论"):
        store.append([{"claim": cid, "kind": "ai", "model": "m", "verdict": "yes", "reason": "r", "hash": h}])
    with pytest.raises(ev.EvidenceError, match="model"):
        store.append([{"claim": cid, "kind": "ai", "verdict": "support", "reason": "r", "hash": h}])
    # 整批校验：一条不合法则一条都不写。
    with pytest.raises(ev.EvidenceError):
        store.append([{"claim": cid, "kind": "ai", "model": "m", "verdict": "support", "reason": "r", "hash": h},
                      {"claim": cid, "kind": "ai", "model": "m", "verdict": "bad", "reason": "r", "hash": h}])
    assert store.attestations() == []


def test_claim_validation_and_path_bounds(store):
    with pytest.raises(ev.EvidenceError):
        store.save_claims([claim(type="opinion")])
    with pytest.raises(ev.EvidenceError):
        store.save_claims([claim(anchor={"para": "x", "quote": {}})])
    bad_img = claim(evidence=[{"kind": "image", "file": "../../etc/passwd", "sha256": "0"}])
    with pytest.raises(ev.EvidenceError, match="paper-session"):
        store.save_claims([bad_img])
    bad_pdf = claim(evidence=[{"kind": "excerpt", "source": {"pdf": "../../x.pdf"}, "original": "a"}])
    with pytest.raises(ev.EvidenceError, match="PDF"):
        store.save_claims([bad_pdf])
    ids = store.save_claims([claim(), claim()])
    assert ids == ["c0001", "c0002"]


def test_flatten_matches_frontend_text_and_cite_ranges():
    html = ('<p>Method-X <span class="citegroup">[<span class="cite" data-cite="a">22</span>]</span> 调节 '
            '<span class="math" data-tex="\\kappa">\\kappa</span>；对偶 <span class="citegroup">[<span class="cite" '
            'data-cite="t" data-cites="t,m,k">53</span>–<span class="cite" data-cite="k" data-cites="t,m,k">55</span>]</span>。</p>')
    text, cites = ev.flatten_html(html)
    assert text == "Method-X [22] 调节 $\\kappa$；对偶 [53–55]。"
    assert {k for _, _, k in cites} == {"a", "t", "m", "k"}
    assert ev.find_quote(text, "调节  $\\kappa$") and not ev.find_quote(text, "不存在")
    rows = [{"type": "block", "id": "p-1", "kind": "para", "zh": {"html": html, "file": "z.tex", "line": 1}}]
    items = extract(rows, "zh", None, None)
    assert [i["anchor"]["cite"] for i in items] == [["a"], ["t", "m", "k"]]


def test_cite_commands_one_claim_per_cite_and_dedupe():
    g = lambda keys, nums: ('<span class="citegroup">[' + ", ".join(  # noqa: E731
        f'<span class="cite" data-cite="{k}"' + (f' data-cites="{",".join(keys)}"' if len(keys) > 1 else "") + f">{n}</span>"
        for k, n in zip(keys, nums)) + "]</span>")
    # 同一句两个 \\cite、一个三键压缩组、两个相同的单键 \\cite、\\citet 多作者（无 citegroup）。
    zh = (f"<p>甲方法 {g(['a'], [1])} 与乙方法 {g(['b', 'c'], [2, 3])} 都这样做。"
          f"丙 {g(['a'], [1])}；丁 {g(['a'], [1])}，戊。"
          'Smith\u00a0[<span class="cite" data-cite="s" data-cites="s,t">7</span>], Tan\u00a0['
          '<span class="cite" data-cite="t" data-cites="s,t">8</span>] 提出。</p>')
    en = f"<p>Method A {g(['a'], [1])} and B {g(['b', 'c'], [2, 3])} do so.</p>"
    text, cmds, cells = ev.cite_commands(zh)
    assert [k for _, _, k in cmds] == [["a"], ["b", "c"], ["a"], ["a"], ["s", "t"]] and cells == []
    rows = [{"type": "block", "id": "p-1", "kind": "para", "zh": {"html": zh, "file": "z.tex", "line": 3},
             "en": {"html": en, "file": "e.tex", "line": 3}}]
    items = cite_claims(rows, "main")
    assert len(items) == 5
    assert items[0]["anchor"]["quote"]["zh"] == items[1]["anchor"]["quote"]["zh"] == "甲方法 [1] 与乙方法 [2, 3] 都这样做。"
    assert items[0]["anchor"]["quote"]["en"] == "Method A [1] and B [2, 3] do so."
    assert "en" not in items[2]["anchor"]["quote"] and "未同步" in items[2]["notes"]
    # 分号切出的短分句取整句；每条引文都在段中。
    assert items[3]["anchor"]["quote"]["zh"] == "丙 [1]；丁 [1]，戊。"
    assert all(ev.find_quote(text, i["anchor"]["quote"]["zh"]) for i in items)
    old = {"id": "c0009", "doc": "main", "anchor": {"para": "p-1", "quote": {"zh": "乙方法 [2, 3]"}, "cite": ["c", "b"]}}
    rest, matched = dedupe_against(items, [old])
    assert matched == [("c0009", 1)] and len(rest) == 4


def test_cite_claims_in_table_use_cell_or_row():
    html = ('<figure class="float table"><div class="caption">表 I 对照</div><table><tbody>'
            '<tr><td>F1</td><td>残差序列检验<span class="citegroup">[<span class="cite" data-cite="a">1</span>]</span>；'
            'XYZ 的预处理项<span class="citegroup">[<span class="cite" data-cite="b">2</span>]</span></td><td>4.5</td></tr>'
            '<tr><td>F2</td><td>同 F1</td><td><span class="citegroup">[<span class="cite" data-cite="c">3</span>]</span></td></tr>'
            '</tbody></table></figure>')
    rows = [{"type": "block", "id": "t-1", "kind": "table", "zh": {"html": html, "file": "z.tex", "line": 1}}]
    items = cite_claims(rows, "main")
    assert [i["anchor"]["quote"]["zh"] for i in items] == ["残差序列检验[1]；", "XYZ 的预处理项[2]", "F2同 F1[3]"]
    assert "所在行首格：F1" in items[0]["notes"] and "英文稿没有这一段" in items[0]["notes"]


def test_references_bib_manifest_and_search(tmp_path):
    from marglot.ext.evidence.extract import References
    from marglot.ext.latex.auxdata import parse_bib_entries

    paper = tmp_path / "paper"
    (paper / "materials" / "references" / "pdfs").mkdir(parents=True)
    (paper / "materials" / "references" / "pdfs" / "001_x.pdf").write_bytes(b"%PDF-1.4")
    (paper / "materials" / "references" / "manifest.json").write_text(json.dumps({"entries": [
        {"key": "old", "manuscript_key": "x2020", "local_file": "pdfs/001_x.pdf"}]}), encoding="utf-8")
    bib = tmp_path / "refs.bib"
    bib.write_text("""@article{x2020, title={The {X} Filter}, author={Doe, Jane and Roe, R.}, year={2020}, doi={10.1/x}}
@misc{y2021, title={A Robust Kalman Filter With Long Enough Title}, author={Lee, K.}, year=2021, note={arXiv:2101.00001}}
@book{z1999, title={Missing Book}, author={Zed, A.}, year={1999}}
""", encoding="utf-8")
    other = tmp_path / "lib"
    other.mkdir()
    (other / "A_Robust_Kalman_Filter_With_Long_Enough_Title.pdf").write_bytes(b"%PDF-1.4")
    refs = References(paper, parse_bib_entries([bib]), paper / "materials/references/manifest.json", [other],
                      paper / "paper-session" / "evidence" / "pdfs")
    x, y, z = refs.sources(["x2020", "y2021", "z1999"])
    assert x["authors"] == ["Jane Doe", "R. Roe"] and x["doi"] == "10.1/x" and x["pdf"] == "materials/references/pdfs/001_x.pdf"
    assert y["arxiv"] == "2101.00001" and y["pdf"] == "paper-session/evidence/pdfs/y2021.pdf" and y["pdf_via"] == "filename"
    assert z["pdf_status"] == "source_unavailable" and "pdf" not in z
    # 约定位置 paper-session/evidence/pdfs/<键>.pdf 直接命中（下载的公开全文、用户补的 PDF）。
    (paper / "paper-session" / "evidence" / "pdfs" / "z1999.pdf").write_bytes(b"%PDF-1.4")
    z2 = References(paper, parse_bib_entries([bib]), None, [], paper / "paper-session" / "evidence" / "pdfs").source("z1999")
    assert z2["pdf"] == "paper-session/evidence/pdfs/z1999.pdf" and z2["pdf_via"] == "session-pdfs"


def test_ledger_parsing_and_matching(tmp_path):
    ledger = tmp_path / "numbers_ledger.md"
    ledger.write_text("""# L

| Key | Path |
|---|---|
| E11 | `/data/e11/REPORT.md` |

## Section 3 (method)

| Value | Meaning | Source |
|---|---|---|
| 100 m | divergence threshold | E11 l.48 |
| 0.0041 | demo gate | X2 |
""", encoding="utf-8")
    rows, keys = parse_ledger(ledger)
    assert keys == {"E11": "`/data/e11/REPORT.md`"} and len(rows) == 2
    hit = ledger_matches("100", rows)
    assert hit[0]["value"] == "100 m" and hit[0]["paths"] == [{"key": "E11", "path": "/data/e11/REPORT.md"}]
    assert ledger_matches("10", rows) == [] and ledger_matches("0.0041", rows)[0]["meaning"] == "demo gate"


def test_api_list_confirm_and_media(cfg, tmp_path):
    paper = cfg.paper("example")
    store = ev.EvidenceStore(tmp_path / "ev" / paper.name, pdf_base=paper.dir)
    (cid,) = store.save_claims([claim()])
    img = store.media_path("img/x.png")
    img.parent.mkdir(parents=True)
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    (cid2,) = store.save_claims([claim(evidence=[{"kind": "image", "file": "img/x.png", "sha256": ev.file_sha256(img)}])])
    # sources 不进哈希；越界路径在接口处拒绝（存储不校验 sources，只在读 PDF 时限定论文目录）。
    (cid3,) = store.save_claims([claim(sources=[{"bib": "a", "pdf": "../../etc/x.pdf", "pdf_status": "local"},
                                                {"bib": "b", "pdf_status": "source_unavailable"}])])
    assert ev.content_hash(store.claim(cid3)) == ev.content_hash(claim())
    app = create_app(cfg, "example", tmp_path / "state", evidence_repo=tmp_path / "ev")
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        data = c.get("/api/papers/example/evidence").json()
        item = next(x for x in data["claims"] if x["id"] == cid)
        assert item["check"]["status"] == "unverified" and "zh" in item["check"]["anchors"]
        h = item["check"]["hash"]
        url = f"/api/papers/example/evidence/{cid}/author"
        assert c.post(url, json={"verdict": "confirm", "hash": h}).status_code == 403  # 缺请求头
        assert c.post(url, json={"verdict": "confirm", "hash": "0" * 64}, headers=HEADERS).status_code == 409
        assert c.post(url, json={"verdict": "confirm", "hash": h}, headers=HEADERS).status_code == 200
        rec = store.attestations()[-1]
        assert rec["kind"] == "author" and rec["verdict"] == "confirm" and rec["hash"] == h
        assert c.get(f"/api/papers/example/evidence/{cid2}/media/1").status_code == 200
        assert c.get(f"/api/papers/example/evidence/{cid}/media/1").status_code == 404
        assert c.get("/api/papers/example/evidence/c../media/1").status_code in (400, 404)
        assert c.get(f"/api/papers/example/evidence/{cid}/pdf/1").status_code == 404  # 没有登记 PDF
        assert c.get(f"/api/papers/example/evidence/{cid3}/source-pdf/1").status_code == 403
        assert c.get(f"/api/papers/example/evidence/{cid3}/source-pdf/2").status_code == 404
        assert c.get(f"/api/papers/example/evidence/{cid3}/source-pdf/3").status_code == 404


def test_refnotes_template_lock_and_append(tmp_path):
    from marglot.ext.evidence.refnotes import RefNotes

    notes = RefNotes(tmp_path)
    src = {"bib": "x2020", "title": "The X Filter", "authors": ["Jane Doe"], "year": "2020", "doi": "10.1/x",
           "pdf": "paper-session/evidence/pdfs/x2020.pdf"}
    assert notes.init("x2020", src, ["c0001", "c0009"]) and not notes.init("x2020", src, [])
    head, body = notes.read("x2020")
    assert head["status"] == "empty" and "The X Filter" in body and "c0001, c0009" in body
    notes.set_state("x2020", "reading", "a")
    with pytest.raises(ev.EvidenceError, match="正由 a 在读"):
        notes.set_state("x2020", "reading", "b")
    notes.append("x2020", "### p.2 §II 式 (3)\n> exact words\n\n译文：原话。", "a")
    notes.set_state("x2020", "done", "a")
    head, body = notes.read("x2020")
    assert head["status"] == "done" and body.index("### p.2") < body.index("## 读者记录")
    assert notes.listing()[0]["excerpts"] == "1"
    with pytest.raises(ev.EvidenceError):
        notes.path("../x")
