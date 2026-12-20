"""批注库：增删改查、轮次提交与锁定、已读标记、导出（JSON + Markdown）与回复往返。"""

from __future__ import annotations

import json
from contextlib import redirect_stdout

import pytest

from marglot import cli
from marglot.ext.export_md.exporting import export, load_batch, markdown
from marglot.store import Store, StoreError


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "annotations.sqlite", "demo-paper")


def test_crud_and_validation(store):
    note = store.create(para_id="res-01", lang="en", category="措辞", quote="six of eight", text="改成 6 of 8")
    assert note["id"] == 1 and note["status"] == "open" and note["round"] == 1 and note["paper"] == "demo-paper"
    updated = store.update(note["id"], text="改成 “6 of 8”", category="数字")
    assert updated["text"] == "改成 “6 of 8”" and updated["category"] == "数字"
    assert updated["updated_at"] >= note["updated_at"]
    assert [n["id"] for n in store.list(para_id="res-01")] == [1]
    with pytest.raises(StoreError):
        store.create(para_id="res-01", lang="fr", category="措辞", text="x")
    with pytest.raises(StoreError):
        store.create(para_id="res-01", lang="zh", category="风格", text="x")
    with pytest.raises(StoreError):
        store.create(para_id="res-01", lang="zh", category="措辞", text="   ")
    store.delete(note["id"])
    assert store.list() == []
    with pytest.raises(StoreError) as exc:
        store.get(1)
    assert exc.value.status == 404


def test_new_notes_need_only_text(store):
    """新批注只有文字（和可选引文）：语言记为 auto，类别记为“其他”；Markdown 摘要不写这两项。"""
    note = store.create(para_id="res-03", quote="收益递减", text="这句可以删掉")
    assert note["lang"] == "auto" and note["category"] == "其他"
    legacy = store.create(para_id="res-03", lang="en", category="数字", text="旧式批注")
    payload, md = export(store, None, "current", "all")
    lines = {n["id"]: line for n in payload["annotations"] for line in md.splitlines() if line.startswith(f"- **#{n['id']}**")}
    assert "类别" not in lines[note["id"]] and "针对" not in lines[note["id"]]
    assert "类别 数字" in lines[legacy["id"]] and "针对英文" in lines[legacy["id"]]
    assert {"lang", "category", "quote", "text"} <= set(payload["annotations"][0])  # JSON 字段保持兼容


