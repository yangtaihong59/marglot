"""统一目录、插件与跨窗口导航。测试全部使用临时稿件与本机随机端口。"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from conftest import serve, wait_until
from marglot.briefs import BriefsStore, briefs_dir
from marglot.builtin import BUILTIN
from marglot.links import LinkCatalog
from marglot.plugins import Plugin, PluginError, PluginHost
from marglot.server import Registry, create_app
from marglot.store import Store
from test_pdf_view import tiny_pdf


def example(kind="example"):
    def resolve(registry, link):
        if link["item"] not in {"a", "中文"}:
            raise ValueError("示例项目不存在")
        return {**link, "paper": registry.paper(link["paper"]).id}

    def setup(ctx):
        ctx.add_link(kind, title="示例", path=("paper", "item"), query=("view",), fragment="part", resolve=resolve)

    return Plugin(name="example", version="1", summary="示例", setup=setup)


def test_registry(demo_cfg, tmp_path):
    with pytest.raises(PluginError, match="重名"):
        PluginHost([example("paper")])
    host = PluginHost([*BUILTIN, example()])
    catalog = LinkCatalog(Registry(demo_cfg, tmp_path / "state", host))
    assert {"kind": "example", "plugin": "example", "title": "示例",
            "path": ["paper", "item"], "query": ["view"], "fragment": "part"} in catalog.describe()
    base = "https://review.invalid/app/"
    link = {"kind": "example", "paper": "demo", "item": "中文", "view": "x", "part": "3"}
    made = catalog.make(link, base)
    assert made["web"].startswith(base + "?to=example/demo/")
    assert catalog.check(made["short"], base) == catalog.check(made["web"], base) == made
    assert made["link"] == link
    assert not catalog.check("marglot:example/demo/b")["ok"]
    for invalid in ("marglot://host/example/demo/a", "marglot:example/demo/..", "marglot:example/demo/a?view=1&view=2",
                    "marglot:example/demo/a?cmd=submit", "?to=example/demo/a&to=note/demo/1",
                    "https://review.invalid/app2/?to=example/demo/a", "https://other.invalid/app/?to=example/demo/a",
                    "https://review.invalid@other.invalid/app/?to=example/demo/a", "javascript:alert(1)",
                    "marglot:example/demo/%2Fa", "marglot:example/demo/%252Fa", "marglot:example/demo/a?view=%00"):
        assert not catalog.check(invalid, base)["ok"], invalid
    assert not LinkCatalog(Registry(demo_cfg, tmp_path / "state", PluginHost(BUILTIN))).check(made["short"])["ok"]


def test_legacy_and_readonly(demo_cfg, tmp_path):
    state = tmp_path / "state"
    paper = demo_cfg.paper("demo")
    intro = paper.manuscript / "sections" / "intro.tex"
    intro.write_text(intro.read_text().replace("Introduction}", r"Introduction}\label{sec:intro}")
                     .replace(r"\begin{equation}", r"\begin{equation}\label{eq:x}"))
    app = create_app(demo_cfg, "demo", state)
    client = TestClient(app, base_url="http://127.0.0.1:17981")
    kinds = {d["kind"] for d in client.get("/api/links").json()}
    assert {"ref", "label", "paper", "brief", "note", "round"} <= kinds

    def check(url):
        return client.get("/api/links/resolve", params={"url": url}).json()

    for label in ("sec:intro", "eq:x"):
        assert check(f"?paper=demo#L-en-{label}")["short"] == f"marglot:label/demo/main/{label}?lang=en"
    assert check(f"?paper={paper.name}#p-intro-01")["short"] == "marglot:paper/demo/main#intro-01"
    assert not check("?paper=demo#L-en-not-found")["ok"]
    assert not check("?to=note/demo/8")["ok"]
    assert not check("?to=round/demo/1")["ok"]
    assert not state.exists()
    db = state / "demo" / "annotations.sqlite"
    store = Store(db, paper.name)
    root = store.create(doc="main", para_id="intro-01", text="待处理")
    snapshot = {p: p.read_bytes() for p in db.parent.iterdir()}
    assert check("?to=note/demo/" + str(root["id"]))["link"]["doc"] == "main"
    assert check("marglot:round/demo/1")["ok"]
    assert {p: p.read_bytes() for p in db.parent.iterdir()} == snapshot


@pytest.fixture
def link_site(demo_cfg, tmp_path):
    folder = demo_cfg.paper("demo").dir / "materials" / "references"
    folder.mkdir(parents=True)
    (folder / "test.pdf").write_bytes(tiny_pdf(3))
    (folder / "manifest.json").write_text(json.dumps({"entries": [{"key": "A", "local_file": "test.pdf"}]}))
    app = create_app(demo_cfg, "demo", tmp_path / "state")
    server, thread, base = serve(app)
    try:
        BriefsStore(briefs_dir(demo_cfg)).set("b-links-demo", {
            "title": "新方案", "state": "waiting", "summary": "进度见[测试段](marglot:paper/demo/main#intro-01)",
            "next": f"[文献 A]({base}?to=ref/demo/main/A)", "eta": "[相关段](?to=paper/demo/main#intro-04)",
            "paths": ["[源码](marglot:paper/demo)"],
            "detail": "核实[对应段](marglot:paper/demo/main#intro-02)。\n\n"
                      "[外链](https://other.invalid/?to=paper/demo) [无插件](marglot:absent/demo/123)",
        }, session="s1")
        yield base
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_cold_copy_and_history(browser, link_site):
    with browser.new_context(viewport={"width": 1520, "height": 950},
                             permissions=["clipboard-write", "clipboard-read"]) as ctx:
        page = ctx.new_page()
        page.set_default_timeout(6500)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        brief = link_site + "?to=brief/b-links-demo#field-summary"
        page.goto(brief, wait_until="networkidle")
        assert page.locator(".bf-paths a").count() == 0
        assert page.locator(".kind-field a.brief-link").count() == 3
        assert page.locator('a[href^="https://other.invalid/"]').get_attribute("target") == "_blank"
        assert not page.locator(".is-broken").get_attribute("href")
        page.locator(".is-broken").click()
        assert page.url == brief
        page.locator('[data-pid="field-summary"] a.brief-link').click()
        wait_until(page, "location.hash === '#intro-01'")
        assert page.url == link_site + "?to=paper/demo/main#intro-01"
        page.wait_for_selector('[data-pid="intro-01"]')
        page.locator('.doc-root > .row[data-pid="intro-02"]').first.hover()
        page.locator('.win:has([data-pid="intro-01"]) .win-more').first.click()
        page.get_by_text("复制短链接", exact=True).click()
        wait_until(page, "(async()=>await navigator.clipboard.readText()==='marglot:paper/demo/main#intro-01')()")
        page.go_back()
        page.wait_for_selector(".bh-title")
        assert page.url == brief
        page.go_forward()
        page.wait_for_selector('[data-pid="intro-01"]')
        page.go_back()
        page.locator('[data-pid="field-next"] a.brief-link').click()
        page.wait_for_selector('.pdf-reference canvas')
        assert page.url == link_site + "?to=ref/demo/main/A"
        page.locator(".win:has(.pdf-reference) .win-more").click()
        page.get_by_text("复制短链接", exact=True).click()
        assert page.url == link_site + "?to=ref/demo/main/A"
        page.go_back()
        page.wait_for_selector(".bh-title")
        assert page.url == brief
        page.go_forward()
        page.wait_for_selector('.pdf-reference canvas')
        assert page.url == link_site + "?to=ref/demo/main/A"
        page.reload(wait_until="networkidle")
        page.wait_for_selector('.pdf-reference canvas')
        assert page.locator('.pdf-reference').count() == 1
        menu = page.locator(".win:has(.pdf-reference) .win-more")
        for label, expected in [("复制短链接", "marglot:ref/demo/main/A"), ("复制网页链接", page.url)]:
            menu.click()
            page.get_by_text(label, exact=True).click()
            wait_until(page, f"(async()=>await navigator.clipboard.readText()==={json.dumps(expected)})()")
        assert not errors


def test_list_and_draft(browser, link_site):
    with browser.new_context(viewport={"width": 1580, "height": 950}) as ctx:
        page = ctx.new_page()
        page.set_default_timeout(6500)
        page.goto(link_site + "?paper=demo", wait_until="networkidle")
        row = page.locator('[data-pid="intro-01"]').first
        row.hover()
        row.locator(".act-note").click()
        page.locator(".note-editor textarea").fill("保留本地草稿")
        page.locator("#briefs-chip").click()
        card = page.locator('.br-card[data-id="b-links-demo"]')
        assert card.locator("button a").count() == 0
        card.locator(".br-summary a").click()
        wait_until(page, "location.hash === '#intro-01'")
        assert page.locator(".note-editor textarea").input_value() == "保留本地草稿"
        assert urlsplit(page.url).netloc == urlsplit(link_site).netloc
        page.go_back()
        card.wait_for()
        card.locator(".br-title").click()
        page.wait_for_selector(".bh-title")
        assert not page.evaluate("Tiling.env.openLink('https://other.invalid/?to=paper/demo/main')")
