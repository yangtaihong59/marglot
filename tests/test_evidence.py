"""证据与双重核实：哈希失效、状态推导、记录校验、引文定位、路径边界、接口与候选抽取。"""

from __future__ import annotations

import json
from contextlib import redirect_stdout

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
    # 英文引文不进哈希；中文引文仍进。
    c = json.loads(json.dumps(a))
    c["anchor"]["quote"]["en"] = "DemoKF sets the gain weights"
    assert ev.content_hash(c) == h and ev.hash_payload(c)["hash_v"] == ev.HASH_VERSION == 3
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
    assert rec["hash_v"] == 3 and rec["en_hash"] == ev.en_hash(store.claim(cid))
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
    rows = [{"type": "block", "id": "p-1", "kind": "para", "cells": {"zh": {"html": html, "file": "z.tex", "line": 1}}}]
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
    rows = [{"type": "block", "id": "p-1", "kind": "para", "cells": {"zh": {"html": zh, "file": "z.tex", "line": 3},
             "en": {"html": en, "file": "e.tex", "line": 3}}}]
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
    rows = [{"type": "block", "id": "t-1", "kind": "table", "cells": {"zh": {"html": html, "file": "z.tex", "line": 1}}}]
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
@misc{y2021, title={A Fictional Catalog Of Colored Ceramic Tiles}, author={Lee, K.}, year=2021, note={arXiv:2101.00001}}
@book{z1999, title={Missing Book}, author={Zed, A.}, year={1999}}
""", encoding="utf-8")
    other = tmp_path / "lib"
    other.mkdir()
    (other / "A_Fictional_Catalog_Of_Colored_Ceramic_Tiles.pdf").write_bytes(b"%PDF-1.4")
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
| A01 | `/path/to/results/report.md` |

## Section 3 (method)

| Value | Meaning | Source |
|---|---|---|
| 100 m | divergence threshold | A01 l.48 |
| 0.0041 | demo gate | X2 |
""", encoding="utf-8")
    rows, keys = parse_ledger(ledger)
    assert keys == {"A01": "`/path/to/results/report.md`"} and len(rows) == 2
    hit = ledger_matches("100", rows)
    assert hit[0]["value"] == "100 m" and hit[0]["paths"] == [{"key": "A01", "path": "/path/to/results/report.md"}]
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


# ---------------------------------------------------------------------------
# 版面编号：引用编号与交叉引用编号漂移不让锚点与签名失效
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("DemoNet [24]：分层", "DemoNet ：分层"),
    ("对应 [1, 2]。参数 [19–21]。", "对应 。参数 。"),
    ("IEEE [1]–[3], [5] 与 [5, Sec. 3] 及 [?]", "IEEE  与  及 "),
    ("见表 VII 与图 4(a)，如表 II–IV 所示", "见表# 与图#，如表# 所示"),
    ("（第 V-B 节）、附录 A、图 S3", "（第#节）、附录#、图#"),
    ("Table~\\ref{tab:x} and Fig. 4a, Section V-B, Eqs. (3)–(5)", "Table# and Fig.#, Section#, Eqs.#"),
    ("式 (12) 与 (3)；按 (4) 更新", "式#；按 (#) 更新"),
    ("(Smith et al., 2020; Doe 2019) and Smith et al. (2020)", " and Smith et al."),
    ("\\citep{a,b} x", " x"),
    # 不是编号：区间、正文数字、复合词里的“表/图”、普通括号里的数、紧跟字母的 I
    ("区间 [0, 1] 内代表 3 种地图 2 与 (n=2000)，Table In", "区间 [0, 1] 内代表 3 种地图 2 与 (n=2000)，Table In"),
    # 数学式原样保留
    ("$\\alpha\\in[1,5]$ 与 $x(3)$ [7]", "$\\alpha\\in[1,5]$ 与 $x(3)$ "),
])
def test_layout_free(text, expected):
    assert ev.layout_free(text) == expected


