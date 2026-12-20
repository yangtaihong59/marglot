# SPDX-License-Identifier: MPL-2.0

"""简报后端测试：存储读写、乐观锁与跨会话拦截、update 合并与 null 删除、inbox 过滤与状态流转、
CLI/MCP 调用、Markdown 稳定段落编号与渲染安全。"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marglot import cli, config as configmod, mcp
from marglot.briefs import BRIEFS_PAPER_ID, BriefError, BriefsStore, briefs_dir, inbox_for_session, open_briefs_store
from marglot.briefs_md import format_marglot_link, parse_marglot_link, parse_markdown_rows, render_brief_document
from marglot.server import create_app
from marglot.store import open_store

# 1×1 透明 PNG（无外部依赖）
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def run_cli(capsys, argv: list[str]) -> tuple[int, str, str]:
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_briefs_dir_default_and_config_override(tmp_path):
    """默认落在 $XDG_DATA_HOME/marglot/briefs，仅通过主配置 [briefs] dir 覆盖（相对路径按配置文件目录解析）。"""
    xdg_data = Path(os.environ["XDG_DATA_HOME"])
    default_dir = (xdg_data / "marglot" / "briefs").resolve()
    assert briefs_dir() == default_dir

    # 用户配置目录的 config.toml / briefs.toml 不再生效
    user_cfg = Path(os.environ["XDG_CONFIG_HOME"]) / "marglot"
    user_cfg.mkdir(parents=True, exist_ok=True)
    (user_cfg / "config.toml").write_text('[briefs]\ndir = "/tmp/ignored-user-cfg"\n', encoding="utf-8")
    (user_cfg / "briefs.toml").write_text('dir = "/tmp/ignored-briefs-toml"\n', encoding="utf-8")
    assert briefs_dir() == default_dir

    # 主配置未设 [briefs] dir（即使有旧顶层键 briefs_dir）仍走默认
    cfg_dir = tmp_path / "proj"
    cfg_dir.mkdir()
    cfg_file = cfg_dir / "config.toml"
    cfg_file.write_text('briefs_dir = "ignored"\n', encoding="utf-8")
    assert briefs_dir(configmod.load(cfg_file)) == default_dir

    # 主配置 [briefs] dir 相对路径按配置文件所在目录解析
    cfg_file.write_text('[briefs]\ndir = "data/briefs"\n', encoding="utf-8")
    assert briefs_dir(configmod.load(cfg_file)) == (cfg_dir / "data" / "briefs").resolve()

    # 绝对路径直接生效
    abs_dir = tmp_path / "abs-briefs"
    cfg_file.write_text(f'[briefs]\ndir = "{abs_dir}"\n', encoding="utf-8")
    assert briefs_dir(configmod.load(cfg_file)) == abs_dir.resolve()


def test_store_set_update_delete_version_and_session_guard(tmp_path):
    """覆盖写必带 if-version、跨会话被拒、update 增量合并与 null 删除字段、自动填 updated。"""
    store = BriefsStore(tmp_path / "briefs-root")

    # 新建不能带 if-version
    with pytest.raises(BriefError, match="新建时不应传"):
        store.set("exp-01", {"title": "试验"}, session="sess-a", if_version=1)

    created = store.set(
        "exp-01",
        {
            "area": "example",
            "title": "夜间消融实验",
            "state": "running",
            "summary": "正在跑 3 组种子",
            "next": "汇总表 2",
            "eta": "06:00",
            "paths": ["runs/exp01/metrics.csv"],
            "order": 1,
            "detail": "第一段内容。",
        },
        session="sess-a",
    )
    assert created["version"] == 1
    assert created["id"] == "exp-01"
    assert created["session"] == "sess-a"
    assert created["updated"]

    # 覆盖已有条目不带 if-version 被拒，报错含当前版本
    with pytest.raises(BriefError, match="当前版本 1"):
        store.set("exp-01", {"title": "改写"}, session="sess-a")

    # 版本号不符被拒，报错含当前版本
    with pytest.raises(BriefError, match="当前版本 1"):
        store.set("exp-01", {"title": "改写"}, session="sess-a", if_version=99)

    # 跨会话改写被拒
    with pytest.raises(BriefError, match="无权修改") as exc_info:
        store.set("exp-01", {"title": "劫持"}, session="sess-b", if_version=1)
    assert exc_info.value.status == 403

    # update：仅合并给出的字段，null 删除可选字段，未给 updated 自动填当前时间
    updated = store.update(
        "exp-01",
        {"state": "waiting", "eta": None, "summary": "实验跑完，等决定是否加噪声项"},
        session="sess-a",
        if_version=1,
    )
    assert updated["version"] == 2
    assert updated["state"] == "waiting"
    assert updated["title"] == "夜间消融实验"
    assert updated["paths"] == ["runs/exp01/metrics.csv"]
    assert "eta" not in updated
    assert updated["updated"]

    # update 跨会话被拒、旧版本被拒、删除必填字段被拒
    with pytest.raises(BriefError, match="无权修改"):
        store.update("exp-01", {"state": "done"}, session="sess-b", if_version=2)
    with pytest.raises(BriefError, match="当前版本 2"):
        store.update("exp-01", {"state": "done"}, session="sess-a", if_version=1)
    with pytest.raises(BriefError, match="不能删除"):
        store.update("exp-01", {"state": None}, session="sess-a", if_version=2)

    # delete：跨会话被拒、旧版本被拒、正常删除
    with pytest.raises(BriefError, match="无权删除"):
        store.delete("exp-01", session="sess-b", if_version=2)
    with pytest.raises(BriefError, match="当前版本 2"):
        store.delete("exp-01", session="sess-a", if_version=1)
    res = store.delete("exp-01", session="sess-a", if_version=2)
    assert res == {"deleted": "exp-01", "version": 2}
    assert store.list() == []


def test_inbox_filters_session_and_tracks_reply_followup_accept(tmp_path):
    """inbox 只列本会话简报上的 open 批注与追问；回复后移出 inbox，追问后回到 inbox，接受后 closed。"""
    root = tmp_path / "briefs-root"
    briefs = BriefsStore(root)
    briefs.set("b-alpha", {"title": "Alpha 进度", "state": "waiting", "detail": "一段。"}, session="sess-a")
    briefs.set("b-beta", {"title": "Beta 进度", "state": "running", "detail": "二段。"}, session="sess-b")
    notes = open_briefs_store(root)

    n1 = notes.create(doc="b-alpha", para_id="p-11111111", quote="一段", text="这个指标怎么算的？")
    n2 = notes.create(doc="b-beta", para_id="p-22222222", text="别的会话的批注")
    # AI 发给人的批注（awaiting_human=True）不应出现在 AI 的 inbox
    notes.create(doc="b-alpha", para_id="p-11111111", text="请作者确认", author="claude")

    inbox_a = inbox_for_session(briefs, notes, "sess-a")
    assert inbox_a["total"] == 1
    assert len(inbox_a["briefs"]) == 1
    assert inbox_a["briefs"][0]["id"] == "b-alpha"
    assert inbox_a["briefs"][0]["notes"][0]["id"] == n1["id"]
    assert inbox_a["briefs"][0]["notes"][0]["kind"] == "note"

    inbox_b = inbox_for_session(briefs, notes, "sess-b")
    assert inbox_b["total"] == 1
    assert inbox_b["briefs"][0]["notes"][0]["id"] == n2["id"]

    # AI 回复 n1 后状态变为 replied，sess-a inbox 清空
    replied = notes.reply(n1["id"], "replied", "按 3 个种子均值计算", reply_by="sess-a")
    assert replied["status"] == "replied"
    assert inbox_for_session(briefs, notes, "sess-a")["total"] == 0

    # 用户追问（再改）：只列追问条目（不重复列已回复根），状态回到 open
    fu = notes.followup(n1["id"], "能把标准差也补上吗？")
    inbox_a2 = inbox_for_session(briefs, notes, "sess-a")
    assert inbox_a2["total"] == 1
    assert inbox_a2["briefs"][0]["notes"][0]["id"] == fu["id"]
    assert inbox_a2["briefs"][0]["notes"][0]["kind"] == "followup"
    assert inbox_a2["briefs"][0]["notes"][0]["parent_id"] == n1["id"]

    # AI 回复追问后，根与追问都回到 replied，inbox 再次清空
    notes.reply(fu["id"], "replied", "已补充标准差列", reply_by="sess-a")
    assert inbox_for_session(briefs, notes, "sess-a")["total"] == 0
    assert {item["status"] for item in notes.thread(n1["id"])} == {"replied"}

    # 用户接受：整串 closed
    notes.accept(n1["id"])
    assert {item["status"] for item in notes.thread(n1["id"])} == {"closed"}


def test_markdown_paragraph_id_stability_and_duplicates():
    """改写某一段时其他段落、标题、列表、表格、代码块编号不变；重名块追加 -2。"""
    md_v1 = "\n\n".join([
        "## 实验结论",
        "第一段：基线误差为 0.12。",
        "第二段：需要改写的草稿段落。",
        "- 条目甲\n- 条目乙",
        "| 模型 | RMSE |\n|---|---:|\n| Model A | 0.08 |",
        "```python\nprint('ok')\n```",
        "第一段：基线误差为 0.12。",
    ])
    rows_v1 = parse_markdown_rows(md_v1)
    ids_v1 = [r["id"] for r in rows_v1]
    assert len(ids_v1) == 7
    assert len(set(ids_v1)) == 7  # 全部唯一
    assert ids_v1[6] == f"{ids_v1[1]}-2"  # 重名段落加序号

    # 改写第二段并新增一段在开头，检查其余所有块编号保持完全一致
    md_v2 = "\n\n".join([
        "新增的导语段落。",
        "## 实验结论",
        "第一段：基线误差为 0.12。",
        "第二段：已经按要求重写完成。",
        "- 条目甲\n- 条目乙",
        "| 模型 | RMSE |\n|---|---:|\n| Model A | 0.08 |",
        "```python\nprint('ok')\n```",
        "第一段：基线误差为 0.12。",
    ])
    rows_v2 = parse_markdown_rows(md_v2)
    ids_v2 = [r["id"] for r in rows_v2]
    assert ids_v2[1] == ids_v1[0]  # 标题不变
    assert ids_v2[2] == ids_v1[1]  # 第一段不变
    assert ids_v2[3] != ids_v1[2]  # 改写的第二段变化
    assert ids_v2[4] == ids_v1[3]  # 列表不变
    assert ids_v2[5] == ids_v1[4]  # 表格不变
    assert ids_v2[6] == ids_v1[5]  # 代码块不变
    assert ids_v2[7] == ids_v1[6]  # 第二个重名段仍为 -2


def test_markdown_rendering_security():
    """原始 HTML 按文本转义，拒绝外部/穿越图片、非 http(s) 与任意相对路径，仅放行 http(s)、合法 marglot: 链接与 assets 图片。"""
    md = "\n\n".join([
        '<script>alert("xss")</script>安全正文<img src="https://evil.example/p.png" onerror="alert(2)">',
        '<div onclick="evil()">带标签文本</div><!-- 隐藏注释 --><svg onload="alert(3)">bad</svg>',
        '外部图：![外图](https://evil.example/a.png) 穿越图：![坏](assets/../../etc/passwd.png) SVG图：![s](assets/a.svg)',
        '危险链接：[点我](javascript:alert(1)) [协议相对](//evil.example/x) [数据](data:text/html,hi) '
        '[相对](?paper=demo) [图片当链接](assets/plot-1234567890.png) [非法站内](marglot:bad/x)',
        '安全链接：[官网](https://example.com/a) 和 [论文段](marglot:paper/demo/main#intro-01) 和 [另一简报](marglot:brief/exp-01)',
        '![本地图](assets/plot-1234567890.png)',
        '```html\n<script>literal_code()</script>\n```',
    ])
    rows = parse_markdown_rows(md)
    full_html = "\n".join(r["cells"]["zh"]["html"] for r in rows)
    lower = full_html.lower()

    # 原始 HTML 标签一律转义，不产生可执行标签或事件属性
    assert "<script" not in lower
    assert "<svg" not in lower
    assert "<div" not in lower
    assert "<!--" not in lower
    assert "&lt;script&gt;" in full_html
    assert "&lt;img " in full_html
    assert 'href="javascript:' not in lower
    assert 'href="//evil.example' not in lower
    assert 'href="data:' not in lower
    assert 'href="?paper=demo"' not in lower
    assert 'href="assets/' not in lower
    assert 'href="marglot:bad/' not in lower

    # 外部图、路径穿越图与非位图 assets 均不显示
    assert "evil.example/a.png" not in full_html
    assert "etc/passwd" not in full_html
    assert "a.svg" not in full_html
    assert full_html.count("<img ") == 1

    # 安全文本、安全链接、assets 图片与代码块里的转义文本都保留
    assert "安全正文" in full_html
    assert "带标签文本" in full_html
    assert 'href="https://example.com/a"' in full_html
    assert 'target="_blank"' in full_html
    assert 'data-marglot-kind="paper"' in full_html
    assert 'data-paper="demo"' in full_html
    assert 'data-para="intro-01"' in full_html
    assert 'data-marglot-kind="brief"' in full_html
    assert 'data-brief="exp-01"' in full_html
    assert 'src="api/briefs/assets/plot-1234567890.png"' in full_html
    assert "&lt;script&gt;literal_code()&lt;/script&gt;" in full_html


def test_marglot_link_parsing_and_broken_rendering(demo_cfg, tmp_path):
    """站内链接解析、格式化与服务端渲染校验（目标缺失渲染为失效样式带提示，不报错）。"""
    assert parse_marglot_link("marglot:paper/demo") == {"kind": "paper", "paper": "demo", "doc": "main", "para": None}
    assert parse_marglot_link("marglot:paper/demo/main#intro-01") == {
        "kind": "paper", "paper": "demo", "doc": "main", "para": "intro-01",
    }
    assert parse_marglot_link("marglot:note/demo/12") == {"kind": "note", "paper": "demo", "note": 12}
    assert parse_marglot_link("marglot:round/demo/3") == {"kind": "round", "paper": "demo", "round": 3}
    assert parse_marglot_link("marglot:brief/exp-01#p-12345678") == {
        "kind": "brief", "brief": "exp-01", "para": "p-12345678",
    }
    # 非法格式全部拒绝
    for bad in (
        "marglot:unknown/demo",
        "marglot:paper/demo/main/extra",
        "marglot:paper/../etc",
        "marglot:note/demo/0",
        "marglot:note/demo/abc",
        "marglot:round/demo/1#frag",
        "marglot:brief/bad id",
        "marglot://host/paper/demo",
        "javascript:alert(1)",
    ):
        assert parse_marglot_link(bad) is None

    assert format_marglot_link(paper="demo", doc="main", para="intro-01") == "marglot:paper/demo/main#intro-01"
    assert format_marglot_link(paper="demo", note=5) == "marglot:note/demo/5"
    assert format_marglot_link(paper="demo", round_num=2) == "marglot:round/demo/2"
    assert format_marglot_link(brief="b-2") == "marglot:brief/b-2"

    # 准备批注与目标简报，经服务端 /document 校验有效与失效链接
    state_root = tmp_path / "state"
    demo_store = open_store(demo_cfg.paper("demo"), state_root)
    note = demo_store.create(doc="main", para_id="intro-01", text="需要补充消融分析")

    bstore = BriefsStore(briefs_dir())
    bstore.set("b-target", {"title": "目标简报", "state": "running", "detail": "目标内容。"}, session="s1")
    bstore.set("b-links", {
        "title": "含站内链接简报",
        "state": "waiting",
        "detail": (
            f"有效：[引言段](marglot:paper/demo/main#intro-01)、"
            f"[批注](marglot:note/demo/{note['id']})、"
            f"[第1轮](marglot:round/demo/1)、"
            f"[另一简报](marglot:brief/b-target)。\n\n"
            "失效：[无论文](marglot:paper/no-such-paper/main#intro-01)、"
            "[无段落](marglot:paper/demo/main#no-such-para)、"
            "[无批注](marglot:note/demo/999)、"
            "[无轮次](marglot:round/demo/99)、"
            "[无简报](marglot:brief/no-such-brief)。"
        ),
    }, session="s1")

    app = create_app(demo_cfg, "demo", state_root)
    client = TestClient(app, base_url="http://127.0.0.1:8790")
    resp = client.get("/api/papers/_briefs/document", params={"doc": "b-links"})
    assert resp.status_code == 200
    rows = resp.json()["rows"]
    ok_html = rows[0]["cells"]["zh"]["html"]
    broken_html = rows[1]["cells"]["zh"]["html"]

    assert 'data-marglot-kind="paper"' in ok_html and 'data-para="intro-01"' in ok_html
    assert 'data-marglot-kind="note"' in ok_html and 'data-doc="main"' in ok_html and f'data-note="{note["id"]}"' in ok_html
    assert 'data-marglot-kind="round"' in ok_html and 'data-round="1"' in ok_html
    assert 'data-marglot-kind="brief"' in ok_html and 'data-brief="b-target"' in ok_html
    assert "is-broken" not in ok_html

    # 所有 5 个失效链接都带失效样式、无 href、有失效原因提示
    assert broken_html.count("is-broken") == 5
    assert broken_html.count('aria-disabled="true"') == 5
    assert 'href="marglot:' not in broken_html
    assert "链接失效：" in broken_html
    assert "没有段落 no-such-para" in broken_html
    assert "没有批注 #999" in broken_html
    assert "没有第 99 轮批注" in broken_html
    assert "简报不存在：no-such-brief" in broken_html


def test_brief_link_cli_and_mcp(demo_cfg, tmp_path, capsys):
    """marglot brief link CLI 与 MCP 同步生成各类站内 Markdown 链接，目标不存在时报错。"""
    cfg_path = tmp_path / "config.toml"
    state_root = tmp_path / "state"
    demo_store = open_store(demo_cfg.paper("demo"), state_root)
    note = demo_store.create(doc="main", para_id="intro-01", text="批注内容")
    bstore = BriefsStore(briefs_dir())
    bstore.set("b-alpha", {"title": "消融进度", "state": "running", "detail": "一段。"}, session="s1")

    common = ["--config", str(cfg_path), "--state-dir", str(state_root)]

    code, out, err = run_cli(capsys, ["brief", "link", "--paper", "demo", "--para", "intro-01", *common])
    assert code == 0, err
    assert out.strip() == "[intro-01](marglot:paper/demo/main#intro-01)"

    code, out, err = run_cli(capsys, ["brief", "link", "--paper", "demo", "--para", "intro-01", "--label", "见引言", *common])
    assert code == 0, err
    assert out.strip() == "[见引言](marglot:paper/demo/main#intro-01)"

    code, out, err = run_cli(capsys, ["brief", "link", "--paper", "demo", "--note", str(note["id"]), *common])
    assert code == 0, err
    assert out.strip() == f"[批注 #{note['id']}](marglot:note/demo/{note['id']})"

    code, out, err = run_cli(capsys, ["brief", "link", "--paper", "demo", "--round", "1", *common])
    assert code == 0, err
    assert out.strip() == "[第 1 轮批注](marglot:round/demo/1)"

    code, out, err = run_cli(capsys, ["brief", "link", "--brief", "b-alpha", *common])
    assert code == 0, err
    assert out.strip() == "[消融进度](marglot:brief/b-alpha)"

    # 目标不存在时报错退出非 0
    code, _out, err = run_cli(capsys, ["brief", "link", "--paper", "demo", "--para", "missing-99", *common])
    assert code != 0 and "没有段落" in err

    # MCP 同步调用
    box = mcp.Toolbox(cfg_path, None, state_root)
    res = box.call("brief", {"action": "link", "paper": "demo", "para": "intro-01", "label": "引言首段"})
    assert not res["isError"], res
    payload = json.loads(res["content"][0]["text"])
    assert payload["url"] == "marglot:paper/demo/main#intro-01"
    assert payload["markdown"] == "[引言首段](marglot:paper/demo/main#intro-01)"


def test_import_board_first_repeat_conflict_and_dry_run(tmp_path, capsys):
    """旧看板只读导入：dry-run、首次导入与图片复制、重复导入未改动/更新、冲突跳过，绝不写旧看板目录。"""
    board_dir = tmp_path / "fake-board"
    tasks_dir = board_dir / "tasks"
    assets_dir = board_dir / "assets"
    (assets_dir / "sub").mkdir(parents=True)
    tasks_dir.mkdir(parents=True)

    fig_a = assets_dir / "loss.png"
    fig_a.write_bytes(TINY_PNG)
    fig_b = assets_dir / "sub" / "nested.png"
    fig_b.write_bytes(TINY_PNG + b"extra")

    t1 = tasks_dir / "task-01.json"
    t1.write_text(json.dumps({
        "id": "task-01",
        "session": "exp-a",
        "area": "example",
        "title": "实验任务一",
        "state": "waiting",
        "summary": "第一版摘要",
        "next": "等拍板",
        "paths": ["runs/t1.csv"],
        "order": 1,
        "updated": "2026-12-14T22:00:00+00:00",
        "detail": "## 结果\n\n见曲线：\n\n![loss](assets/loss.png)\n\n![nested](assets/sub/nested.png)",
        "legacy_extra": "ignored",
    }, ensure_ascii=False), encoding="utf-8")
    t2 = tasks_dir / "task-02.json"
    t2.write_text(json.dumps({
        "id": "task-02",
        "session": "exp-b",
        "title": "实验任务二",
        "state": "running",
        "summary": "进行中",
        "updated": "2026-12-14T22:10:00+00:00",
        "detail": "原始说明。",
    }, ensure_ascii=False), encoding="utf-8")
    t3 = tasks_dir / "task-local.json"
    t3.write_text(json.dumps({
        "id": "task-local",
        "session": "exp-c",
        "title": "同名条目",
        "state": "paused",
        "updated": "2026-12-14T22:20:00+00:00",
    }, ensure_ascii=False), encoding="utf-8")

    def snapshot_tree(root: Path) -> dict[str, bytes]:
        return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

    board_snap_before = snapshot_tree(board_dir)
    cfg_path = tmp_path / "config.toml"
    briefs_root = tmp_path / "briefs-out"
    cfg_path.write_text(f'[briefs]\ndir = "{briefs_root}"\n', encoding="utf-8")

    # 1. --dry-run 不创建目录也不写任何文件
    code, out, err = run_cli(capsys, [
        "brief", "import-board", str(board_dir), "--dry-run", "--json", "--config", str(cfg_path),
    ])
    assert code == 0, err
    dry = json.loads(out)
    assert dry["dry_run"] is True
    assert dry["counts"]["create"] == 3
    assert "loss.png" in dry["assets_copied"]
    assert not briefs_root.exists()

    # 先在简报库创建一个非导入的同名条目 task-local
    store = BriefsStore(briefs_root)
    store.set("task-local", {"title": "简报库原生条目", "state": "running"}, session="native")

    # 2. 首次正式导入
    code, out, err = run_cli(capsys, [
        "brief", "import-board", str(board_dir), "--json", "--config", str(cfg_path),
    ])
    assert code == 0, err
    first = json.loads(out)
    assert first["counts"] == {"create": 2, "update": 0, "unchanged": 0, "skip": 1, "error": 0}
    rec1 = store.get("task-01")
    assert rec1["version"] == 1
    assert rec1["session"] == "exp-a"
    assert rec1["area"] == "example"
    assert rec1["paths"] == ["runs/t1.csv"]
    assert rec1["source"]["kind"] == "board"
    assert rec1["source"]["file"] == "tasks/task-01.json"
    assert "![loss](assets/loss.png)" in rec1["detail"]
    # 图片都已复制到简报库 assets 并可解析、可渲染
    p1, _ = store.resolve_asset("loss.png")
    assert p1.read_bytes() == TINY_PNG
    rows1 = parse_markdown_rows(rec1["detail"])
    figs = [r for r in rows1 if r.get("kind") == "figure"]
    assert len(figs) == 2
    assert 'src="api/briefs/assets/loss.png"' in figs[0]["cells"]["zh"]["html"]
    # 原生同名条目未被覆盖
    assert store.get("task-local")["title"] == "简报库原生条目"
    # 旧看板未被修改
    assert snapshot_tree(board_dir) == board_snap_before

    # 3. 重复导入（无变化）→ 全部 unchanged / skip，版本不涨
    code, out, err = run_cli(capsys, [
        "brief", "import-board", str(board_dir), "--json", "--config", str(cfg_path),
    ])
    assert code == 0, err
    repeat_same = json.loads(out)
    assert repeat_same["counts"] == {"create": 0, "update": 0, "unchanged": 2, "skip": 1, "error": 0}
    assert store.get("task-01")["version"] == 1
    assert store.get("task-02")["version"] == 1

    # 4. 旧看板更新 task-01 与 task-02；同时在简报库里修改 task-02（制造冲突）
    store.update("task-02", {"summary": "用户在简报库改过"}, session="exp-b", if_version=1)
    t1_data = json.loads(t1.read_text(encoding="utf-8"))
    t1_data["summary"] = "旧看板更新后的摘要"
    t1.write_text(json.dumps(t1_data, ensure_ascii=False), encoding="utf-8")
    t2_data = json.loads(t2.read_text(encoding="utf-8"))
    t2_data["summary"] = "旧看板里的新摘要"
    t2.write_text(json.dumps(t2_data, ensure_ascii=False), encoding="utf-8")
    board_snap_after_edit = snapshot_tree(board_dir)

    # 先 dry-run 检查计划
    code, out, err = run_cli(capsys, [
        "brief", "import-board", str(board_dir), "--dry-run", "--json", "--config", str(cfg_path),
    ])
    assert code == 0, err
    dry2 = json.loads(out)
    assert dry2["counts"] == {"create": 0, "update": 1, "unchanged": 0, "skip": 2, "error": 0}
    assert store.get("task-01")["summary"] == "第一版摘要"

    # 正式二次导入：未改过的 task-01 按旧看板更新，改过的 task-02 与原生 task-local 跳过并报告
    code, out, err = run_cli(capsys, [
        "brief", "import-board", str(board_dir), "--config", str(cfg_path),
    ])
    assert code == 0, err
    assert "更新 1" in out and "冲突跳过 2" in out
    assert "已在简报库中修改" in out
    assert store.get("task-01")["summary"] == "旧看板更新后的摘要"
    assert store.get("task-01")["version"] == 2
    assert store.get("task-02")["summary"] == "用户在简报库改过"
    assert store.get("task-02")["version"] == 2
    assert snapshot_tree(board_dir) == board_snap_after_edit


def test_cli_and_mcp_brief_roundtrip(demo_cfg, tmp_path, capsys):
    """端到端 CLI 与 MCP：写简报、传图片、建批注、查 inbox、note show 下钻、reply 回复。"""
    cfg_path = tmp_path / "config.toml"
    png = tmp_path / "loss.png"
    png.write_bytes(TINY_PNG)

    # 1. CLI add-image
    code, out, err = run_cli(capsys, ["brief", "add-image", str(png), "--config", str(cfg_path)])
    assert code == 0, err
    md_ref = out.strip()
    assert md_ref.startswith("![loss](assets/loss-") and md_ref.endswith(".png)")

    # 2. CLI set & update
    payload_file = tmp_path / "brief.json"
    payload_file.write_text(json.dumps({
        "title": "训练收敛简报",
        "state": "waiting",
        "summary": "Loss 已收敛，等待决定是否提前停训",
        "next": "生成最终权重",
        "detail": f"## 曲线\n\n第一段结论。\n\n{md_ref}",
    }), encoding="utf-8")
    code, out, err = run_cli(capsys, [
        "brief", "set", "train-01", "--file", str(payload_file), "--session", "trainer", "--config", str(cfg_path),
    ])
    assert code == 0, err
    created = json.loads(out)
    assert created["version"] == 1

    # 3. 通过 HTTP API 读取简报文档与图片，并模拟用户创建批注
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    client = TestClient(app, base_url="http://127.0.0.1:8790")
    res = client.get("/api/briefs")
    assert res.status_code == 200
    assert res.json()["briefs"][0]["id"] == "train-01"

    doc = client.get("/api/papers/_briefs/document", params={"doc": "train-01"}).json()
    assert doc["header"]["brief"]["title"] == "训练收敛简报"
    para_row = next(r for r in doc["rows"] if r["type"] == "block" and r["kind"] == "para")
    fig_row = next(r for r in doc["rows"] if r["type"] == "block" and r["kind"] == "figure")
    asset_name = md_ref.split("assets/")[1][:-1]
    assert asset_name in fig_row["cells"]["zh"]["html"]

    img_res = client.get(f"/api/briefs/assets/{asset_name}")
    assert img_res.status_code == 200 and img_res.content == TINY_PNG
    assert client.get("/api/briefs/assets/..%2Fsecret.png").status_code in (400, 404)

    note_res = client.post(
        "/api/papers/_briefs/annotations",
        headers={"X-Paper-Review": "1"},
        json={"doc": "train-01", "para_id": para_row["id"], "quote": "第一段结论", "text": "验证集同步收敛了吗？"},
    )
    assert note_res.status_code == 200
    nid = note_res.json()["id"]

    # 4. CLI inbox → note show → reply
    code, out, err = run_cli(capsys, ["brief", "inbox", "--session", "trainer", "--json", "--config", str(cfg_path)])
    assert code == 0, err
    inbox = json.loads(out)
    assert inbox["total"] == 1
    assert inbox["briefs"][0]["notes"][0]["id"] == nid
    assert inbox["nextSteps"][0]["arguments"]["paper"] == BRIEFS_PAPER_ID

    code, out, err = run_cli(capsys, ["note", "show", "--paper", "_briefs", "--id", str(nid), "--config", str(cfg_path)])
    assert code == 0, err
    thread = json.loads(out)["thread"]
    assert thread[0]["quote"] == "第一段结论"

    code, out, err = run_cli(capsys, [
        "reply", "--paper", "_briefs", "--id", str(nid), "--status", "replied",
        "--reply", "验证集在第 80 轮同步收敛。", "--by", "trainer", "--config", str(cfg_path),
    ])
    assert code == 0, err
    assert json.loads(out)["status"] == "replied"

    # 5. MCP 工具箱：brief.list / brief.get / brief.update / brief.inbox / brief.delete
    box = mcp.Toolbox(cfg_path, None, tmp_path / "state")
    res_list = box.call("brief", {"action": "list", "session": "trainer"})
    assert not res_list["isError"], res_list
    assert json.loads(res_list["content"][0]["text"])["count"] == 1

    res_upd = box.call("brief", {
        "action": "update", "id": "train-01", "session": "trainer", "if_version": 1,
        "data": json.dumps({"state": "done", "next": None}),
    })
    assert not res_upd["isError"], res_upd
    upd_obj = json.loads(res_upd["content"][0]["text"])
    assert upd_obj["version"] == 2 and upd_obj["state"] == "done" and "next" not in upd_obj

    res_inbox = box.call("brief", {"action": "inbox", "session": "trainer"})
    assert not res_inbox["isError"], res_inbox
    assert json.loads(res_inbox["content"][0]["text"])["total"] == 0

    res_del = box.call("brief", {"action": "delete", "id": "train-01", "session": "trainer", "if_version": 2})
    assert not res_del["isError"], res_del
    assert json.loads(res_del["content"][0]["text"])["deleted"] == "train-01"


def test_render_brief_document_header_and_empty_detail():
    doc = render_brief_document(
        {"id": "empty-01", "session": "s1", "state": "paused", "title": "空正文", "version": 1},
        {"round": 1},
    )
    assert doc["document"]["monolingual"] == "zh"
    assert doc["header"]["brief"]["title"] == "空正文"
    assert doc["rows"] == []


def test_decisions_validation_and_waiting_warnings(demo_cfg, tmp_path, capsys):
    """校验 decisions 字段合法性、CLI/MCP 写入，以及 waiting 缺少 decisions/“要你定”时的非阻塞警告。"""
    store = BriefsStore(tmp_path / "briefs-root")
    valid_decisions = [
        {
            "id": "voice",
            "question": "实验节语态选哪种？",
            "options": [
                {"label": "第一人称 we", "detail": "更直接"},
                {"label": "被动语态", "detail": "更保守"},
            ],
            "recommend": "第一人称 we",
        },
        {
            "id": "ablations_1",
            "question": "需要保留哪些消融？",
            "type": "multi",
            "options": [
                {"label": "去门控"},
                {"label": "去多尺度"},
                {"label": "改学习率"},
            ],
            "recommend": ["去门控", "去多尺度"],
        },
        {
            "id": "extra-note",
            "question": "还有哪些投稿限制需要留意？",
            "type": "text",
        },
    ]
    rec = store.set("dec-ok", {"title": "决策测试", "state": "waiting", "decisions": valid_decisions}, session="s1")
    assert len(rec["decisions"]) == 3
    assert rec["decisions"][0]["type"] == "single"  # 默认 single

    # 各类非法 decisions 均拒绝
    bad_cases = [
        ("不是数组", "not-a-list", "必须是数组"),
        ("非法 id", [{"id": "Bad ID", "question": "q", "type": "text"}], "id 不合法"),
        ("重复 id", [{"id": "a", "question": "q1", "type": "text"}, {"id": "a", "question": "q2", "type": "text"}], "重复的 id"),
        ("空题目", [{"id": "a", "question": "  ", "type": "text"}], "question 必须是非空字符串"),
        ("非法 type", [{"id": "a", "question": "q", "type": "radio"}], "type 必须是"),
        ("单选少于2项", [{"id": "a", "question": "q", "type": "single", "options": [{"label": "A"}]}], "至少需要 2 个选项"),
        ("多选缺 options", [{"id": "a", "question": "q", "type": "multi"}], "至少需要 2 个选项"),
        ("重复选项 label", [{"id": "a", "question": "q", "options": [{"label": "A"}, {"label": "A"}]}], "重复的 label"),
        ("recommend 不在 options", [{"id": "a", "question": "q", "options": [{"label": "A"}, {"label": "B"}], "recommend": "C"}], "不在 options 中"),
        ("single 多个 recommend", [{"id": "a", "question": "q", "options": [{"label": "A"}, {"label": "B"}], "recommend": ["A", "B"]}], "最多 1 项"),
        ("text 带 recommend", [{"id": "a", "question": "q", "type": "text", "recommend": "A"}], "不在 options 中"),
        ("未知字段", [{"id": "a", "question": "q", "type": "text", "extra": 1}], "不支持的字段"),
    ]
    for _name, bad_dec, match in bad_cases:
        with pytest.raises(BriefError, match=match):
            store.set("dec-bad", {"title": "坏", "state": "waiting", "decisions": bad_dec}, session="s1")

    # waiting 警告：CLI set/update 不拒绝，但 stderr 与输出 JSON 带警告；有 decisions 或 detail 含“要你定”时不警告
    cfg_path = tmp_path / "config.toml"
    code, out, err = run_cli(capsys, [
        "brief", "set", "w-empty", "--data", json.dumps({"title": "无决策项", "state": "waiting", "detail": "普通说明"}),
        "--session", "s1", "--config", str(cfg_path),
    ])
    assert code == 0
    assert "警告：" in err and "要你定" in err
    out_obj = json.loads(out)
    assert out_obj["version"] == 1 and out_obj["warnings"]
    # 磁盘文件不存 warnings
    assert "warnings" not in BriefsStore(briefs_dir()).get("w-empty")

    # update 补上“要你定”后不再警告
    code, out, err = run_cli(capsys, [
        "brief", "update", "w-empty", "--data", json.dumps({"detail": "此处要你定方案"}),
        "--session", "s1", "--if-version", "1", "--config", str(cfg_path),
    ])
    assert code == 0 and err == ""
    assert "warnings" not in json.loads(out)

    # MCP 写入含 decisions 的 waiting 简报：成功且无警告
    box = mcp.Toolbox(cfg_path, None, tmp_path / "state")
    res = box.call("brief", {
        "action": "set", "id": "w-mcp", "session": "s1",
        "data": json.dumps({"title": "MCP 决策", "state": "waiting", "decisions": valid_decisions}),
    })
    assert not res["isError"], res
    assert len(res["content"]) == 1  # 无 stderr 警告
    mcp_rec = json.loads(res["content"][0]["text"])
    assert len(mcp_rec["decisions"]) == 3


def test_render_field_rows_decisions_and_inbox_flow(demo_cfg, tmp_path, capsys):
    """字段行与决策卡位于 detail 之前、内容指纹变化、作答/改选取代旧答复、inbox 区分决策与普通批注、note show 读全文。"""
    cfg_path = tmp_path / "config.toml"
    bstore = BriefsStore(briefs_dir())
    bstore.set("b-dec", {
        "title": "字段与决策完整测试",
        "state": "waiting",
        "summary": "现状一：初版摘要",
        "next": "下一步一：更新主表",
        "eta": "今晚 22:00",
        "paths": ["runs/a.csv", "scripts/eval.py"],
        "decisions": [
            {
                "id": "gate",
                "question": "采用哪种门控方案？",
                "type": "single",
                "options": [
                    {"label": "方案 A", "detail": "稳定"},
                    {"label": "方案 B", "detail": "更快"},
                ],
                "recommend": "方案 A",
            },
            {
                "id": "note",
                "question": "补充意见",
                "type": "text",
            },
        ],
        "detail": "## 详情\n\n正文第一段。",
    }, session="sess-dec")

    app = create_app(demo_cfg, "demo", tmp_path / "state")
    client = TestClient(app, base_url="http://127.0.0.1:8790")
    doc = client.get("/api/papers/_briefs/document", params={"doc": "b-dec"}).json()
    rows = doc["rows"]

    # 顺序：4 个字段行 → 2 个决策卡 → 标题 → 正文段
    assert [r["id"] for r in rows[:6]] == [
        "field-summary", "field-next", "field-eta", "field-paths", "dec-gate", "dec-note",
    ]
    assert [r["kind"] for r in rows[:4]] == ["field"] * 4
    assert [r["field_label"] for r in rows[:4]] == ["现状", "下一步", "预计", "路径"]
    assert [r["kind"] for r in rows[4:6]] == ["decision", "decision"]
    assert rows[6]["type"] == "heading" and rows[7]["kind"] == "para"

    # 字段行与决策卡支持站内链接校验
    code, out, err = run_cli(capsys, ["brief", "link", "--brief", "b-dec", "--para", "field-summary", "--config", str(cfg_path)])
    assert code == 0, err
    assert "marglot:brief/b-dec#field-summary" in out
    code, out, err = run_cli(capsys, ["brief", "link", "--brief", "b-dec", "--para", "dec-gate", "--config", str(cfg_path)])
    assert code == 0, err
    assert "marglot:brief/b-dec#dec-gate" in out

    # 提交 1 条字段批注 + 1 条决策答复（方案 A）
    hdr = {"X-Paper-Review": "1"}
    r_field = client.post("/api/papers/_briefs/annotations", headers=hdr, json={
        "doc": "b-dec", "para_id": "field-summary", "quote": "初版摘要",
        "text": "请写明样本量", "shas": {"zh": rows[0]["cells"]["zh"]["sha"]},
    })
    assert r_field.status_code == 200
    field_nid = r_field.json()["id"]

    r_dec1 = client.post("/api/papers/_briefs/annotations", headers=hdr, json={
        "doc": "b-dec", "para_id": "dec-gate", "kind": "decision",
        "meta": {"decision_id": "gate", "question": "采用哪种门控方案？", "choices": ["方案 A"], "comment": "先求稳"},
        "text": "选择：方案 A\n补充：先求稳", "shas": {"zh": rows[4]["cells"]["zh"]["sha"]},
    })
    assert r_dec1.status_code == 200
    dec1_id = r_dec1.json()["id"]

    # 改选为方案 B：新答复取代旧答复，旧答复 closed 且带 superseded_by
    r_dec2 = client.post("/api/papers/_briefs/annotations", headers=hdr, json={
        "doc": "b-dec", "para_id": "dec-gate", "kind": "decision",
        "meta": {"decision_id": "gate", "question": "采用哪种门控方案？", "choices": ["方案 B"], "comment": "改选更快"},
        "text": "选择：方案 B\n补充：改选更快", "shas": {"zh": rows[4]["cells"]["zh"]["sha"]},
    })
    assert r_dec2.status_code == 200
    dec2_id = r_dec2.json()["id"]
    assert dec2_id != dec1_id

    note_store = open_briefs_store(briefs_dir())
    old_dec = note_store.get(dec1_id)
    assert old_dec["status"] == "closed"
    assert old_dec["meta"]["superseded_by"] == dec2_id

    # 短时间内再改回方案 A，不应误去重回到已关闭的 dec1
    r_dec3 = client.post("/api/papers/_briefs/annotations", headers=hdr, json={
        "doc": "b-dec", "para_id": "dec-gate", "kind": "decision",
        "meta": {"decision_id": "gate", "question": "采用哪种门控方案？", "choices": ["方案 A"], "comment": "先求稳"},
        "text": "选择：方案 A\n补充：先求稳", "shas": {"zh": rows[4]["cells"]["zh"]["sha"]},
    })
    assert r_dec3.status_code == 200
    dec3_id = r_dec3.json()["id"]
    assert dec3_id > dec2_id
    assert note_store.get(dec2_id)["meta"]["superseded_by"] == dec3_id

    # inbox --json 列出 2 条（1 条字段普通批注 + 1 条最新决策答复），区分 kind 且含题目与选项
    code, out, err = run_cli(capsys, ["brief", "inbox", "--session", "sess-dec", "--json", "--config", str(cfg_path)])
    assert code == 0, err
    inbox = json.loads(out)
    assert inbox["total"] == 2
    by_id = {n["id"]: n for n in inbox["briefs"][0]["notes"]}
    assert by_id[field_nid]["kind"] == "note"
    assert by_id[dec3_id]["kind"] == "decision"
    assert by_id[dec3_id]["decision_id"] == "gate"
    assert by_id[dec3_id]["question"] == "采用哪种门控方案？"
    assert by_id[dec3_id]["choices"] == ["方案 A"]
    assert by_id[dec3_id]["comment"] == "先求稳"

    # inbox 文本输出包含 [决策]、题目与选项
    code, out, err = run_cli(capsys, ["brief", "inbox", "--session", "sess-dec", "--config", str(cfg_path)])
    assert code == 0, err
    assert "[决策]" in out and "采用哪种门控方案？" in out and "方案 A" in out

    # note show 能看决策答复全文
    code, out, err = run_cli(capsys, ["note", "show", "--paper", "_briefs", "--id", str(dec3_id), "--config", str(cfg_path)])
    assert code == 0, err
    thread = json.loads(out)["thread"]
    assert thread[0]["kind"] == "decision"
    assert thread[0]["meta"]["choices"] == ["方案 A"]

    # 回复决策答复后移出 inbox，且不自动改简报 state
    code, _out, err = run_cli(capsys, [
        "reply", "--paper", "_briefs", "--id", str(dec3_id), "--status", "replied",
        "--reply", "收到，已按方案 A 推进。", "--by", "sess-dec", "--config", str(cfg_path),
    ])
    assert code == 0, err
    assert bstore.get("b-dec")["state"] == "waiting"
    assert inbox_for_session(bstore, note_store, "sess-dec")["total"] == 1

    # 改 summary 与题目后，行 id 不变而 sha 变化（旧批注与旧答复据此触发“段落已改 / 题目已改”）
    old_sum_sha = rows[0]["cells"]["zh"]["sha"]
    old_dec_sha = rows[4]["cells"]["zh"]["sha"]
    bstore.update("b-dec", {
        "summary": "现状二：补充了样本量 N=120",
        "decisions": [
            {
                "id": "gate",
                "question": "采用哪种门控方案（含新基线）？",
                "type": "single",
                "options": [{"label": "方案 A"}, {"label": "方案 B"}, {"label": "方案 C"}],
            },
        ],
    }, session="sess-dec", if_version=1)
    doc2 = client.get("/api/papers/_briefs/document", params={"doc": "b-dec"}).json()
    sum_row2 = next(r for r in doc2["rows"] if r["id"] == "field-summary")
    dec_row2 = next(r for r in doc2["rows"] if r["id"] == "dec-gate")
    assert sum_row2["cells"]["zh"]["sha"] != old_sum_sha
    assert dec_row2["cells"]["zh"]["sha"] != old_dec_sha
