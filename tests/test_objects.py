"""对象目录只读回放。"""

import hashlib

import pytest

from marglot.store import Store
from test_pdf_annotations import builds  # noqa: F401
from test_pdf_evidence import HEADERS, QUOTE, client, literature  # noqa: F401
from test_video import DATA

ROOT = "/api/objects/resolve"


def test_directory(demo_cfg, tmp_path):
    state = tmp_path / "state"
    with client(demo_cfg, state, ()) as c:

        def get(url):
            return c.get(ROOT, params={"url": url}).json()

        assert get("marglot:doc/demo/main")["ok"]
        hit = get("?paper=demo#intro-01")
        assert hit["status"] == "exact" and hit["ref"]["anchor"] == {"para": "intro-01"}
        assert hit["preview"] and hit["relations"][0]["kind"] == "doc"
        assert c.post(ROOT, headers=HEADERS, json=hit["ref"]).json() == hit
        assert get("marglot:video/demo/123")["status"] == "disabled"
        assert not get("https://foreign.invalid/?paper=demo")["ok"]
        assert not state.exists()
        store = Store(state / "demo/annotations.sqlite", demo_cfg.paper("demo").name)
        n = store.create(para_id="intro-01", text="根")
        child = store.followup(n["id"], "补问")
        other = store.create(para_id="intro-02", text="其他")
        assert (
            get(f"marglot:note/demo/{n['id']}?reply={child['id']}")["preview"] == "补问"
        )
        assert not get(f"marglot:note/demo/{other['id']}?reply={child['id']}")["ok"]


@pytest.mark.usefixtures("builds", "literature")
def test_medium(demo_cfg, tmp_path):
    root = demo_cfg.paper("demo").dir
    folder = root / "video/out"
    folder.mkdir(parents=True)
    (folder / "test.mp4").write_bytes(DATA)
    state = tmp_path / "state"
    with client(demo_cfg, state, ("video-review", "evidence")) as c:

        def get(url):
            return c.get(ROOT, params={"url": "marglot:" + url}).json()

        assert get("ref/demo/main/sample?page=2")["ok"]
        assert not get("ref/demo/main/sample?page=8")["ok"]
        assert get("evidence/demo/main/c0001")["ok"]
        assert not state.exists()
        target = "pdf/demo/main?lang=en&page=1"
        assert get(target)["ok"]
        assert get(target + "&fingerprint=" + "0" * 64)["status"] == "stale"
        base = "/api/papers/demo"
        version = c.get(base + "/video").json()["versions"][0]["id"]
        assert (
            get("video/demo/" + version + "?t=2&end=4")["ref"]["version"]["id"]
            == version
        )
        assert not get("video/demo/" + version + "?t=4&end=2")["ok"]
        route = base + "/pdf/en/annotations"
        fp = c.get(route).json()["fingerprint"]
        assert (
            fp
            == hashlib.sha256(
                (root / "manuscript-ieee/build/main.pdf").read_bytes()
            ).hexdigest()
        )
        c.post(
            route,
            headers=HEADERS,
            json=dict(action="create", fingerprint=fp, original=QUOTE),
        )
        (row,) = c.get(base + "/notes").json()["items"]
        result = c.post(ROOT, headers=HEADERS, json=row["ref"]).json()
        assert result["ok"] and result["link"]["note"] == row["id"]


def test_matrix(demo_cfg, tmp_path, monkeypatch):
    """跨业务开发者回归。手工构造标签、骨架和简报，不借用真实稿件。"""
    from marglot.briefs import BriefsStore, briefs_dir

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    store = BriefsStore(briefs_dir(demo_cfg))
    store.set(
        "demo-brief",
        dict(
            title="核查",
            state="waiting",
            summary="总结",
            decisions=[dict(id="result", question="补一张图吗？", type="text")],
        ),
        session="example",
    )
    root = demo_cfg.paper("demo").manuscript
    intro = root / "sections/intro.tex"
    intro.write_text(
        intro.read_text()
        .replace(r"\begin{equation}", r"\begin{equation}\label{eq:loss}")
        .replace("Demo numbers}", r"Demo numbers}\label{tab:results}")
        + "\n%%¶ extra-01\n"
        + r"\begin{figure}\caption{View}\label{fig:view}\end{figure}"
        + "\n"
    )
    skeleton = root / "skeleton.yaml"
    skeleton.write_text(
        "sections:\n- title: 结果\n  paras:\n  - {id: intro-01, claim: 现象}\n"
    )
    state = tmp_path / "state"
    with client(demo_cfg, state, ("skeleton",)) as c:

        def check(url):
            return c.get(ROOT, params={"url": url}).json()

        targets = [
            "marglot:brief/demo-brief#dec-result",
            "marglot:brief/demo-brief#field-summary",
            "marglot:skeleton/demo/main#intro-01",
            "?paper=demo#p-intro-01",
            "?paper=demo#L-en-eq:loss",
            "?paper=demo#L-en-tab:results",
            "?paper=demo#L-en-fig:view",
        ]
        for url in targets:
            actual = check(url)
            assert actual["ok"], (url, actual)
            assert check(actual["web"]) == check(actual["short"]) == actual
            assert c.post(ROOT, headers=HEADERS, json=actual["ref"]).json() == actual
        assert not check("marglot:brief/demo-brief#dec-other")["ok"]
        skeleton.write_text(skeleton.read_text() + "  - {id: intro-01, claim: 二义}\n")
        assert check(targets[2])["status"] == "ambiguous"
        assert not state.exists()