def test_anchor_ignores_numbering_but_not_content():
    text = "回路与 DemoKF 最接近的 DemoNet [22] 由示例网络读取输入（表 III，第 IV-A 节）。"
    assert ev.find_quote(text, "最接近的 DemoNet [24] 由示例网络读取输入（表 V，第 II-C 节）")
    assert ev.find_quote(text, "最接近的 DemoNet 由示例网络")  # 引文里没有编号也算
    assert not ev.find_quote(text, "最接近的 DemoNet [24] 由分层示例网络读取")  # 文字真的变了


def test_hash_v3_ignores_numbering_v2_does_not():
    a = claim()
    b = json.loads(json.dumps(a))
    b["anchor"]["quote"]["zh"] = "DemoKF [31] 调节 增益权重"
    assert ev.content_hash(a) == ev.content_hash(b) and ev.content_hash(a, 2) != ev.content_hash(b, 2)
    b["anchor"]["quote"]["zh"] = "DemoKF [31] 调节 增益的权重"
    assert ev.content_hash(a) != ev.content_hash(b)
    b = json.loads(json.dumps(a))
    b["anchor"]["cite"] = ["other"]  # 引用键仍进哈希
    assert ev.content_hash(a) != ev.content_hash(b)


def test_v2_records_stay_valid_and_migration_carries_them_over(store):
    (cid,) = store.save_claims([claim()])
    c = store.claim(cid)
    h2 = ev.content_hash(c, 2)
    # 改版前写下的记录（hash_v=2）与更早的无版本记录。
    with open(store.log, "a", encoding="utf-8") as fh:
        for rec in ({"claim": cid, "kind": "ai", "model": "m1", "verdict": "support", "reason": "r", "hash": h2,
                     "hash_v": 2, "at": "2026-11-01T00:00:00+00:00"},
                    {"claim": cid, "kind": "ai", "model": "m0", "verdict": "refute", "reason": "r", "hash": h2,
                     "at": "2026-10-01T00:00:00+00:00"}):
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    s = ev.summarize(c, store.attestations())
    assert s["status"] == "awaiting-author" and list(s["ai_latest"]) == ["m1"] and h2 in s["accepted"]
    # 新签名按 v3；作者确认与 v2 签名并存。
    store.append([{"claim": cid, "kind": "author", "verdict": "confirm", "hash": ev.content_hash(c)}])
    assert ev.summarize(c, store.attestations())["status"] == "verified"
    # 迁移：只列出不写；写入后只追加 migration 记录，再跑一次没有新记录。
    before = store.log.read_text(encoding="utf-8")
    plan = store.migrate()
    assert [r["claim"] for r in plan] == [cid] and store.log.read_text(encoding="utf-8") == before
    assert [r["claim"] for r in store.migrate(write=True)] == [cid]
    after = store.log.read_text(encoding="utf-8")
    assert after.startswith(before) and json.loads(after.splitlines()[-1])["kind"] == "migration"
    assert store.migrate() == []
    # 之后只改引文里的编号：v2 哈希变了，但迁移把旧 v2 签名接到 v3，状态不变。
    changed = store.claim(cid)
    changed["anchor"]["quote"]["zh"] = "DemoKF [31] 调节 增益权重"
    store.save_claims([changed])
    s = ev.summarize(store.claim(cid), store.attestations())
    assert ev.content_hash(store.claim(cid), 2) != h2
    assert s["status"] == "verified" and list(s["ai_latest"]) == ["m1"] and len(s["stale"]) == 1  # 无版本的 v1 仍失效
    # 引文内容真的改了：全部失效。
    changed["anchor"]["quote"]["zh"] = "DemoKF [31] 调节 增益的权重"
    store.save_claims([changed])
    assert ev.summarize(store.claim(cid), store.attestations())["status"] == "stale"


def test_without_migration_v2_records_follow_v2_hash(store):
    (cid,) = store.save_claims([claim()])
    h2 = ev.content_hash(store.claim(cid), 2)
    with open(store.log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"claim": cid, "kind": "ai", "model": "m1", "verdict": "support", "reason": "r",
                             "hash": h2, "hash_v": 2}) + "\n")
    changed = store.claim(cid)
    changed["anchor"]["quote"]["zh"] = "DemoKF [31] 调节 增益权重"
    store.save_claims([changed])
    # 没登记迁移时，旧签名仍严格按 v2（原样引文）校验。
    assert ev.summarize(store.claim(cid), store.attestations())["status"] == "stale"


