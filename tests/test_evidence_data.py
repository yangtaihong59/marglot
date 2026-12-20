"""只用虚构小稿、隔离的数据根与签名日志。"""

import io
import json
from contextlib import redirect_stdout

import pytest
from fastapi.testclient import TestClient

from marglot import cli, gitinfo
from marglot.ext.evidence import evidence as ev
from marglot.ext.evidence.bindings import Bindings
from marglot.ext.evidence.data import Graph
from marglot.server import create_app


def sample(cfg, root, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root))
    paper = cfg.paper("demo")
    manuscript = paper.manuscript
    src = manuscript / "zh/sections/intro.tex"
    src.write_text(r"""%%¶ intro-00
\section{引言}
%%¶ intro-01
三档在 28 个单元上胜出 16--18 次，复核 \devnum{16} 次。
%%¶ intro-03
\begin{table}[!t]
\caption{胜平负}\label{tab:wins}
\begin{tabular}{lcc}
\toprule
模型 & 胜数 & 胜平负 \\
\midrule
甲 & \TD{wins}{r1} & 16/4/8 \\
乙 & 17 & 17/4/7 \\
\bottomrule
\end{tabular}
\end{table}
""")
    tables = manuscript / "shared/tables"
    tables.mkdir(parents=True, exist_ok=True)
    (tables / "wins.tex").write_text(r"\TDdef{wins}{r1}{16}")
    data = root / "results"
    data.mkdir()
    (root / "marglot").mkdir(exist_ok=True)
    roots = root / "marglot/roots.toml"
    roots.write_text(f'[demo]\nexp="{data}"\ncode="{cfg.repo}"\n')
    config = root / "config.toml"
    config.write_text(config.read_text() + '\n[plugins]\nenable=["evidence","evidence-ui"]\n')
    store = ev.EvidenceStore(paper.dir, paper_id="demo")

    def call(action, *args, spec=None, code=0):
        if spec is not None:
            f = root / "spec.json"
            f.write_text(json.dumps(spec))
            args = [*args, "--file", str(f)]
        with redirect_stdout(io.StringIO()) as output:
            assert (
                cli.main(
                    [
                        "evidence",
                        action,
                        "--paper",
                        "demo",
                        "--config",
                        str(config),
                        "--state-dir",
                        str(root / "state"),
                        *args,
                    ]
                )
                == code
            )
        return json.loads(output.getvalue()) if output.getvalue() and action.startswith("data-") else None

    for name, size, win in [("batchA", 22, 15), ("batchB", 6, 1)]:
        f = data / (name + ".csv")
        wins_b = win + (name == "batchA")
        f.write_text(
            "cell,A,B,C\n"
            + "".join(f"{name}{i},{int(i < win)},{int(i < wins_b)},{int(i < win + 1)}\n" for i in range(size))
        )
        call("data-put", "--write", spec=dict(id=name, kind="file", root="exp", rel=f.name, sha256=ev.file_sha256(f)))
    for col, val in zip("ABC", ("16", "17", "18")):
        call(
            "data-put",
            "--write",
            spec=dict(
                id="wins" + col,
                kind="value",
                inputs=[{"ref": "batchA", "rows": 22}, {"ref": "batchB", "rows": 6}],
                op="count_eq",
                params=dict(column=col, equals="1", uniqueBy="cell"),
                value=val,
                metric="胜数",
                unit="次",
                scope={"stage": "formal"},
            ),
        )
    return src, roots, store, call


def bind_cell(call):
    cells = call("data-list", "--para", "intro-03")["items"]
    td = next(p for p in cells if p["kind"] == "td")
    assert (td["tdTable"], td["tdRow"], td["row"], td["column"]) == ("wins", "r1", "甲", "胜数")
    assert [x["display"] for x in cells if x["quote"] == "16/4/8"] == ["16", "4", "8"]
    return call("data-bind", "--write", spec={"bindings": [{"ref": "winsA", "position": td["id"]}]})