def test_old_database_is_migrated_in_place(tmp_path):
    """旧库的 lang 约束不含 auto：打开时先备份再重建表，原有批注一条不少。"""
    import sqlite3

    path = tmp_path / "annotations.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE annotations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, paper TEXT NOT NULL, para_id TEXT NOT NULL,
            lang TEXT NOT NULL CHECK (lang IN ('zh', 'en', 'both')),
            category TEXT NOT NULL CHECK (category IN ('措辞', '内容', '数字', '图表', '引用', '删改', '其他')),
            quote TEXT, text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', reply TEXT, round INTEGER NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, author TEXT NOT NULL DEFAULT 'user', zh_sha TEXT,
            en_sha TEXT, replied_at TEXT);
        INSERT INTO annotations (paper, para_id, lang, category, quote, text, round, created_at, updated_at)
        VALUES ('demo-paper', 'intro-01', 'zh', '措辞', '引文', '旧批注', 1, '2026-11-05T00:00:00+00:00',
                '2026-11-05T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()
    store = Store(path, "demo-paper")
    old = store.list()
    assert len(old) == 1 and old[0]["text"] == "旧批注" and old[0]["lang"] == "zh" and old[0]["category"] == "措辞"
    assert store.create(para_id="intro-01", text="新批注")["lang"] == "auto"
    assert list(tmp_path.glob("annotations.backup-*.sqlite")), "迁移前应有备份"
    Store(path, "demo-paper")  # 再次打开不再迁移
    assert len(list(tmp_path.glob("annotations.backup-*.sqlite"))) == 1


def test_rounds_submit_and_lock(store):
    a = store.create(para_id="intro-01", lang="zh", category="内容", text="第一条")
    submitted = store.submit_round(commit="abc123", sync_tag="zh-en-sync/7", note="先处理数字")
    assert submitted["round"] == 1 and submitted["submitted_at"] and submitted["count"] == 1
    with pytest.raises(StoreError) as exc:
        store.update(a["id"], text="改")
    assert exc.value.status == 409
    with pytest.raises(StoreError):
        store.delete(a["id"])
    b = store.create(para_id="intro-02", lang="all", category="其他", text="第二轮")
    assert b["round"] == 2
    with pytest.raises(StoreError):
        # 空轮不能提交
        Store(store.path, "other-paper").submit_round()
    rounds = store.rounds()
    assert [r["round"] for r in rounds] == [1, 2] and rounds[0]["count"] == 1 and rounds[1]["submitted_at"] is None


def test_reads(store):
    store.set_read("res-01", True, shas={"zh": "aaaa1111", "en": "bbbb2222"})
    assert store.reads()["res-01"]["shas"] == {"zh": "aaaa1111", "en": "bbbb2222"}
    store.set_read("res-01", False)
    assert "res-01" not in store.reads()


def test_export_deleted_and_partial_anchors(store):
    gone = store.create(para_id="h:subsubsection:exp-58", para_ids=["exp-57"], text="删掉小节")
    kept = store.create(para_id="exp-57", para_ids=["exp-58"], text="合并段落", shas={"zh": "old"})
    store.submit_round()
    store.reply(gone["id"], "replied", "已删")
    store.followup(gone["id"], "还需要合并图吗？")
    doc = {"rows": [{"type": "block", "id": "exp-57", "deleted": True},
                    {"type": "block", "id": "exp-58", "cells": {"zh": {"file": "exp.tex", "line": 3, "sha": "other"}}}]}
    payload, md = export(store, doc, 1)
    first, last = payload["annotations"]
    assert first["id"] == kept["id"] and first["anchor_id"] == "exp-58"
    assert first["location"]["zh"]["line"] == 3 and not first["changed_since_note"]
    assert last["orphaned"] and last["para_id"] == "h:subsubsection:exp-58"
    assert md.count("原段落已删除") == 1 and "已删" in md
    payload, md = export(store, doc, "current")
    assert payload["context_notes"][str(gone["id"])]["orphaned"]
    assert "原段落已删除" in md and "还需要合并图吗？" in md
    assert "原段落已删除" not in export(store, None, "all")[1]


def test_export_reply_round_trip(store, tmp_path):
    n1 = store.create(para_id="res-02", lang="en", category="数字", quote="13.77", text="与表中不一致", shas={"en": "1234abcd"})
    n2 = store.create(para_id="intro-01", lang="zh", category="措辞", text="句子太长\n建议拆成两句")
    n3 = store.create(para_id="res-02", lang="zh", category="图表", text="表头单位")
    store.submit_round(commit="c0ffee", sync_tag="zh-en-sync/7")
    doc = {
        "header": {"commit": {"short": "c0ffee"}, "sync": {"tag": "zh-en-sync/7"}},
        "rows": [
            {"type": "heading", "key": "h:section:intro-01", "level": "section", "id": None,
             "cells": {"zh": {"number": "I", "text": "引言"}, "en": {"number": "I", "text": "Introduction"}}},
            {"type": "block", "id": "intro-01", "cells": {"zh": {"file": "zh/sections/01.tex", "line": 4, "html": "<p>引言段</p>", "sha": "z1"},
             "en": {"file": "sections/01.tex", "line": 4, "html": "<p>Intro</p>", "sha": "e1"}}},
            {"type": "block", "id": "res-02", "cells": {"zh": {"file": "zh/sections/05.tex", "line": 30, "html": "<p>表</p>", "sha": "z2"},
             "en": {"file": "sections/05.tex", "line": 31, "html": "<p>Table</p>", "sha": "e2-changed"}}},
        ],
    }
    payload, md = export(store, doc, "latest", "open")
    assert payload["round"] == 1 and payload["count"] == 3 and payload["status"] == "open"
    # 按文档顺序分组：intro-01 在 res-02 之前。
    assert [a["para_id"] for a in payload["annotations"]] == ["intro-01", "res-02", "res-02"]
    first_res = next(a for a in payload["annotations"] if a["id"] == n1["id"])
    assert first_res["location"]["en"] == {"file": "sections/05.tex", "line": 31}
    assert first_res["changed_since_note"] == {"en": True}
    assert "## intro-01 · I 引言" in md and "## res-02" in md
    assert md.index("## intro-01") < md.index("## res-02")
    assert "  > 13.77" in md and "建议拆成两句" in md
    # 单条回复与批量回复（原子：任何一条不合法则全部不写）。
    store.reply(n1["id"], "replied", "已与表 III 核对，改为 13.77")
    batch = tmp_path / "replies.json"
    batch.write_text(json.dumps([{"id": n2["id"], "declined": True, "reply": "保留原句"},
                                 {"id": n3["id"], "reply": "已改", "declined": "false"}], ensure_ascii=False), encoding="utf-8")
    with pytest.raises(StoreError):
        store.reply_many(load_batch(batch))
    assert store.get(n2["id"])["status"] == "open"
    batch.write_text(json.dumps({"replies": [{"id": n2["id"], "declined": True, "reply": "保留原句"},
                                             {"id": n3["id"], "reply": "已补单位"}]}, ensure_ascii=False), encoding="utf-8")
    store.reply_many(load_batch(batch))
    payload, md = export(store, doc, 1, "all")
    statuses = {a["id"]: (a["status"], a["reply"]) for a in payload["annotations"]}
    assert statuses[n1["id"]] == ("replied", "已与表 III 核对，改为 13.77")
    assert statuses[n2["id"]] == ("replied", "保留原句")
    assert statuses[n3["id"]][0] == "replied"
    assert md.count("回复（未采纳，") == 1 and "保留原句" in md
    assert [a["id"] for a in payload["annotations"] if a["declined"]] == [n2["id"]]
    assert store.reply(n2["id"], "replied", "已拆句")["declined"] is False
    assert export(store, doc, "latest", "open")[0]["count"] == 0
    assert markdown(export(store, None, "all", None)[0]).startswith("# 批注汇总")


def test_cli_round_index_and_note_filters(demo_cfg, tmp_path, capsys, monkeypatch):
    paper = demo_cfg.paper("demo")
    store = Store(paper.state_dir(tmp_path) / "annotations.sqlite", paper.name)
    first = store.create(para_id="intro-01", text="第一轮全文")
    submitted = store.submit_round(commit="abc", note="第一轮备注", sync_tag="sync/1", snapshot="def")
    store.reply(first["id"], "replied", "已改")
    second = store.create(para_id="intro-02", text="第二轮全文")

    def read(command, *options):
        assert cli.main([command, "list", "--config", str(demo_cfg.path), "--paper", "demo",
                         "--state-dir", str(tmp_path), *options]) == 0
        output = capsys.readouterr()
        return json.loads(output.out), output

    with monkeypatch.context() as patch:
        patch.setattr(Store, "list", lambda *a, **kw: pytest.fail("轮次索引不应读取批注全文"))
        index, output = read("note")
        assert read("note", "--round", "all")[0] == index
        rounds, other = read("round")
    assert index.pop("nextSteps")[0]["arguments"]["round"] == "1"
    assert rounds.pop("nextSteps")[0]["name"] == "round"
    assert set(index) == {"current", "rounds", "doc_counts"} and index["doc_counts"] == store.doc_counts()
    assert rounds == {"current": {"round": 2}, "rounds": [
        {"round": 2, "submitted_at": None, "count": 1, "open_count": 1},
        {"round": 1, "submitted_at": submitted["submitted_at"], "count": 1, "open_count": 0},
    ]}
    assert index["rounds"] == rounds["rounds"] and index["current"] == rounds["current"]
    assert output.err == other.err == ""
    assert read("round", "--round", "latest")[0]["rounds"] == store.rounds()[:1]
    for opts, want in [(("--para", "intro-01"), [1]), (("--status", "open"), [2]),
                       (("--doc", "main"), [2, 1]), (("--round", "all", "--status", "open", "--doc", "main",
                                                     "--para", "intro-01"), [])]:
        filtered, raw = read("note", *opts)
        assert [r["round"] for r in filtered["rounds"]] == want
        assert filtered["doc_counts"] == store.doc_counts()
        assert "annotations" not in filtered and "全文" not in raw.out
    sliced = read("note", "--limit", "1")[0]
    assert sliced["matched"] == 2 and sliced["nextSteps"][1]["arguments"]["offset"] == 1
    assert read("note", "--offset", "2")[0]["rounds"] == []
    assert len(output.out.splitlines()) == len(rounds["rounds"]) + 2
    assert read("round", "--round", "current")[0]["rounds"] == [{**store.current_round(), "count": 1, "open_count": 1}]
    for options, expected in [(("--round", "latest"), first), (("--round", "1"), first),
                              (("--round", "current"), second), (("--round", "1", "--para", "intro-01"), first),
                              (("--round", "current", "--status", "open"), second)]:
        page, output = read("note", *options)
        assert page["matched"] == 1 and "rounds" not in page and not output.err
        assert [n["id"] for n in page["annotations"]] == [expected["id"]]


def test_cli_export_and_reply(cfg, cfg_path, tmp_path, capsys):
    """命令行：reply 写回、export 输出 JSON 与 Markdown 文件（使用临时状态目录，不碰真实批注库）。"""
    paper = cfg.paper("example")
    store = Store(paper.state_dir(tmp_path) / "annotations.sqlite", paper.name)
    note = store.create(para_id="res-01", lang="en", category="措辞", quote="beats", text="用 outperforms")
    assert cli.main(["reply", "--config", str(cfg_path), "--paper", "example", "--state-dir", str(tmp_path), "--id", str(note["id"]),
                     "--status", "replied", "--reply", "已改"]) == 0
    assert json.loads(capsys.readouterr().out)["declined"] is False
    for old in ("addressed", "declined"):
        with pytest.raises(SystemExit) as exc:
            cli.main(["reply", "--config", str(cfg_path), "--paper", "example", "--state-dir", str(tmp_path), "--id", str(note["id"]),
                      "--status", old, "--reply", "保留"])
        assert exc.value.code == 2
        with pytest.raises(StoreError):
            store.reply_many([{"id": note["id"], "reply": "保留", "status": old}])
    assert cli.main(["export", "--config", str(cfg_path), "--paper", "example", "--state-dir", str(tmp_path), "--round", "all",
                     "--status", "replied", "--out", str(tmp_path / "exports")]) == 0
    info = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert info["count"] == 1
    data = json.loads(open(info["json"], encoding="utf-8").read())
    assert data["annotations"][0]["reply"] == "已改"
    assert data["annotations"][0]["location"]["en"]["file"].startswith("sections/")
    text = open(info["markdown"], encoding="utf-8").read()
    assert "## res-01" in text and "> beats" in text
    for i in range(20):
        store.create(para_id="res-01", text=f"{i}" + "字" * 600)
    expected = [n["id"] for n in store.list()]
    for fmt in ("md", "json"):
        out = tmp_path / fmt
        cmd = ["export", "--config", str(cfg_path), "--paper", "example", "--state-dir", str(tmp_path), "--round", "all",
               "--no-locations", "--print", fmt]
        assert cli.main([*cmd, "--out", str(out)]) == 3
        refused = capsys.readouterr()
        paths = [next(out.glob(pattern)) for pattern in ("*.json", "*.md")]
        assert refused.out == "" and len(refused.err.splitlines()) == 1
        assert "count=21" in refused.err and all(str(p) in refused.err for p in paths)
        data = json.loads(paths[0].read_text(encoding="utf-8"))
        md = paths[1].read_text(encoding="utf-8")
        assert [n["id"] for n in data["annotations"]] == expected
        assert all(f"**#{nid}**" in md for nid in expected)
        target = out / "stdout"
        with target.open("w") as stream, redirect_stdout(stream):
            assert cli.main([*cmd, "--out", str(out / "redirect")]) == 0
        printed = target.read_text()
        saved = next((out / "redirect").glob(f"*.{fmt}")).read_text(encoding="utf-8")
        assert printed == saved + ("\n" if fmt == "md" else "")
    assert cli.main(["reply", "--config", str(cfg_path), "--paper", "/etc", "--state-dir", str(tmp_path), "--id", "1", "--status", "replied"]) == 2


def test_rounds_gain_snapshot_column_and_keep_old_rows(tmp_path):
    import sqlite3

    path = tmp_path / "annotations.sqlite"
    Store(path, "demo-paper")
    with sqlite3.connect(path) as conn:  # 模拟旧库：rounds 没有 snapshot_sha
        conn.execute("ALTER TABLE rounds RENAME TO r_old")
        conn.execute("CREATE TABLE rounds (paper TEXT NOT NULL, round INTEGER NOT NULL, started_at TEXT NOT NULL, "
                     "submitted_at TEXT, commit_sha TEXT, sync_tag TEXT, note TEXT, PRIMARY KEY (paper, round))")
        conn.execute("INSERT INTO rounds VALUES ('demo-paper', 1, 't0', 't1', 'abc', 'zh-en-sync/1', NULL)")
        conn.execute("DROP TABLE r_old")
    store = Store(path, "demo-paper")
    old = store.rounds()[0]
    assert old["commit_sha"] == "abc" and old["snapshot_sha"] is None
    store.create(para_id="res-01", lang="zh", category="措辞", text="x")
    submitted = store.submit_round(commit="def", sync_tag="zh-en-sync/1", snapshot="5" * 40)
    assert submitted["round"] == 2 and submitted["snapshot_sha"] == "5" * 40


def test_round_directory_40(demo_cfg, tmp_path, capsys):
    paper = demo_cfg.paper("demo")
    store = Store(paper.state_dir(tmp_path) / "annotations.sqlite", paper.name)
    root = store.create(para_id="intro-01", text="第一轮")
    for i in range(38):
        if i:
            item = store.create(para_id="intro-02", text=str(i))
            store.reply(item["id"], "replied", "已改")
        store.submit_round(note=str(i))
    follow = store.followup(root["id"], "追问")
    store.submit_round()
    store.create(para_id="intro-01", text="待确认", author="model")
    common = ["--config", str(demo_cfg.path), "--state-dir", str(tmp_path), "--paper", "demo"]

    def read(*args):
        assert cli.main(["note", "list", *common, *args]) == 0
        return json.loads(capsys.readouterr().out)

    index = read()
    assert len(index["rounds"]) == 40 and index["nextSteps"][0]["arguments"]["round"] == "39"
    assert index["rounds"][2]["open_count"] == 0
    picked = read("--status", "open", "--para", "intro-01", "--doc", "main")
    assert [(r["round"], r["open_count"]) for r in picked["rounds"]] == [(40, 1), (39, 1), (1, 1)]
    assert picked["doc_counts"]["main"]["pending"] == 1
    latest = read("--round", "latest")
    assert latest["annotations"][0]["parent_id"] == root["id"]
    assert latest["annotations"][0]["id"] == follow["id"] == read("--round", "39")["annotations"][0]["id"]