DEMO_CITE_ZH = """
%%¶ intro-05
如表~\\ref{tab:demo} 所示，甲方法 \\cite{alpha} 与乙方法 \\cite{beta,gamma} 都调节量测权重（第~\\ref{sec:demo}节）。
"""
DEMO_CITE_EN = """
%%¶ intro-05
As shown in Table~\\ref{tab:demo}, methods A \\cite{alpha} and B \\cite{beta,gamma} both tune the measurement weight (Section~\\ref{sec:demo}).
"""
DEMO_EARLIER_ZH = """
%%¶ intro-00b
\\section{背景}\\label{sec:bg}
早先的工作 \\cite{zeta} 见表~\\ref{tab:first}。
\\begin{table}[!t]\\caption{先出现的表}\\label{tab:first}\\begin{tabular}{c}x\\\\\\end{tabular}\\end{table}
"""
DEMO_EARLIER_EN = """
%%¶ intro-00b
\\section{Background}\\label{sec:bg}
Earlier work \\cite{zeta} is listed in Table~\\ref{tab:first}.
\\begin{table}[!t]\\caption{An earlier table}\\label{tab:first}\\begin{tabular}{c}x\\\\\\end{tabular}\\end{table}
"""


def _demo_rows(demo_cfg, state_dir, order):
    """按 order 的顺序给引用编号（写一份只有 \\bibcite 的 .aux，代替真实编译）；表号、节号按源码顺序推算。"""
    from marglot.document import PaperState

    ms = demo_cfg.paper("demo").dir / "manuscript-ieee"
    for d in (ms, ms / "zh"):
        (d / "build").mkdir(exist_ok=True)
        (d / "build" / "main.aux").write_text("".join(f"\\bibcite{{{k}}}{{{n}}}\n" for n, k in enumerate(order, 1)),
                                              encoding="utf-8")

    paper = demo_cfg.paper("demo")
    return PaperState(paper, demo_cfg.repo, paper.state_dir(state_dir)).get().doc["rows"]


def test_demo_renumbered_cites_and_tables_keep_anchor_and_signature(demo_cfg, tmp_path):
    """demo 稿件：主张按渲染文字写引文并签名；之后在前面插入一条引用、一张表与一节，[n]、表号、节号全部后移。"""
    ms = demo_cfg.paper("demo").dir / "manuscript-ieee"
    bib = "\n".join(f"@article{{{k},title={{{k}}},author={{A}},year={{2020}},journal={{J}}}}"
                    for k in ("zeta", "alpha", "beta", "gamma"))
    for d in (ms, ms / "zh"):
        (d / "refs.bib").write_text(bib, encoding="utf-8")
    zh, en = ms / "zh" / "sections" / "intro.tex", ms / "sections" / "intro.tex"
    table = ("\\begin{table}[!t]\\caption{%s}\\label{tab:demo}\\begin{tabular}{c}x\\\\\\end{tabular}\\end{table}\n")
    zh.write_text(zh.read_text(encoding="utf-8").replace("\\section{引言}", "\\section{引言}\\label{sec:demo}")
                  + DEMO_CITE_ZH + "%%¶ intro-06\n" + table % "演示表", encoding="utf-8")
    en.write_text(en.read_text(encoding="utf-8").replace("\\section{Introduction}", "\\section{Introduction}\\label{sec:demo}")
                  + DEMO_CITE_EN + "%%¶ intro-06\n" + table % "Demo table", encoding="utf-8")
    texts = ev.para_texts(_demo_rows(demo_cfg, tmp_path / "s1", ["alpha", "beta", "gamma"]))
    before = texts["intro-05"]["zh"]
    assert "[1]" in before and "[2], [3]" in before and "表\u00a02" in before and "第\u00a01" in before, before

    store = ev.EvidenceStore(tmp_path / "ev" / "2026-demo-paper")
    quote = before.strip()  # 整句：含表号、[n] 与节号
    (cid,) = store.save_claims([{"type": "literature", "doc": "main", "anchor": {
        "para": "intro-05", "quote": {"zh": quote}, "cite": ["alpha"]}, "evidence": []}])
    store.append([{"claim": cid, "kind": "ai", "model": "m1", "verdict": "support", "reason": "r",
                   "hash": ev.content_hash(store.claim(cid))}])
    assert not ev.summarize(store.claim(cid), store.attestations(), texts)["unanchored"]

    # 在前面插入一节（带一条更早的引用和一张更早的表）：[n]、表号、节号全部漂移。
    for path, extra in ((zh, DEMO_EARLIER_ZH), (en, DEMO_EARLIER_EN)):
        body = path.read_text(encoding="utf-8")
        cut = body.index("%%¶ intro-00")
        path.write_text(body[:cut] + extra.lstrip("\n") + body[cut:], encoding="utf-8")
    texts = ev.para_texts(_demo_rows(demo_cfg, tmp_path / "s2", ["zeta", "alpha", "beta", "gamma"]))
    after = texts["intro-05"]["zh"]
    assert "[2]" in after and "[3], [4]" in after and "表\u00a03" in after and "第\u00a02" in after, after
    assert quote not in after  # 旧引文原样已经找不到
    s = ev.summarize(store.claim(cid), store.attestations(), texts)
    assert not s["unanchored"] and s["status"] == "awaiting-author"
    # 主张文件里把引文改成新编号，签名也不失效（v3 哈希不含编号）。
    changed = store.claim(cid)
    changed["anchor"]["quote"]["zh"] = after.strip()
    store.save_claims([changed])
    assert ev.summarize(store.claim(cid), store.attestations(), texts)["status"] == "awaiting-author"


