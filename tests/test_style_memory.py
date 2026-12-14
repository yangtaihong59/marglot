# SPDX-License-Identifier: MPL-2.0

"""两层文件、来源与三种提醒。"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from marglot import cli, mcp, store
from marglot.ext.style_memory import memory, sources
from marglot.server import create_app


@pytest.fixture
def sample(demo_cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    demo_cfg.path.write_text(demo_cfg.path.read_text() + '\n[plugins]\nenable=["style-memory"]\n')
    paper = demo_cfg.paper("demo")
    root = tmp_path / "state"
    db = store.open_store(paper, root)
    for number in range(1, 4):
        db.create(para_id="intro-01", text=f"基线和差值 {number}")
        db.reply(number, "replied", "已补")
    db.submit_round()
    return paper, root, db


def add(rev=0, **kw):
    return dict(dict(scope="paper", action="add", rev=rev, text=f"写明基线 {rev}", sources=[1], by="M"), **kw)


def test_paths_layers_promotion(sample, tmp_path):
    p, root, db = sample
    other = replace(p, dir=tmp_path / "other" / p.name)
    other.dir.mkdir(parents=True)
    files = memory.paths(p, None)
    assert not memory.render(p, None)
    assert files["paper"] == p.dir / "writing-style.yaml"
    assert files["global"] == tmp_path / "xdg/marglot/writing-style.yaml"
    assert not files["global"].parent.exists()
    assert memory.paths(p, root) == {"paper": root / "demo/writing-style.yaml", "global": root / "global-writing-style.yaml"}
    assert not memory.render(p, root / "empty") and not (root / "empty").exists()
    memory.apply(p, None, db, add(sources=[1, 2, 3]))
    promote = dict(action="promote", id=1, rev=1)
    memory.apply(p, None, db, promote)
    before = [f.read_bytes() for f in files.values()]
    with pytest.raises(ValueError, match="相同"):
        memory.apply(p, None, db, promote)
    assert before == [f.read_bytes() for f in files.values()]
    assert str(p.dir) not in before[0].decode()
    assert memory.layers(other, None)["global"]["items"][0]["sources"][0] == {"paper": str(p.dir), "id": 1}
    assert "论文 20" not in memory.render(other, None)
    assert memory.render(p, None).count("写明基线") == 1
    assert not memory.render(p, root)
    memory.apply(p, None, db, dict(action="edit", scope="paper", id=1, text="先写差值", rev=1, by="M"))
    text = memory.render(p, None)
    assert text.index("先写差值") < text.index("写明基线")
    assert "先写差值" not in memory.render(other, None)


@pytest.mark.parametrize("scope", ["paper", "global"])
def test_limits(sample, scope):
    p, root, db = sample
    path = memory.paths(p, root)[scope]
    for fields in [dict(text=s) for s in (" ", "a\n", "a\tb", "a\u2028b", "a"*201)] + [
            dict(sources=ids) for ids in ([], [1, 1], [1, 2, 3, 1], [999])]:
        with pytest.raises(ValueError):
            memory.apply(p, root, db, add(scope=scope, over_limit=True, **fields))
        assert not path.exists()
    for i in range(8):
        memory.apply(p, root, db, add(i, scope=scope, text=" 🌊" + "🌊"*58 + str(i) + " "))
    assert len(memory.load(path, scope)["items"][0]["text"]) == 60
    with pytest.raises(ValueError, match="合并"):
        memory.apply(p, root, db, add(8, scope=scope))
    for i in range(8, 30):
        result = memory.apply(p, root, db, add(i, scope=scope, over_limit=True, text="🌊"*198+str(i)))
        assert "合并" in result["warning"]
    before = path.read_bytes()
    with pytest.raises(ValueError, match="第 31 条"):
        memory.apply(p, root, db, add(30, scope=scope, over_limit=True))
    if scope == "global":
        memory.apply(p, root, db, add())
        with pytest.raises(ValueError, match="第 31 条"):
            memory.apply(p, root, db, dict(action="promote", id=1, rev=1, over_limit=True))
    assert before == path.read_bytes()
    data = yaml.safe_load(before)
    data["items"][0]["text"] = "字"*201
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match=f"{memory.LABELS[scope]}第 1 条 201/200"):
        memory.render(p, root, initial=True)


def test_concurrency_locks_and_missing_source(sample):
    p, root, db = sample

    def first_write(_):
        try:
            return memory.apply(p, root, db, add())["rev"]
        except store.StoreError as exc:
            return exc.status

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(first_write, range(2))) == [1, 409]
    memory.apply(p, root, db, add(1))
    memory.apply(p, root, db, add(2))
    args = dict(scope="paper", id=2, rev=3)
    memory.apply(p, root, db, dict(args, action="lock"))
    for act in ("edit", "move", "promote", "unlock", "delete"):
        with pytest.raises(ValueError, match="锁定"):
            memory.apply(p, root, db, dict(args, rev=4, action=act, text="伪造", by="作者"))
    with pytest.raises(ValueError, match="跨越"):
        memory.apply(p, root, db, dict(args, rev=4, id=1, action="move", to=3))
    memory.apply(p, root, db, dict(args, rev=4, action="promote"), author=True)
    assert memory.layers(p, root)["global"]["items"][0]["locked"]
    with pytest.raises(ValueError, match="不存在"):
        memory.apply(p, root, store.Store(root / "new.sqlite", "demo"), dict(args, action="promote", id=3, rev=4))
    assert memory.layers(p, root)["global"]["rev"] == 1


def test_source_classification(tmp_path):
    db = store.Store(tmp_path / "tmp.sqlite", "demo")
    db.create(para_id="x", text="问题")
    db.reply(1, "replied", "未改", declined=True)
    db.create(para_id="y", text="直接关闭")
    db.accept(2)
    db.create(para_id="z", text="待确认", author="M")
    db.submit_round()
    db.followup(1, "再改")
    db.followup(3, "作者追问")
    assert sources.show(db, 1)["revised"] and not sources.show(db, 1)["closed"]
    db.reply(4, "replied", "已改")
    db.reply(5, "replied", "已核对")
    with pytest.raises(ValueError):
        sources.show(db, 4)
    db.submit_round()
    db.accept(1)
    rows = list(sources.classify(db.list(), sources.submitted_rounds(db)))
    assert sorted(n["id"] for n in rows) == [1, 4, 5]
    assert sources.index_rounds(rows)[1] == dict(round=1, count=1, closed=1, revised=1, declined=1)
    child = sources.show(db, 4)
    assert child["closed"] and not child["revised"] and not child["declined"]


def test_http_and_disable(sample, demo_cfg):
    p, root, db = sample
    url = "/api/papers/demo/style"
    off = TestClient(create_app(demo_cfg, "demo", root, plugin_table={"disable": ["style-memory"]}), base_url="http://127.0.0.1")
    assert off.get(url).status_code == 404 and "style-memory.js" not in off.get("/").text
    app = create_app(demo_cfg, "demo", root)
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.post(url, json=add()).status_code == 403
    client.headers.update({"X-Paper-Review": "1"})
    assert client.post(url, json=add(sources=[55])).status_code == 404
    assert client.post(url, json=add(text="字"*61)).status_code == 422
    assert client.post(url, json=add(text="字"*61, over_limit=True)).json()["warning"]
    assert client.post(url, json=add()).status_code == 409
    assert client.get(url).json()["paper"]["items"][0]["locked"]
    assert client.get(url + "/sources").json()["rounds"][0]["count"] == 3
    assert client.get(url + "/sources?round=latest&para=intro-01&limit=2").json()["matched"] == 3
    assert client.get(url + "/sources?id=1&round=2").status_code == 422
    assert client.get(url + "/sources?id=1").json()["reply"] == "已补"
    assert "reply" not in client.get(url + "/sources?round=latest").json()["items"][0]
    assert client.get(url + "/sources?round=latest&full=true").json()["items"][0]["reply"] == "已补"
    demo_cfg.path.write_text(demo_cfg.path.read_text().replace('["style-memory"]', '[]'))
    box = mcp.Toolbox(demo_cfg.path, state_dir=root, paper=p.id)
    assert "style" not in box.groups and memory.RULES not in box.instructions()


def test_replay(sample, demo_cfg):
    p, root, db = sample
    box = mcp.Toolbox(demo_cfg.path, state_dir=root)
    assert "unlock" not in box.groups["style"]
    assert box.help("style", "add")["parameters"]["properties"]["sources"]["items"]["type"] == "integer"

    def call(step):
        result = box.call(**step)
        assert not result["isError"], result
        return json.loads(result["content"][0]["text"])

    first = call(dict(name="style", arguments=dict(action="sources", paper=p.id, doc="main", para="intro-01")))
    page = call(first["nextSteps"][0])
    assert page["matched"] == 3 and call(page["nextSteps"][0])["reply"] == "已补"
    step = dict(name="style", arguments=dict(action="sources", round="1", paper=p.id, limit=2))
    query = call(step)
    more = query["nextSteps"][1]
    assert more["arguments"]["offset"] == 2 and more["arguments"]["state_dir"] == str(root)
    assert len(call(more)["nextSteps"]) == 1
    result = call(dict(name="style", arguments=add(paper=p.id, sources=[1, 2])))
    item = call(result["nextSteps"][0])
    assert item["item"]["sources"] == [1, 2]
    assert call(item["nextSteps"][0])["id"] == 1
    assert box.call("style", add(paper=p.id))["isError"]


def test_reminders(sample, demo_cfg, capsys):
    p, root, db = sample
    common = ["--config", str(demo_cfg.path), "--paper", p.id, "--state-dir", str(root)]
    box = mcp.Toolbox(demo_cfg.path, state_dir=root, paper=p.id)
    assert memory.RULES not in box.instructions()
    for i in range(6):
        memory.apply(p, root, db, add(i))
        memory.apply(p, root, db, add(i, scope="global", text=f"全局习惯 {i}"))
    text = box.instructions()
    assert "全局习惯 1" in text and "全局习惯 2" not in text and "还有 4 条" in text
    unselected = mcp.Toolbox(demo_cfg.path, state_dir=root).instructions()
    assert "全局习惯 5" in unselected and "写明基线" not in unselected

    def invoke(*command):
        assert cli.main([*command, *common]) == 0
        return capsys.readouterr().out

    assert memory.RULES not in invoke("note", "list")
    export = ["export", "--status", "open", "--no-locations"]
    receipt = json.loads(invoke(*export))
    assert receipt["writingStyle"] == json.loads(invoke("style", "show"))["writingStyle"]
    assert "全局习惯 5" in receipt["writingStyle"]
    for key in ("markdown", "json"):
        assert memory.RULES not in Path(receipt[key]).read_text()
    for flags in (["--round", "all"], ["--round", "current"], ["--doc", "main"],
                  ["--include-ai-notes"], ["--print", "json"], ["--print", "md"], ["--status", "all"]):
        assert memory.RULES.splitlines()[0] not in invoke(*export, *flags)
    rebuilt = json.loads(invoke("rebuild", "--json"))
    assert "writingStyle" not in rebuilt and rebuilt["nextSteps"][0]["arguments"]["action"] == "show"


def test_export_hard_limit_and_receipts(sample, demo_cfg, capsys):
    p, root, db = sample
    for scope, path in memory.paths(p, root).items():
        refs = [1] if scope == "paper" else [{"paper": str(p.dir), "id": 1}]
        items = [dict(id=i, text=scope[0] + str(i).zfill(2) + "🌊"*197, sources=refs, by="M", locked=True)
                 for i in range(1, 31)]
        memory.save(path, scope, 30, items, True)
    flags = ["--config", str(demo_cfg.path), "--state-dir", str(root), "--paper", p.id]
    assert cli.main(["export", "--status", "open", "--no-locations", *flags]) == 3
    out = capsys.readouterr()
    assert not out.out and ".json" in out.err and ".md" in out.err and "勿重新导出" in out.err
    assert cli.main(["style", "show", *flags]) == 3
    refused = capsys.readouterr()
    assert not refused.out and "32768" in refused.err
    assert memory.render(p, root).count("🌊"*197) == 60
    assert cli.main(["style", "show", "--scope", "paper", "--id", "1", *flags]) == 0
    assert json.loads(capsys.readouterr().out)["item"]["text"] == "p01" + "🌊"*197
    path.write_text(path.read_text().replace("rev: 30", "rev: null"))
    box = mcp.Toolbox(demo_cfg.path, state_dir=root, paper=p.id)
    assert "全局" in mcp.handle(box, {"method": "initialize", "id": 1})["error"]["message"]


def test_export_bytes_unchanged(sample, demo_cfg, capsys, monkeypatch):
    from datetime import datetime
    from hashlib import sha256

    from marglot.ext.export_md import exporting

    class FixedTime(datetime):
        @classmethod
        def now(cls, tz):
            return cls(2026, 12, 13, tzinfo=tz)

    monkeypatch.setattr(exporting, "datetime", FixedTime)
    p, root, db = sample
    memory.apply(p, root, db, add())
    db.create(para_id="intro-02", text="核对单位")
    db.submit_round()
    command = ["export", "--config", str(demo_cfg.path), "--state-dir", str(root), "--paper", p.id,
               "--no-locations", "--status", "open"]

    def read(*flags):
        assert cli.main([*command, *flags]) == 0
        return capsys.readouterr().out

    def snapshots(enabled):
        receipt = json.loads(read())
        assert receipt["count"] == 1 and ("writingStyle" in receipt) == enabled
        return [sha256(Path(receipt[key]).read_bytes()).hexdigest() for key in ("json", "markdown")] + [
            read("--print", fmt) for fmt in ("json", "md")]

    with_style = snapshots(True)
    demo_cfg.path.write_text(demo_cfg.path.read_text().replace('["style-memory"]', '[]'))
    assert snapshots(False) == with_style


def test_single_paper_and_without_export(sample, demo_cfg):
    p, root, db = sample
    memory.apply(p, root, db, add())
    memory.apply(p, root, db, add(scope="global", text="全局写法"))
    cfg = demo_cfg.path
    cfg.write_text("discover=false\n" + cfg.read_text() + 'disable=["export-md","rail","skeleton"]\n')
    unselected = mcp.Toolbox(cfg, state_dir=root)
    assert "export" not in unselected.groups["note"]
    assert "全局写法" in unselected.instructions() and "写明基线" not in unselected.instructions()
    selected = mcp.Toolbox(cfg, state_dir=root, paper="demo")
    assert "写明基线" in selected.instructions()
    result = selected.call("style", dict(paper="demo", action="show"))
    assert not result["isError"] and "写明基线" in result["content"][0]["text"]


def test_soft_limit_cli(sample, demo_cfg, capsys):
    p, root, db = sample
    cmd = ["style", "add", "--config", str(demo_cfg.path), "--state-dir", str(root), "--paper", p.id,
           "--scope", "paper", "--text", "字"*61, "--by", "M", "--rev", "0", "--source", "1"]
    assert cli.main(cmd) == 2
    failed = capsys.readouterr()
    assert not failed.out and memory.ADVICE in failed.err
    assert cli.main([*cmd, "--over-limit"]) == 0
    assert json.loads(capsys.readouterr().out)["warning"] == memory.ADVICE
