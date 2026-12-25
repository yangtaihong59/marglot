"""用浏览器生成临时测试片，不读论文视频。"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from conftest import serve, wait_until
from marglot import cli
from marglot.ext.video.review import Review
from marglot.server import create_app


def sample(page):
    encoded = page.evaluate("""async () => {
        const c = document.createElement('canvas');
        c.width = 640; c.height = 360;
        const g = c.getContext('2d');
        const stream = c.captureStream(15);
        const recorder = new MediaRecorder(stream, {mimeType: 'video/mp4;codecs=avc1.42001f'});
        const data = new Promise(resolve => recorder.ondataavailable = e => resolve(e.data));
        recorder.start();
        for (let i = 0; i < 30; ++i) {
          g.fillStyle = '#172936'; g.fillRect(0,0,640,360);
          g.fillStyle = '#a8e8da'; g.font = 'bold 26px sans-serif'; g.fillText('A   /   Motion demo', 38, 58);
          g.fillStyle = '#ecf4f9'; g.font = '20px sans-serif'; g.fillText('Frame  ' + i, 38, 308);
          for (let j = 0; j < 4; ++j) {
            g.fillStyle = ['#5789ad','#e0b8ff','#f4a261','#86d7c7'][j];
            g.beginPath(); g.arc(100 + i * 6 + j * 73, 178 + Math.sin(j + i/5)*44, 23, 0, 2*Math.PI); g.fill();
          }
          await new Promise(resolve => setTimeout(resolve, 70));
        }
        recorder.stop();
        const blob = await data;
        return new Promise(resolve => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result.split(',')[1]);
          reader.readAsDataURL(blob);
        });
    }""")
    return base64.b64decode(encoded)


def menu(page, label):
    page.locator(".win.focused .win-more").click()
    page.locator(".menu-commands button", has_text=label).click()


def test_video_browser(browser, demo_cfg, tmp_path, capsysbinary):
    page = browser.new_page(viewport={"width": 1280, "height": 940})
    page.set_default_timeout(4500)
    folder = demo_cfg.paper("demo").dir / "video/out"
    folder.mkdir(parents=True)
    film = folder / "motion.mp4"
    film.write_bytes(sample(page))
    app = create_app(demo_cfg, "demo", tmp_path, plugin_table={"enable": ["video-review"]})
    server, thread, url = serve(app)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    layout = {"version": 2, "active": 1, "nextId": 2,
              "windows": {"w1": {"app": "video", "state": {"pid": "demo"}}},
              "workspaces": {"1": {"tree": {"win": "w1"}, "floats": [], "focus": "w1",
                                    "fullscreen": None, "paper": "demo"}}}
    page.add_init_script(f"localStorage.setItem('paper-review:tiling', {json.dumps(json.dumps(layout))})")
    try:
        page.goto(url)
        pane = page.locator(".vr-pane")
        pane.locator(".vr-play").click()
        wait_until(page, "document.querySelector('video').currentTime > .2")
        pane.locator(".vr-start").click()
        assert pane.locator('form.review-card[data-source=video][data-mode=new] .composer textarea.vr-text').count() == 1
        pane.locator(".vr-end").fill("1.8")
        pane.locator(".vr-text").fill("第二个圆和后面的橙色圆太近了，能拉开一点吗？")
        for kind, offset in (("rect", .25), ("arrow", .62)):
            pane.locator(f'[data-tool={kind}]').click()
            box = pane.locator(".vr-stage canvas").bounding_box()
            page.mouse.move(box["x"] + box["width"] * offset, box["y"] + box["height"] * .35)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * .43, box["y"] + box["height"] * .63, steps=4)
            page.mouse.up()
        page.once("dialog", lambda d: d.dismiss())
        menu(page, "重新扫描视频版本")
        assert pane.locator(".vr-text").input_value()
        pane.locator(".vr-save").click()
        pane.locator(".vr-track button").click()
        pane.locator(".vr-notes summary").click()
        wait_until(page, "document.querySelector('.vr-notes img').naturalWidth === 640")
        data = page.request.get(url + "api/papers/demo/video").json()
        uid = data["versions"][0]["id"]
        notes = page.request.get(url + "api/papers/demo/video/" + uid + "/notes").json()["notes"]
        note = notes[0]
        assert len(note["marks"]) == 2 and abs(note["marks"][0]["x"] - .25) < .01
        assert note["end"] == 1.8 and note["frame"]
        has_marks = """() => {
            const c = document.querySelector('.vr-shot canvas');
            return c && c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(x => x);
        }"""
        wait_until(page, '(' + has_marks + ')()')
        pane.locator('[data-do=original]').click()
        assert not pane.locator('.vr-shot canvas').is_visible()
        pane.locator('[data-do=original]').click()
        assert pane.locator('.vr-shot canvas').is_visible()
        if dest := os.environ.get("MARGLOT_VIDEO_TEST_SCREENSHOTS"):
            page.screenshot(path=Path(dest) / "review.png")
        # 宽且矮的窗口有左右黑边，覆盖层仍只占有效画幅。
        page.set_viewport_size({"width": 1350, "height": 640})
        wait_until(page, """(() => {
          const v = document.querySelector(".vr-stage video").getBoundingClientRect();
          const c = document.querySelector(".vr-stage canvas").getBoundingClientRect();
          return v.width > c.width + 50 && Math.abs(c.width/c.height - 16/9) < .01 &&
            Math.abs(v.x + v.width/2 - c.x - c.width/2) < 1;
        })()""")
        # 直接使用窗口 open，验证按秒、按批注两种定位。
        page.evaluate("""async uid => {
          await Tiling.env.instance('w1').open({pid:'demo', version:uid, time:1.4});
        }""", uid)
        wait_until(page, "Math.abs(document.querySelector('video').currentTime - 1.4) < .02")
        pane.locator(".vr-notes summary").click()
        pane.locator(".vr-shot img").click()
        pane.locator("[data-do=original]").click()
        assert abs(pane.locator("video").evaluate("v=>v.currentTime") - 1.4) < .02
        page.evaluate("""async data => {
          await Tiling.env.instance('w1').open(data);
        }""", {"pid": "demo", "version": uid, "note": note["id"]})
        wait_until(page, f"Math.abs(document.querySelector('video').currentTime - {note['start']}) < .02")
        assert pane.locator('article.active').count() == 1
        pane.locator(".vr-notes summary").click()
        page.set_viewport_size({"width": 550, "height": 910})
        pane.locator(".vr-play").click()
        wait_until(page, "document.querySelector('video').currentTime > .75")
        pane.locator("article [data-jump]").click()
        assert abs(pane.locator("video").evaluate("v => v.currentTime") - note["start"]) < .05
        if dest:
            page.screenshot(path=Path(dest) / "narrow.png")
        assert pane.locator('article.review-card[data-source=video][data-mode=read] .review-actions').count() == 1
        assert pane.locator(".vr-response").is_hidden()
        pane.locator("[data-do=respond]").click()
        reply = pane.locator('form.review-card[data-mode=reply] .composer textarea.vr-reply')
        reply.fill("补充")
        reply.press("Shift+Enter")
        page.keyboard.insert_text("保持其他圆的位置。")
        reply.dispatch_event("keydown", {"key": "Enter", "code": "Enter", "isComposing": True})
        assert reply.input_value() == "补充\n保持其他圆的位置。"
        menu(page, "刷新批注")
        page.wait_for_load_state("networkidle")
        assert reply.input_value() == "补充\n保持其他圆的位置。"
        pane.locator("[data-action=accept]").click()
        assert reply.input_value() == "补充\n保持其他圆的位置。"
        assert not pane.locator("[data-action=reopen]").count()
        pane.locator("[data-action=reply]").click()
        pane.locator(".vr-log").wait_for()
        assert "保持其他圆的位置" in pane.locator(".review-entry.vr-log").inner_text()
        with page.expect_request("**/papers/demo/notes") as request:
            pane.locator("[data-action=accept]").click()
        assert request.value.post_data_json == {
            "source": "video", "id": note["id"], "target": {"version": uid}, "action": "close",
        }
        pane.locator("[data-action=reopen]").click()
        pane.locator("[data-do=respond]").click()
        pane.locator("[data-action=reply]").wait_for()
        film.write_bytes(film.read_bytes() + b"new")
        menu(page, "重新扫描视频版本")
        pane.locator(".vr-version option", has_text="旧版").wait_for(state="attached")
        assert pane.locator(".vr-notes article").count() == 0
        pane.locator(".vr-version").select_option(uid)
        wait_until(page, '(' + has_marks + ')()')
        assert pane.locator("video").is_hidden()
        if dest:
            page.screenshot(path=Path(dest) / "archived.png")
        with demo_cfg.path.open("a") as config:
            config.write('\n[plugins]\nenable=["video-review"]\n')
        capsysbinary.readouterr()
        assert cli.main(["video", "frame", "--config", str(demo_cfg.path), "--state-dir", str(tmp_path),
                         "--paper", "demo", "--version", uid, "--note", note["id"]]) == 0
        jpeg = capsysbinary.readouterr().out
        assert jpeg.startswith(b"\xff\xd8") and jpeg == page.request.get(
            url + f"api/papers/demo/video/{uid}/notes/{note['id']}/frame").body()
        assert not errors
    finally:
        page.close()
        server.should_exit = True
        thread.join(5)


def test_video_settings(browser, demo_cfg, tmp_path):
    app = create_app(demo_cfg, "demo", tmp_path)
    server, thread, url = serve(app)
    page = browser.new_page()
    page.set_default_timeout(5000)
    try:
        page.goto(url)
        page.click("#settings-btn")
        page.click("[data-section=plugins]")
        page.fill(".plugin-search-input", "视频审阅")
        switch = page.locator('input[data-plugin-id="video-review"]')
        assert not switch.is_checked()
        if dest := os.environ.get("MARGLOT_VIDEO_TEST_SCREENSHOTS"):
            page.screenshot(path=Path(dest) / "enable.png")
        switch.click()
        page.locator(".plugin-bar.has-pending").wait_for()
        with page.expect_navigation():
            page.click("[data-section=general]")
        assert "video-review" in page.locator('meta[name="marglot-plugins"]').get_attribute("content")
        page.click("#launch-btn")
        page.click('#launcher-list li:has-text("视频审阅")')
        page.locator(".vr-msg", has_text="video/out").wait_for()
    finally:
        page.close()
        server.should_exit = True
        thread.join(5)


def test_video_studio(browser, demo_cfg, tmp_path):
    """真实桌面拖动、入出点预览与截图草稿，控制区不得干扰编辑。"""
    page = browser.new_page(viewport={"width": 1920, "height": 1000})
    page.set_default_timeout(5000)
    folder = demo_cfg.paper("demo").dir / "video/out"
    folder.mkdir(parents=True)
    film = sample(page)
    for i in range(34):
        (folder / f"trajectory-{i:02}.mp4").write_bytes(film + bytes([i]))
    app = create_app(demo_cfg, "demo", tmp_path, plugin_table={"enable": ["video-review"]})
    server, thread, url = serve(app)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto(url)
        page.click("#launch-btn")
        page.click('#launcher-list li:has-text("视频审阅")')
        pane = page.locator(".vr-pane")
        page.locator(".win-tools .vr-picker").click()
        pane.locator(".vr-filter").fill("trajectory-09")
        assert pane.locator(".vr-option").count() == 1
        pane.locator(".vr-filter").press("Enter")
        page.locator(".vr-picker .picker-label", has_text="trajectory-09").wait_for()
        wait_until(page, "document.querySelector('video').readyState >= 2")
        wait_until(page, """(() => {
            const c = document.querySelector('.vr-thumbs');
            return c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(x=>x);
        })()""")
        page.locator(".win-tools .vr-sidebar").click()
        assert pane.locator(".vr-inspector").is_hidden()
        # 控件只占标题栏一行，画面紧接标题栏。
        assert page.evaluate("""() => {
          const y = s => document.querySelector(s).getBoundingClientRect();
          return y('.vr-stage').top - y('.win-head').bottom;
        }""") < 2
        page.locator(".win-tools .vr-sidebar").click()
        pane.locator(".vr-speed").select_option("1.5")
        assert pane.locator("video").evaluate("v=>v.playbackRate") == 1.5
        box = pane.locator(".vr-timeline").bounding_box()
        def drag(x):
            page.mouse.move(box["x"] + box["width"] * .05, box["y"] + 10)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * x, box["y"] + 10, steps=5)
            page.mouse.up()
            wait_until(page, "!document.querySelector('video').seeking")
        drag(.2)
        page.keyboard.press("i")
        drag(.7)
        page.keyboard.press("o")
        duration = pane.locator("video").evaluate("v=>v.duration")
        assert abs(float(pane.locator(".vr-from").input_value()) / duration - .2) < .01
        assert abs(float(pane.locator(".vr-until").input_value()) / duration - .7) < .01
        pane.locator(".vr-preview").click()
        wait_until(page, """(() => {
            const v=document.querySelector('video');
            return v.paused && !v.seeking && Math.abs(v.currentTime/v.duration-.7)<.01;
        })()""")
        pane.locator(".vr-start").click()
        pane.locator(".vr-text").wait_for()
        pane.locator(".vr-text").press_sequentially("iom ")
        assert pane.locator(".vr-text").input_value() == "iom "
        assert abs(pane.locator("video").evaluate("v=>v.currentTime") / duration - .2) < .01
        assert pane.locator(".vr-end").input_value() == pane.locator(".vr-until").input_value()
        assert not errors
    finally:
        page.close()
        server.should_exit = True
        thread.join(5)


def test_video_card_jump(browser, demo_cfg, tmp_path):
    """卡片点击或轻触跳转，拖选和编辑不改变播放位置。"""
    page = browser.new_page(viewport={"width": 1440, "height": 900}, has_touch=True)
    page.set_default_timeout(5000)
    paper = demo_cfg.paper("demo")
    folder = paper.dir / "video/out"
    folder.mkdir(parents=True)
    (folder / "motion.mp4").write_bytes(sample(page))
    review = Review(paper.dir, tmp_path / paper.id)
    version = review.versions()["versions"][0]["id"]
    point = review.create(version, {"start": .325, "text": "定位到第一处标记。"})
    segment = review.create(version, {
        "start": 1.125, "end": 1.625, "text": "这段文字可以拖动选择复制，点一下则定位到片段开始。",
        "marks": [{"kind": "rect", "x": .3, "y": .1, "u": .6, "v": .7}],
    })
    app = create_app(demo_cfg, "demo", tmp_path, plugin_table={"enable": ["video-review"]})
    server, thread, url = serve(app)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto(url + f"?to=video/demo/{version}")
        pane = page.locator(".vr-pane")
        first = pane.locator(f'article[data-id="{point["id"]}"]')
        second = pane.locator(f'article[data-id="{segment["id"]}"]')
        video = pane.locator("video")

        def check(target):
            wait_until(page, "document.querySelector('video').readyState >= 2 && !document.querySelector('video').seeking")
            assert video.evaluate("v=>v.paused")
            assert abs(video.evaluate("v=>v.currentTime") - target["start"]) < .01
            assert pane.locator("article.active").get_attribute("data-id") == target["id"]

        first.wait_for()
        pane.locator(".vr-play").click()
        wait_until(page, "document.querySelector('video').currentTime > .1")
        second.locator("p").click()
        check(segment)
        assert pane.locator(".vr-stage canvas").evaluate(
            "c=>c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(x=>x)")
        first.click(position={"x": 5, "y": 5})
        check(point)
        second.locator("small").click()
        check(segment)
        first.press("Enter")
        check(point)
        second.press("Space")
        check(segment)
        first.locator("[data-jump]").click()
        check(point)
        box = second.locator("p").bounding_box()
        page.mouse.move(box["x"] + 2, box["y"] + 9)
        page.mouse.down()
        page.mouse.move(box["x"] + 123, box["y"] + 9, steps=6)
        page.mouse.up()
        assert page.evaluate("getSelection().toString().length > 0")
        check(point)
        second.locator("[data-do=link]").click()
        second.locator("[data-do=respond]").click()
        second.locator(".vr-reply").fill("保留回复草稿")
        second.locator(".vr-reply").click()
        check(point)
        page.set_viewport_size({"width": 430, "height": 900})
        second.locator("p").tap()
        check(segment)
        assert second.locator(".vr-reply").input_value() == "保留回复草稿"
        pane.locator(".vr-start").click()
        pane.locator(".vr-text").fill("保留新建草稿")
        page.once("dialog", lambda dialog: dialog.dismiss())
        first.locator("p").tap()
        assert pane.locator(".vr-text").input_value() == "保留新建草稿"
        assert abs(video.evaluate("v=>v.currentTime") - segment["start"]) < .01
        assert not errors
    finally:
        page.close()
        server.should_exit = True
        thread.join(5)
