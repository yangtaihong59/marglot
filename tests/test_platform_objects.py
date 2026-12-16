"""从可复制地址和对象打开真实阅读窗口。"""
from __future__ import annotations

from conftest import serve, single_doc_layout, wait_until
from marglot.server import create_app
from test_pdf_reader_ui import site  # noqa: F401
from test_shared_pdf_ui import drag, manuscript  # noqa: F401
from test_ui_video import sample


def test_pdf_precise_object(manuscript, browser):
    with browser.new_context(viewport={"width": 1700, "height": 970}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(6000)
        page.goto(manuscript, wait_until="networkidle")
        page.wait_for_selector(".doc-root .row")
        result = page.evaluate("Tiling.env.objects.resolve('marglot:pdf/demo/main?lang=en&page=2')")
        assert result["ok"], result
        assert page.evaluate("r=>Tiling.env.objects.open(r)", result["ref"])
        wait_until(page, "document.querySelector('.pdf-page')?.value==='2'")
        page.reload(wait_until="networkidle")
        wait_until(page, "document.querySelector('.pdf-page')?.value==='2'")
        assert page.evaluate("Tiling.env.objects.open('marglot:pdf/demo/main?lang=en&page=1')")
        wait_until(page, "document.querySelector('.pdf-page')?.value==='1'")
        drag(page)
        page.click(".pe-selection [data-kind=note]")
        page.fill(".pe-compose textarea", "这段在第一页")
        page.press(".pe-compose textarea", "Enter")
        card = page.locator(".pe-card")
        card.wait_for()
        key = card.get_attribute("data-id")
        assert page.evaluate("Tiling.env.objects.open('marglot:pdf/demo/main?lang=en&page=3')")
        wait_until(page, "document.querySelector('.pdf-page')?.value==='3'")
        assert page.evaluate("id=>Tiling.env.objects.open('marglot:pdf/demo/main?lang=en&note='+id)", key)
        wait_until(page, "document.querySelector('.pdf-page')?.value==='1'")
        assert page.locator(".pe-card.active").get_attribute("data-id") == key
        assert page.locator(".pdf-app").count() == 1
        assert not page.evaluate("Tiling.env.objects.open('marglot:pdf/demo/main?lang=en&page=2&fingerprint='+'0'.repeat(64))")
        assert page.input_value(".pdf-page") == "1"


def test_reference_precise_object(site, browser):
    with browser.new_context(viewport={"width": 1700, "height": 970}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(6000)
        page.goto(site[0], wait_until="networkidle")
        assert page.evaluate("Tiling.env.objects.open('marglot:ref/demo/main/Field?page=3')")
        wait_until(page, "document.querySelector('.pdf-page')?.value==='3'")
        card = page.locator(".pe-card").first
        card.wait_for()
        key = card.get_attribute("data-id")
        assert page.evaluate("id=>Tiling.env.objects.open('marglot:ref/demo/main/Field?note='+id)", key)
        page.wait_for_selector(f'.pe-card.active[data-id="{key}"]')
        wait_until(page, "document.querySelector('.pdf-page')?.value==='2'")
        assert page.locator(".pdf-reference").count() == 1


def test_reply_and_range(demo_cfg, browser, tmp_path):
    with browser.new_context(viewport={"width": 1500, "height": 900}) as ctx:
        single_doc_layout(ctx, "demo")
        page = ctx.new_page()
        page.set_default_timeout(6500)
        folder = demo_cfg.paper("demo").dir / "video/out"
        folder.mkdir(parents=True)
        (folder / "motion.mp4").write_bytes(sample(page))
        app = create_app(demo_cfg, "demo", tmp_path / "state", plugin_table={"enable": ["video-review"]})
        store = app.state.registry.store("demo")
        n = store.create(para_id="intro-01", text="根")
        reply = store.followup(n["id"], "问第二点")
        server, thread, url = serve(app)
        try:
            version = page.request.get(url + "api/papers/demo/video").json()["versions"][0]["id"]
            page.goto(url + "?paper=demo", wait_until="networkidle")
            link = f'marglot:note/demo/{n["id"]}?reply={reply["id"]}'
            assert page.evaluate("l=>Tiling.env.objects.open(l)", link)
            page.locator(f'.note-child[data-cid="{reply["id"]}"] .act-copy-child').click()
            page.wait_for_selector(".ui-popover")
            page.keyboard.press("Escape")
            assert page.evaluate("l=>Tiling.env.objects.open(l)", f"marglot:video/demo/{version}?t=0.25&end=0.85")
            wait_until(page, "Math.abs(document.querySelector('video')?.currentTime-.25)<.02")
            page.click(".vr-play")
            wait_until(page, "document.querySelector('video').paused && Math.abs(document.querySelector('video').currentTime-.85)<.02")
        finally:
            page.close()
            server.should_exit = True
            thread.join(timeout=10)
