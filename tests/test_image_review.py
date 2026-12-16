"""合成彩条图，临时配置和状态。"""

import hashlib
import json
import struct
import zlib

import pytest
from conftest import serve
from marglot import cli
from test_pdf_evidence import client, HEADERS

BASE = "/api/papers/demo"
IMG = BASE + "/images"
NOTES = BASE + "/notes"
OBJ = "/api/objects/resolve"


def png(w=640, h=360):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data))
        )

    data = b"".join(
        b"\0" + b"".join(bytes((x * 210 // w, y * 220 // h, 156)) for x in range(w))
        for y in range(h)
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(data))
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def site(demo_cfg, tmp_path):
    path = demo_cfg.paper("demo").dir / "images"
    path.mkdir()
    (path / "manifest.json").write_text(
        json.dumps(
            dict(images=[dict(id="demo", file="example.png", title="渐变与分区")])
        )
    )
    (path / "example.png").write_bytes(png())
    demo_cfg.path.write_text(
        demo_cfg.path.read_text() + '\n[plugins]\nenable=["image-review"]\n'
    )
    return path, tmp_path / "state"


def test_actions(demo_cfg, site, capsys):
    path, state = site
    with client(demo_cfg, state, ("image-review",)) as c:
        c.headers.update(HEADERS)
        sha = hashlib.sha256((path / "example.png").read_bytes()).hexdigest()
        assert c.get(IMG).json()["images"][0]["fingerprint"] == sha
        target = dict(asset="demo", fingerprint=sha)
        assert not state.exists()
        url = "marglot:image/demo/demo?fingerprint=" + sha

        def resolve(value):
            return c.get(OBJ, params={"url": value}).json()

        assert resolve(url + "&x=.1&y=.1&w=.3&h=.2")["ok"]
        assert not resolve(url + "&x=.8&y=.1&w=.3&h=.2")["ok"]
        assert not resolve(url + "&x=.2&y=.1&w=nan&h=.2")["ok"]
        body = dict(
            source="image",
            target=target,
            action="create",
            rect=dict(x=0.2, y=0.3, w=0.5, h=0.2),
            text="对比不足",
        )
        item = c.post(NOTES, json=body).json()
        (row,) = c.get(NOTES).json()["items"]
        assert c.post(OBJ, json=row["ref"]).json()["ok"]
        assert c.get(BASE + "/tasks").json()["tasks"][0]["source"] == "image"
        assert not c.get(BASE + "/notifications").json()["settings"]["reply"]
        c.post(BASE + "/notifications", json={"action": "settings", "settings": {"reply": True}})
        args = [
            "--paper",
            "demo",
            "--config",
            str(demo_cfg.path),
            "--state-dir",
            str(state),
            "--asset",
            "demo",
            "--fingerprint",
            sha,
        ]
        assert (
            cli.main(
                [
                    "image-review",
                    "reply",
                    *args,
                    "--note",
                    item["id"],
                    "--text",
                    "已调整颜色",
                ]
            )
            == 0
        )
        result = json.loads(capsys.readouterr().out)
        assert result["status"] == "replied"
        assert c.get(BASE + "/notifications").json()["items"][0]["text"] == "已调整颜色"
        response = c.post(NOTES, json=dict(body, id=item["id"], action="close")).json()
        e = response["history_event"]
        assert (
            c.post(BASE + "/history", json=dict(action="undo", id=e["id"])).status_code
            == 200
        )
        assert c.get(NOTES).json()["items"][0]["status"] == "replied"
        (path / "example.png").write_bytes(png(100, 60))
        assert c.post(NOTES, json=body).status_code == 409
        assert resolve(url)["status"] == "stale"
        assert not c.get(NOTES).json()["items"]
        assert c.get(IMG + "/demo/file?fingerprint=" + sha).status_code == 409
    with client(demo_cfg, state, ()) as c:
        assert c.get(IMG).status_code == 404
        assert c.get(OBJ, params={"url": url}).json()["status"] == "disabled"


def test_access(demo_cfg, site):
    path, state = site
    with client(demo_cfg, state, ("image-review",)) as c:
        f = path / "manifest.json"
        for name in ("../example.png", "/tmp/file.png", "a.svg", "sub/a.png"):
            f.write_text(json.dumps(dict(images=[dict(id="a", file=name)])))
            assert c.get(IMG).status_code == 400
        (path / "link.png").symlink_to(path / "example.png")
        f.write_text(json.dumps(dict(images=[dict(id="a", file="link.png")])))
        assert c.get(IMG).json()["images"][0]["unavailable"]
        assert c.get(IMG + "/a/file?fingerprint=123").status_code == 404
        assert not state.exists()


def test_browser(browser, demo_cfg, site):
    _, state = site
    server, thread, base = serve(client(demo_cfg, state, ("image-review",)).app)
    page = browser.new_page(viewport={"width": 1410, "height": 860})
    page.set_default_timeout(5500)
    page.on("pageerror", lambda e: print("page error", e))
    try:
        page.goto(base + "?to=image/demo/demo")
        img = page.locator(".ir-stage img")
        img.wait_for()
        img.evaluate("el=>el.decode()")
        r = img.bounding_box()
        page.mouse.move(r["x"] + 0.1 * r["width"], r["y"] + 0.1 * r["height"])
        page.mouse.down()
        page.mouse.move(
            r["x"] + 0.54 * r["width"], r["y"] + 0.52 * r["height"], steps=5
        )
        page.mouse.up()
        page.locator(".ir-editor textarea").fill("左上角颜色太暗，建议提高亮度。")
        page.locator(".ir-editor button[type=submit]").click()
        card = page.locator(".ir-card")
        card.wait_for()
        card.get_by_text("完结", exact=True).click()
        card.get_by_text("撤回完结", exact=True).click()
        card.get_by_text("追问", exact=True).click()
        page.locator(".ir-editor textarea").fill("对比度是否足够？")
        page.locator(".ir-editor button[type=submit]").click()
        card.get_by_text("对比度是否足够？", exact=False).wait_for()
        page.reload()
        card.wait_for()
        page.set_viewport_size({"width": 1000, "height": 760})
        page.wait_for_timeout(300)
        r = img.bounding_box()
        b = page.locator(".ir-box").bounding_box()
        assert abs((b["x"] - r["x"]) / r["width"] - 0.1) < 0.02
        assert abs(b["width"] / r["width"] - 0.44) < 0.02
    finally:
        page.close()
        server.should_exit = True
        thread.join(4)
