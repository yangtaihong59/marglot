"""回复署名（reply_by）：旧库迁移、CLI --by / batch by / 配置默认值、导出，以及前端显示。"""

from __future__ import annotations

import json
import sqlite3

import pytest

from marglot import cli
from marglot.ext.export_md.exporting import export
from marglot.store import Store


def test_reply_by_migration_cli_batch_config_and_export(demo_cfg, tmp_path, capsys):
    paper = demo_cfg.paper("demo")
    state_dir = tmp_path / "state"
    db = paper.state_dir(state_dir) / "annotations.sqlite"
    Store(db, paper.name)

    # 模拟旧库（annotations 无 reply_by 列），保留一条已有旧回复
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE annotations RENAME TO annotations_old")
        conn.execute(
            """
            CREATE TABLE annotations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, paper TEXT NOT NULL, doc TEXT NOT NULL DEFAULT 'main',
                para_id TEXT NOT NULL, lang TEXT NOT NULL DEFAULT 'auto' CHECK (lang IN ('zh', 'en', 'both', 'auto')),
                category TEXT NOT NULL DEFAULT '其他' CHECK (category IN ('措辞', '内容', '数字', '图表', '引用', '删改', '其他')),
                quote TEXT, text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'addressed', 'declined', 'closed')),
                reply TEXT, round INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                author TEXT NOT NULL DEFAULT 'user', zh_sha TEXT, en_sha TEXT, replied_at TEXT,
                client_request_id TEXT, parent_id INTEGER, tags TEXT, para_ids TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO annotations (paper, para_id, text, status, reply, round, created_at, updated_at, replied_at) "
            "VALUES (?, 'intro-01', '旧批注', 'addressed', '旧回复内容', 1, '2026-11-05T00:00:00+00:00', "
            "'2026-11-05T00:00:00+00:00', '2026-11-05T01:00:00+00:00')",
            (paper.name,),
        )
        conn.execute("DROP TABLE annotations_old")

    store = Store(db, paper.name)
    assert len(list(db.parent.glob("annotations.backup-*.sqlite"))) == 1
    old_note = store.get(1)
    assert old_note["status"] == "replied" and old_note["declined"] is False
    assert old_note["reply"] == "旧回复内容" and old_note["reply_by"] is None

    n2 = store.create(para_id="intro-01", text="未署名回复测试")
    n3 = store.create(para_id="intro-01", text="CLI --by 测试")
    n4 = store.create(para_id="intro-04", text="batch 条目 by 优先")
    n5 = store.create(para_id="intro-04", text="batch 回落 --by")
    n6 = store.create(para_id="intro-04", text="配置 reply_by 测试")

    base_args = ["--config", str(demo_cfg.path), "--state-dir", str(state_dir), "--paper", "demo"]

    # 1. 不传 --by 且未配置 reply_by → 留空，不猜默认模型名
    assert cli.main(["reply", *base_args, "--id", str(n2["id"]), "--status", "replied", "--reply", "未署名", "--declined"]) == 0
    assert store.get(n2["id"])["reply_by"] is None and store.get(n2["id"])["declined"] is True

    # 2. 单条 --by
    assert cli.main(["reply", *base_args, "--id", str(n3["id"]), "--status", "replied",
                     "--reply", "已按意见修改", "--by", "Model A"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["reply_by"] == "Model A"
    assert store.get(n3["id"])["reply_by"] == "Model A"

    # 3. --batch + --by：条目里的 by 优先于 --by
    batch = tmp_path / "replies.json"
    batch.write_text(json.dumps([
        {"id": n4["id"], "reply": "逐条署名", "by": "Model B"},
        {"id": n5["id"], "declined": True, "reply": "整批署名"},
    ], ensure_ascii=False), encoding="utf-8")
    assert cli.main(["reply", *base_args, "--batch", str(batch), "--by", "Model A"]) == 0
    assert store.get(n4["id"])["reply_by"] == "Model B"
    assert store.get(n5["id"])["reply_by"] == "Model A"

    # 4. 配置里的 reply_by：未传 --by 时生效
    cfg_with_by = tmp_path / "config-by.toml"
    cfg_with_by.write_text(
        demo_cfg.path.read_text(encoding="utf-8") + '\n[defaults]\nreply_by = "Model A"\n',
        encoding="utf-8",
    )
    assert cli.main(["reply", "--config", str(cfg_with_by), "--state-dir", str(state_dir), "--paper", "demo",
                     "--id", str(n6["id"]), "--status", "replied", "--reply", "来自配置"]) == 0
    assert store.get(n6["id"])["reply_by"] == "Model A"

    # 5. 导出：JSON 与 Markdown 都带 reply_by
    payload, md = export(store, None, "all", "all")
    by_id = {n["id"]: n for n in payload["annotations"]}
    assert by_id[1]["reply_by"] is None
    assert by_id[n3["id"]]["reply_by"] == "Model A"
    assert by_id[n4["id"]]["reply_by"] == "Model B"
    assert md.count("回复（未采纳，") == 2
    assert "- 回复（" in md
    assert "- Model A 回复（" in md
    assert "- Model B 回复（" in md


def test_ui_reply_by_label_and_escape(demo_cfg, tmp_path, browser):
    """前端卡片：有 reply_by 显示“<reply_by> 回复”（且转义 HTML），旧回复（无 reply_by）只显示“回复”。"""
    pytest.importorskip("playwright.sync_api")
    from conftest import serve, tbl
    from test_ui_shell import launch

    from marglot.server import create_app

    app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table=tbl())
    store = app.state.registry.store("demo")
    a = store.create(para_id="intro-01", text="第一条批注")
    b = store.create(para_id="intro-01", text="第二条批注")
    c = store.create(para_id="intro-01", text="第三条批注")
    store.reply(a["id"], "replied", "已按意见补充说明", reply_by="Model A")
    store.reply(b["id"], "replied", "已同步英文", reply_by="Model <4> B")
    store.reply(c["id"], "replied", "旧回复没有署名")
    removed = store.create(para_id="deleted", text="原段落已删")
    store.reply(removed["id"], "replied", "保留 <原句>", declined=True)

    server, thread, url = serve(app)
    try:
        ctx = browser.new_context(viewport={"width": 1400, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + "?paper=demo", wait_until="networkidle")
        page.wait_for_selector(f'.note[data-id="{a["id"]}"] .note-reply .who')

        assert page.inner_text(f'.note[data-id="{a["id"]}"] .note-reply .who') == "Model A 回复"
        assert page.inner_text(f'.note[data-id="{b["id"]}"] .note-reply .who') == "Model <4> B 回复"
        assert page.inner_text(f'.note[data-id="{c["id"]}"] .note-reply .who') == "回复"
        # 确认模型名经过 esc，没有注入标签
        assert page.locator(f'.note[data-id="{b["id"]}"] .note-reply .who *').count() == 0
        # 原段落已删除时，仍能在总览看到回复标记和摘要。
        launch(page, "批注", keyboard=False)
        item = page.locator(f'.nl-item[data-id="{removed["id"]}"]')
        assert item.locator(".tagchip").inner_text() == "未采纳"
        assert "保留 <原句>" in item.inner_text()
        assert not errors, errors
        ctx.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