def test_two_files_and_three_tiers(demo_cfg, tmp_path, monkeypatch):
    src, roots, store, call = sample(demo_cfg, tmp_path, monkeypatch)
    table = bind_cell(call)
    assert call("data-check", "--id", "winsA")["counts"] == [15, 1]
    assert call("data-check", "--claim", table["claim"], "--write")["ok"]
    assert store.attestations()[-1]["verdict"] == "pass"
    positions = call("data-list", "--para", "intro-01")["items"]
    assert [(p["kind"], p["display"]) for p in positions] == [
        ("text", "28"),
        ("text", "16"),
        ("text", "18"),
        ("devnum", "16"),
    ]
    for op, val, pos in zip(["min", "max"], ["16", "18"], positions[1:3]):
        item = dict(
            id=op,
            kind="value",
            inputs=[{"ref": "wins" + k} for k in "ABC"],
            op=op,
            metric="胜数",
            unit="次",
            scope={"stage": "formal"},
            value=val,
        )
        assert not call("data-put", spec=item)["written"]
        assert not Graph(store).path(op).exists()
        assert call("data-put", "--write", spec=item)["actual"] == val
        result = call("data-bind", "--write", spec={"bindings": [{"ref": op, "position": pos["id"]}]})
        assert call("data-check", "--claim", result["claim"])["ok"]
    # 最小值、最大值和表格对同一上游的直接/间接引用，分布在两段。
    uses = call("data-show", "--id", "winsA", "--used-by")
    assert {x["para"] for x in uses["items"]} == {"intro-01", "intro-03"}
    assert uses["total"] == 3
    assert call("data-list", "--status", "bound")["counts"] == {"bound": 3}
    page = call("data-show", "--id", "min", "--limit", "1")
    assert page["inputs"]["total"] == 3 and page["nextSteps"][0]["arguments"]["offset"] == 1
    call("data-list", "--limit", "51", code=2)


def test_live_checks_author_conflict_move_and_revocation(demo_cfg, tmp_path, monkeypatch):
    src, roots, store, call = sample(demo_cfg, tmp_path, monkeypatch)
    bound = bind_cell(call)
    cid, h = bound["claim"], bound["hash"]
    call("sign", "--claim", cid, "--hash", h, "--model", "m", "--verdict", "support", "--reason", "checked")
    url = "/api/papers/demo/evidence"
    app = create_app(demo_cfg, "demo", tmp_path / "web", plugin_table={"enable": ["evidence"]})
    with TestClient(app, base_url="http://127.0.0.1") as client:

        def decide(verdict="confirm"):
            return client.post(
                f"{url}/{cid}/author", headers={"X-Paper-Review": "1"}, json={"verdict": verdict, "hash": h}
            ).status_code

        def status():
            return client.get(url).json()["claims"][0]["check"]["status"]

        assert decide() == 200 and status() == "verified"
        data = tmp_path / "results"
        moved = data.rename(tmp_path / "new")
        assert status() == "stale" and decide() == 409
        roots.write_text(roots.read_text().replace(str(data), str(moved)))
        assert status() == "verified"
        f = moved / "batchA.csv"
        original = f.read_bytes()
        f.write_bytes(original.replace(b"batchA0", b"batchX0"))
        assert decide() == 409 and status() == "stale"
        call("data-check", "--claim", cid, code=1)
        call("sign", "--claim", cid, "--hash", h, "--model", "m", "--verdict", "support", "--reason", "x", code=2)
        f.write_bytes(original)
        original = src.read_text()
        src.write_text(original.replace("胜数 & 胜平负", "胜平负 & 胜数"))
        assert decide() == 409 and status() == "stale"
        src.write_text(original)
        shared = demo_cfg.paper("demo").manuscript / "shared/tables/wins.tex"
        shared.write_text(shared.read_text().replace("{16}", "{17}"))
        assert decide() == 409 and status() == "stale"
        shared.write_text(shared.read_text().replace("{17}", "{16}"))
        assert status() == "verified"
        assert decide("revoke") == 200 and status() == "awaiting-author"
        assert [r["verdict"] for r in store.attestations()] == ["support", "confirm", "revoke"]