def test_cli_list_pages_and_blind(demo_cfg, tmp_path, capsys, monkeypatch):
    from conftest import setup_rich_demo
    from marglot import cli
    from marglot.ext.evidence import cli as commands

    cfg_path = demo_cfg.path
    cfg_path.write_text(cfg_path.read_text() + '\n[plugins]\nenable=["evidence"]\n')
    setup_rich_demo(demo_cfg.paper("demo").manuscript)
    monkeypatch.setattr(commands, "rows_for", lambda *args: [])
    store = ev.EvidenceStore(tmp_path / demo_cfg.paper("demo").name)
    first = claim(statement="字" * 49)
    first["evidence"][0]["original"] = "excerpt" * 5000
    ids = store.save_claims([first, *[claim() for _ in range(20)], claim(doc="supp")])
    old = {"claim": ids[0], "kind": "ai", "model": "m1", "verdict": "support", "reason": "保密",
           "hash": ev.content_hash(first, 2), "hash_v": 2}
    store.log.write_text(json.dumps(old) + "\n", encoding="utf-8")
    store.append([{"claim": ids[0], "kind": "author", "verdict": "confirm", "hash": ev.content_hash(first)}])
    cmd = ["evidence", "list", "--config", str(cfg_path), "--paper", "demo", "--state-dir", str(tmp_path),
           "--evidence-repo", str(tmp_path)]

    def read(*args):
        assert cli.main([*cmd, "--json", *args]) == 0
        return json.loads(capsys.readouterr().out)

    directory = read()
    assert directory["paras"] == [{"para": "rel-02", "count": 21}] and directory["matched"] == 21
    assert directory["nextSteps"][0]["arguments"]["para"] == "rel-02"
    start = read("--para", "rel-02")
    tail = read("--para", "rel-02", "--offset", "20")
    assert start["nextSteps"][1]["arguments"]["offset"] == 20 and len(tail["nextSteps"]) == 1
    assert start["nextSteps"][1]["arguments"]["evidence_repo"] == str(tmp_path)
    empty = read("--para", "rel-02", "--offset", "22")
    assert empty["claims"] == [] and empty["nextSteps"][0]["arguments"]["action"] == "help"
    assert start["matched"] == tail["matched"] == 21 and tail["offset"] == 20
    assert len(start["claims"]) == 20
    assert [c["id"] for c in start["claims"] + tail["claims"]] == ids[:-1]
    assert start["claims"][0] == {"id": ids[0], "doc": "main", "type": "literature", "para": "rel-02",
                                  "status": "verified", "unanchored": True, "hash": ev.content_hash(first),
                                  "statement": "字" * 48 + "…", "ai": {"m1": "support"}}
    filtered = read("--claim", ",".join(ids[:2]), "--status", "unanchored", "--para", "rel-02", "--unsigned-by", "m1")
    assert filtered["counts"] == start["counts"] and filtered["matched"] == 1
    assert filtered["claims"][0]["id"] == ids[1]
    assert [c["id"] for c in read("--doc", "supp", "--para", "rel-02")["claims"]] == ids[-1:]
    item = ev.payload(store, [], "main")["claims"][0]
    assert item["anchor"] == first["anchor"] and item["evidence"] == first["evidence"]
    assert old["hash"] in item["check"]["accepted"] and item["check"]["ai"] == [old]
    blind = read("--blind", "--claim", ids[0])
    assert blind["counts"] == {"unanchored": 21}
    assert blind["claims"][0]["status"] == "blind" and not blind["claims"][0]["ai"]
    assert blind["nextSteps"][0]["arguments"]["blind"]
    assert cli.main(cmd) == 0
    toc = capsys.readouterr()
    assert toc.out == "rel-02\t21\n" and "main" in toc.err
    assert cli.main([*cmd, "--para", "rel-02"]) == 0
    tsv = capsys.readouterr()
    assert len(tsv.out.splitlines()) == 20 and all(len(line.split("\t")) == 6 for line in tsv.out.splitlines())
    assert "21 条" in tsv.err
    cmd[1] = "show"
    assert cli.main([*cmd, "--claim", ids[1]]) == 0
    assert json.loads(capsys.readouterr().out)["evidence"] == claim()["evidence"]
    query = [*cmd, "--claim", ids[0], "--blind"]
    assert cli.main(query) == 3
    refused = capsys.readouterr()
    assert refused.out == "" and "32768" in refused.err and "--claim" in refused.err
    dest = tmp_path / "claim.json"
    with dest.open("w") as stream, redirect_stdout(stream):
        assert cli.main(query) == 0
    details = dest.read_text()
    check = json.loads(details)["check"]
    assert check["status"] == "blind" and not check["ai"]
    assert not check["author"] and not check["author_history"] and not check["ai_latest"]
    assert "保密" not in details and "confirm" not in details and "excerpt" * 5000 in details


