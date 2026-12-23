"""视频使用统一链接服务。独立临时稿与合成视频，不读取用户数据。"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from conftest import serve, single_doc_layout, wait_until
from marglot.briefs import BriefsStore, briefs_dir
from marglot.ext.video.links import resolve_video
from marglot.ext.video.review import Review
from marglot.server import create_app
from test_ui_video import sample


def test_video_link_read_only(demo_cfg, tmp_path):
    paper = demo_cfg.paper("demo")
    state = tmp_path / "state"
    registry = SimpleNamespace(cfg=demo_cfg, state_dir=lambda pid: state / pid)
    link = {"kind": "video", "paper": "demo", "version": "1" * 64}
    with pytest.raises(ValueError, match="登记"):
        resolve_video(registry, link)
    assert not state.exists()
    folder = paper.dir / "video/out"
    folder.mkdir(parents=True)
    path = folder / "demo.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypisom" + bytes(range(64)))
    review = Review(paper.dir, state / paper.id)
    version = review.versions()["versions"][0]["id"]
    note = review.create(version, {"start": 1.25, "end": 1.7, "text": "这里字幕太靠边。"})
    link["version"] = version
    before = review.db.stat().st_mtime_ns
    assert resolve_video(registry, link) == link
    assert resolve_video(registry, dict(link, paper=paper.name, t="1.25")) == dict(link, t="1.25")
    for invalid in ({"paper": "absent"}, {"paper": "_briefs"}, {"version": "video/out/demo.mp4"},
                    {"version": "f" * 64}, {"note": "0" * 32}, {"note": "../file"}, {"t": "-1"}, {"t": "NaN"},
                    {"t": "1e6"}, {"t": "86401"}, {"t": "1&note=2"}):
        with pytest.raises(ValueError):
            resolve_video(registry, link | invalid)
    path.write_bytes(path.read_bytes() + b"new")
    with pytest.raises(ValueError, match="覆盖"):
        resolve_video(registry, link)
    archived = dict(link, note=note["id"])
    assert resolve_video(registry, archived) == archived
    assert review.db.stat().st_mtime_ns == before


def test_video_brief_links(demo_cfg, tmp_path, browser):
    state = tmp_path / "state"
    ctx = browser.new_context(viewport={"width": 1560, "height": 950}, reduced_motion="reduce")
    single_doc_layout(ctx, "demo")
    page = ctx.new_page()
    page.set_default_timeout(7000)
    paper = demo_cfg.paper("demo")
    folder = paper.dir / "video/out"
    folder.mkdir(parents=True)
    (folder / "motion.mp4").write_bytes(sample(page))
    review = Review(paper.dir, state / paper.id)
    version = review.versions()["versions"][0]["id"]
    note = review.create(version, {"start": .5, "end": 1.4, "text": "这一段的字幕太靠边。"})
    short = f"marglot:video/demo/{version}"
    BriefsStore(briefs_dir()).set("video-links", {
        "title": "视频复核",
        "state": "waiting",
        "summary": "请核对三个位置",
        "detail": (f"[片头]({short})\n\n[当前秒]({short}?t=1.25)\n\n"
                   f"[字幕批注]({short}?note={note['id']})\n\n[未知影片](marglot:video/demo/{'f' * 64})"),
    }, session="video-review")
    app = create_app(demo_cfg, "demo", state, plugin_table={"enable": ["video-review"]})
    server, thread, url = serve(app)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=url.rstrip("/"))

    def jump(label):
        page.locator("#briefs-chip").click()
        page.locator("a.brief-link", has_text=label).click()

    def paused_at(seconds):
        wait_until(page, f"""(() => {{
          const v = document.querySelector('.vr-pane video');
          return v && v.paused && v.readyState >= 2 && !v.seeking && Math.abs(v.currentTime - {seconds}) < .01;
        }})()""")

    def copy(scope, mode):
        page.evaluate("navigator.clipboard.writeText('')")
        pane.locator(f'[data-scope={scope}] [data-copy={mode}]').click()
        wait_until(page, "navigator.clipboard.readText().then(s => !!s)")
        return page.evaluate("navigator.clipboard.readText()")

    try:
        page.goto(url)
        page.locator(".doc-root .row").first.wait_for()
        page.locator("#briefs-chip").click()
        page.locator("a.brief-link.is-broken", has_text="未知影片").wait_for()
        page.locator("a.brief-link", has_text="当前秒").click()
        pane = page.locator(".vr-pane")
        paused_at(1.25)
        page.locator(".win-tools .vr-share").click()
        assert copy("time", "short") == short + "?t=1.25"
        assert copy("time", "markdown").endswith(f"]({short}?t=1.25)")
        address = copy("time", "web")
        assert address.startswith(url)
        assert copy("whole", "short") == short
        if dest := os.environ.get("MARGLOT_VIDEO_TEST_SCREENSHOTS"):
            page.screenshot(path=Path(dest) / "copy.png")
        jump("字幕批注")
        paused_at(.5)
        assert page.locator(".vr-pane").count() == 1
        assert pane.locator("article.active").get_attribute("data-id") == note["id"]
        pane.locator("[data-do=link]").click()
        assert copy("note", "short") == short + "?note=" + note["id"]
        note_address = copy("note", "web")
        if dest:
            page.screenshot(path=Path(dest) / "note.png")
        pane.locator(".vr-start").click()
        pane.locator(".vr-text").fill("未发布内容")
        page.once("dialog", lambda d: d.dismiss())
        jump("片头")
        assert pane.locator(".vr-text").input_value() == "未发布内容"
        pane.locator("[data-do=cancel]").click()
        jump("片头")
        paused_at(0)
        assert len(ctx.pages) == 1
        page.goto(address)
        paused_at(1.25)
        page.goto(note_address)
        paused_at(.5)
        assert page.locator(".vr-pane article.active").get_attribute("data-id") == note["id"]
        assert errors == []
    finally:
        ctx.close()
        server.should_exit = True
        thread.join(5)


def test_video_catalog_and_disabled_plugin(demo_cfg, tmp_path):
    from marglot.links import LinkCatalog

    state = tmp_path / "state"
    paper = demo_cfg.paper("demo")
    folder = paper.dir / "video/out"
    folder.mkdir(parents=True)
    (folder / "sample.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + bytes(range(64)))
    review = Review(paper.dir, state / paper.id)
    version = review.versions()["versions"][0]["id"]
    short = f"marglot:video/demo/{version}?t=0.45"
    off = LinkCatalog(create_app(demo_cfg, "demo", state).state.registry)
    assert "未启用" in off.check(short)["reason"]
    app = create_app(demo_cfg, "demo", state, plugin_table={"enable": ["video-review"]})
    links = LinkCatalog(app.state.registry)
    base = "https://example.invalid/marglot/"
    result = links.check(short, base)
    assert result["ok"] and result["short"] == short
    assert result["web"] == base + f"?to=video/demo/{version}&t=0.45"
    assert links.check(result["web"], base) == result
    for bad in (short + "&t=0", short + "&path=/tmp/file.mp4", short.replace(version, "video/out/sample.mp4"),
                short.replace("demo", ".."), short.replace("0.45", "nan"), short.replace("0.45", "-1")):
        assert not links.check(bad, base)["ok"]


def test_video_http_link_and_brief(demo_cfg, tmp_path):
    paper = demo_cfg.paper("demo")
    folder = paper.dir / "video/out"
    folder.mkdir(parents=True)
    (folder / "sample.mp4").write_bytes(b"\0\0\0\x18ftypisom" + bytes(range(64)))
    state = tmp_path / "state"
    review = Review(paper.dir, state / paper.id)
    version = review.versions()["versions"][0]["id"]
    raw = f"marglot:video/demo/{version}?t=0.75"
    base = "http://127.0.0.1:41819"
    brief = {"title": "查看视频", "state": "waiting", "summary": "核对短链与网页地址",
             "detail": f"[位置一]({raw})\n\n[位置二]({base}/?to=video/demo/{version}&t=0.75)"}
    BriefsStore(briefs_dir()).set("video-check", brief, session="video-check")
    for enabled in (False, True):
        app = create_app(demo_cfg, "demo", state, plugin_table={"enable": ["video-review"] if enabled else []})
        with TestClient(app, base_url=base) as client:
            resolved = client.get("/api/links/resolve", params={"url": raw}).json()
            response = client.get("/api/papers/_briefs/document", params={"doc": "video-check"})
            assert response.status_code == 200
            assert resolved["ok"] == enabled
            if enabled:
                make = client.post("/api/links/make", headers={"X-Paper-Review": "1"}, json=resolved["link"])
                assert make.json() == resolved
                assert "is-broken" not in response.text
                assert response.text.count("data-marglot-kind") >= 2
            else:
                assert "未启用" in resolved["reason"]
                assert "is-broken" in response.text and "未启用" in response.text