def test_commit_and_graph_guards(demo_cfg, tmp_path, monkeypatch):
    src, roots, store, call = sample(demo_cfg, tmp_path, monkeypatch)
    repo = demo_cfg.repo
    script = demo_cfg.paper("demo").manuscript / "zh/main.tex"
    step = dict(
        repo="code",
        script=script.relative_to(repo).as_posix(),
        commit=gitinfo.resolve(repo, "HEAD"),
        sha256=ev.file_sha256(script),
        argv=["build"],
    )
    manifest = tmp_path / "results/manifest.yaml"
    manifest.write_text("seed: 123")
    run = dict(
        id="run",
        kind="run",
        root="exp",
        dir=".",
        steps=[step],
        manifest={"rel": manifest.name, "sha256": ev.file_sha256(manifest)},
    )
    call("data-put", "--write", spec=run)
    call("data-put", "--write", spec={**run, "id": "bad-sha", "steps": [dict(step, sha256="a" * 64)]}, code=2)
    graph = Graph(store)
    source = graph.node("batchA")
    call("data-put", "--write", "--hash", graph.rev("batchA"), spec={**source, "producer": "run"})
    bound = bind_cell(call)
    check = call("data-check", "--claim", bound["claim"])
    assert check["ok"]
    manifest.write_text("seed: 124")
    assert "清单" in call("data-check", "--claim", bound["claim"], code=1)["reason"]
    manifest.write_text("seed: 123")
    path = graph.path("run")
    url = "/api/papers/demo/evidence"
    app = create_app(demo_cfg, "demo", tmp_path / "web", plugin_table={"enable": ["evidence"]})
    with TestClient(app, base_url="http://127.0.0.1") as client:

        def confirm():
            return client.post(
                f"{url}/{bound['claim']}/author",
                headers={"X-Paper-Review": "1"},
                json={"verdict": "confirm", "hash": bound["hash"]},
            ).status_code

        assert confirm() == 200
        path.write_text(path.read_text().replace(step["commit"], "f" * 40))
        assert confirm() == 409
        assert not call("data-check", "--claim", bound["claim"], code=1)["ok"]
    path.write_text(path.read_text().replace("f" * 40, step["commit"]))
    call("data-put", "--write", "--hash", Graph(store).rev("run"), spec={**run, "inputs": [{"ref": "winsA"}]}, code=2)
    for rel in ["../x", "/x", "link"]:
        if rel == "link":
            (tmp_path / "results/link").symlink_to(roots)
        call("data-put", "--write", spec={**source, "id": "bad", "rel": rel}, code=2)
    assert not graph.path("bad").exists()


def test_json_decimal_and_duplicate_binding(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "marglot").mkdir()
    (tmp_path / "marglot/roots.toml").write_text(f'[demo]\na="{tmp_path}"')
    f = tmp_path / "a.json"
    f.write_text('{"score":0.731}')
    store = ev.EvidenceStore(tmp_path / "demo")
    Graph(store).put(dict(id="src", kind="file", root="a", rel=f.name, sha256=ev.file_sha256(f)), None, True)
    item = dict(
        id="score",
        kind="value",
        metric="比例",
        unit="1",
        scope={"stage": "formal"},
        op="select",
        inputs=[{"ref": "src", "pointer": "/score"}],
        value="0.7311",
    )
    with pytest.raises(ev.EvidenceError, match="差值"):
        Graph(store).put(item, None, True)
    Graph(store).put(dict(item, atol="0.0001"), None, True)
    rows = [{"type": "block", "id": "p", "cells": {"zh": {"html": '比例为 <span class="devnum">73.1</span>%。'}}}]
    bindings = Bindings(store, rows, "main")
    (pos,) = bindings.scan("zh")
    spec = {"bindings": [{"ref": "score", "position": pos}]}
    store.save_claims([bindings.bind(spec, "zh")])
    with pytest.raises(ev.EvidenceError, match="已绑定"):
        bindings.bind(spec, "zh")


def test_preview_refresh_and_output_limit(demo_cfg, tmp_path, monkeypatch, capsys):
    _, _, store, call = sample(demo_cfg, tmp_path, monkeypatch)
    graph = Graph(store)
    node = graph.node("winsA")
    bound = bind_cell(call)
    changed = dict(node, scope={"stage": "preview"})
    call("data-put", "--write", "--hash", graph.rev("winsA"), spec=changed)
    assert call("data-list", "--status", "stale")["blocking"] == 1
    call("data-put", "--write", "--hash", graph.rev("winsA"), spec=node, code=2)
    pos = call("data-list", "--para", "intro-03", "--status", "stale")["items"][0]
    update = call(
        "data-bind",
        "--claim",
        bound["claim"],
        "--hash",
        bound["hash"],
        "--write",
        spec={"bindings": [{"position": pos["id"], "ref": "winsA"}]},
    )
    assert update["hash"] != bound["hash"]
    assert call("data-list", "--status", "preview")["blocking"] == 1
    assert call("data-check", "--claim", bound["claim"])["preview"]
    path = graph.path("winsA")
    path.write_text(json.dumps(dict(changed, notes="数" * 12000)))
    assert call("data-show", "--id", "winsA", code=2) is None
    assert "32 KiB" in capsys.readouterr().err