def test_cli_check_overflow_keeps_failure_and_writes(cfg, cfg_path, tmp_path, capsys, monkeypatch):
    from marglot import cli
    from marglot.ext.evidence import cli as commands

    store = ev.EvidenceStore(tmp_path / cfg.paper("example").name)
    good, bad = store.save_claims([claim(), claim()])
    monkeypatch.setattr(commands, "rows_for", lambda *args: [])
    monkeypatch.setattr(commands, "mechanical_checks", lambda _, c, texts: (c["id"] == good, ["长" * 11000]))
    cmd = ["evidence", "check", "--config", str(cfg_path), "--paper", "example", "--state-dir", str(tmp_path),
           "--evidence-repo", str(tmp_path)]
    assert cli.main([*cmd, "--write"]) == 1
    refused = capsys.readouterr()
    total = "共 2 条：通过 1，未通过 1"
    assert refused.out == "" and total in refused.err and "--failed-only" in refused.err and "已写入 2" in refused.err
    assert [r["claim"] for r in store.attestations()] == [good, bad]

    def saved(*flags):
        dest = tmp_path / "results.tsv"
        with dest.open("w") as stream, redirect_stdout(stream):
            assert cli.main([*cmd, *flags]) == 1
        return dest.read_text().splitlines()

    lines = saved()
    assert lines[0].startswith(good) and lines[1].startswith(bad) and lines[2] == total
    assert saved("--failed-only") == lines[1:]
    filtered = saved("--failed-only", "--write")
    assert filtered[0] == lines[1] and filtered[-1] == total
    assert [r["claim"] for r in store.attestations()] == [good, bad, good, bad]


def test_directory_slices_errors_and_blind(demo_cfg, tmp_path, capsys, monkeypatch):
    from marglot import cli
    from marglot.ext.evidence import cli as commands

    monkeypatch.setattr(commands, "rows_for", lambda *args: [])
    cfg = demo_cfg.path
    cfg.write_text(cfg.read_text() + '\n[plugins]\nenable=["evidence"]\n')
    store = ev.EvidenceStore(demo_cfg.paper("demo").dir)
    items = [claim() for _ in range(23)]
    for i, item in enumerate(items):
        item["anchor"]["para"] = f"p{(i+7)%22}"
    ids = store.save_claims(items)
    store.append([{"claim": ids[0], "kind": "ai", "model": "M", "hash": ev.content_hash(items[0]),
                   "verdict": "support", "reason": "secret"}])
    (store.claims_dir / "c9000.json").write_text("{")
    cmd = ["evidence", "list", "--config", str(cfg), "--paper", "demo", "--state-dir", str(tmp_path), "--json"]

    def read(*args):
        assert cli.main([*cmd, *args]) == 0
        return json.loads(capsys.readouterr().out)

    all_rows = read()
    assert len(all_rows["paras"]) == 22 and sum(r["count"] for r in all_rows["paras"]) == 23
    assert all_rows["paras"][0] == {"para": "p7", "count": 2} and "c9000" in all_rows["errors"][0]
    filters = ["--blind", "--unsigned-by", "M", "--status", "unanchored"]
    part = read(*filters, "--limit", "20")
    tail = read(*filters, "--offset", "20")
    assert part["matched"] == tail["matched"] == 22 and part["counts"] == {"unanchored": 23}
    assert part["para_count"] == 22 and len(part["paras"]) == 20 and len(tail["paras"]) == 2
    assert len(tail["nextSteps"]) == 1 and "secret" not in str(part)
    for call in part["nextSteps"]:
        args = call["arguments"]
        assert args["blind"] and args["unsigned_by"] == "M" and args["status"] == "unanchored"
    assert "offset" not in tail["nextSteps"][0]["arguments"]
    assert read("--offset", "23")["paras"] == []


def test_refnote_read_only_directory(demo_cfg, tmp_path, capsys):
    from marglot import cli
    from marglot.ext.evidence.refnotes import RefNotes

    cfg = demo_cfg.path
    cfg.write_text(cfg.read_text() + '\n[plugins]\nenable=["evidence"]\n')
    store = ev.EvidenceStore(demo_cfg.paper("demo").dir)
    notes = RefNotes(store.media)
    cmd = ["evidence", "refnote", "--paper", "demo", "--config", str(cfg), "--state-dir", str(tmp_path)]

    def read(*opts):
        assert cli.main([*cmd, "--op", "list", "--json", *opts]) == 0
        return json.loads(capsys.readouterr().out)

    assert read("--key", "unknown")["notes"] == [] and not notes.root.exists()
    assert cli.main([*cmd, "--key", "unknown"]) == 0
    assert capsys.readouterr().out == notes.path("unknown").read_text() + "\n"
    for key in ("b", "a", "c"):
        notes.init(key, None, [])
    notes.set_state("b", "reading", "reader")
    notes.append("b", "### p.2\nsecret", "reader")
    directory = read()
    assert directory["groups"][0] == {"status": "empty", "count": 3, "keys": ["a", "c", "unknown"]}
    assert directory["nextSteps"][0]["arguments"]["op"] == "list"
    assert read("--status", "reading")["groups"] == [{"status": "reading", "count": 1, "keys": ["b"]}]
    meta = read("--key", "b")
    assert meta["notes"][0]["reader"] == "reader" and meta["notes"][0]["excerpts"] == "1"
    assert "secret" not in str(meta) and meta["nextSteps"][0]["arguments"]["action"] == "help"
    assert meta["notes"] == [r for r in notes.listing() if r["bib"] == "b"]
    assert cli.main([*cmd, "--op", "list", "--key", "b"]) == 0
    assert capsys.readouterr().out.startswith("b\treading\treader")


def test_sources_project_after_lookup(demo_cfg, capsys, monkeypatch):
    from marglot import cli
    from marglot.ext.evidence import cli as commands

    cfg = demo_cfg.path
    cfg.write_text(cfg.read_text() + '\n[plugins]\nenable=["evidence"]\n')
    store = ev.EvidenceStore(demo_cfg.paper("demo").dir)
    first, second = store.save_claims([claim(), claim(doc="supp")])
    calls = []

    class References:
        def sources(self, keys):
            calls.append(keys)
            return [{"bib": keys[0], "pdf_status": "local" if len(calls) == 1 else "source_unavailable"}]

    monkeypatch.setattr(commands, "references", lambda *args: References())
    monkeypatch.setenv("MARGLOT_CALLER", "mcp")
    cmd = ["evidence", "sources", "--config", str(cfg), "--paper", "demo"]
    assert cli.main([*cmd, "--pdf-search", str(demo_cfg.repo), "--write"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(calls) == 2 and "已更新 2" in out["text"] and second in out["text"]
    assert store.claim(first)["sources"][0]["pdf_status"] == "local"
    step = out["nextSteps"][0]["arguments"]
    assert step["claim"] == second and "write" not in step and "pdf_search" not in step
    assert cli.main([*cmd, "--claim", second]) == 0
    item = json.loads(capsys.readouterr().out)
    assert "缺 PDF" in item["text"] and item["nextSteps"][0]["arguments"]["doc"] == "supp"
    assert item["nextSteps"][0]["arguments"]["action"] == "show" and len(calls) == 3


def test_sources_search_copy_and_recheck(demo_cfg, tmp_path, monkeypatch, capsys):
    import shutil
    from marglot import cli
    from marglot.ext.evidence.extract import References

    cfg = demo_cfg.path
    cfg.write_text(cfg.read_text() + '\n[plugins]\nenable=["evidence"]\n')
    paper = demo_cfg.paper("demo")
    store = ev.EvidenceStore(paper.dir)
    ids = store.save_claims([claim(), claim(doc="supp")])
    key = "doe2020demo"
    (paper.manuscript / "search.bib").write_text("@article{" + key + ", title={Example PDF Title}}\n")
    pdf = tmp_path / "external.pdf"
    pdf.write_bytes(b"test")
    searches, copies = [], []
    copy = shutil.copy2

    def search(self, title):
        searches.append(title)
        return pdf, "test"

    def copy_file(src, dest):
        copies.append(src)
        return copy(src, dest)

    monkeypatch.setattr(References, "_search", search)
    monkeypatch.setattr(shutil, "copy2", copy_file)
    cmd = ["evidence", "sources", "--paper", "demo", "--config", str(cfg)]
    assert cli.main([*cmd, "--pdf-search", str(tmp_path)]) == 0
    assert "缺 PDF 0" in capsys.readouterr().out
    assert len(searches) == len(copies) == 1
    assert (store.media / "pdfs" / f"{key}.pdf").read_bytes() == b"test"
    assert cli.main([*cmd, "--claim", ids[1]]) == 0
    assert "PDF 齐" in capsys.readouterr().out and len(copies) == 1
    assert all("sources" not in store.claim(cid) for cid in ids)


def test_legacy_data_remains_literal_and_refs_are_signed():
    old = claim(evidence=[{"kind": "data", "path": "/example/source", "value": "16"}])
    ev.validate_claim(old)
    for version in (2, 3):
        signed = {"kind":"ai", "model":"test", "claim":"c0010", "hash_v":version,
                  "hash":ev.content_hash(old, version), "verdict":"support"}
        assert ev.summarize(dict(old, id="c0010"), [signed])["status"] == "awaiting-author"
    item = {"kind":"data", "ref":"wins", "rev":"a"*64, "uses":[{"display":"16"}]}
    h = ev.content_hash(claim(evidence=[item]))
    assert ev.content_hash(claim(evidence=[dict(item, rev="b"*64)])) != h
    assert ev.content_hash(claim(evidence=[dict(item, uses=[{"display":"17"}])])) != h


def test_claim_quote_accepts_any_paper_language():
    from marglot.ext.evidence.evidence import EvidenceError, validate_claim
    from marglot.ext.evidence.evidence import TYPES
    base = {"id": "c0001", "type": TYPES[0], "anchor": {"para": "intro-01", "quote": {"es": "El mismo párrafo."}}}
    try:
        validate_claim(base)
    except EvidenceError as e:  # 其它必填字段缺失可以报，但不能因 quote 只有 es 而报
        assert "quote" not in str(e), e
    base["anchor"]["quote"] = {}
    with pytest.raises(EvidenceError, match="quote"):
        validate_claim(base)
