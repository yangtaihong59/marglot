"""浏览器端：Safari 双外接屏全屏热插拔回归测试（不依赖 pdflatex）。

1. 同源多标签 SSE 连接池限流与即时释放：
   - 同浏览器连续打开 7 个 Marglot 标签页，/api/ui/clients 活跃 SSE 始终 <= 2；
   - 第 7 个标签页能正常渲染 .doc-root 并完成 api/papers 请求；
   - 激活原本已让出 SSE 的第 1 个标签页，立刻自动重连并正常应答 /api/ui/command，同时总数仍 <= 2；
   - 派发 pagehide 后该连接立刻从 /api/ui/clients 消失。
2. 桌面根视口铺满无白边、#desk ResizeObserver 热插拔滞后重排与跨屏 dpr 事件：
   - 1440×900 桌面端 html/body 尺寸与视口一致，背景色均为 --desk；
   - 仅缩小 body / #desk 尺寸而不派发 window.resize 时，ResizeObserver 自动触发 WmView 重排；
   - 设备像素比变化时触发 Tiling.env 的 'dpr' 事件。
"""

from __future__ import annotations

import json
import time
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import serve, wait_until  # noqa: E402
from marglot.server import create_app  # noqa: E402


@pytest.fixture
def demo_server(demo_cfg, tmp_path):
    server, thread, url = serve(create_app(demo_cfg, "demo", tmp_path / "state"))
    yield url
    server.should_exit = True
    thread.join(timeout=10)


def connected(url: str) -> list[dict]:
    return json.loads(urllib.request.urlopen(url + "api/ui/clients", timeout=10).read())["clients"]


def send_command(url: str, action: str, client: str | None = None, **args) -> dict:
    payload = {"action": action, "args": args}
    if client is not None:
        payload["client"] = client
    req = urllib.request.Request(
        url + "api/ui/command",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"X-Paper-Review": "1", "Content-Type": "application/json"},
    )
    return json.loads(urllib.request.urlopen(req, timeout=15).read())


def wait_for(fn, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if fn():
            return
        time.sleep(0.05)
    raise AssertionError("等待条件超时")


def test_seven_tabs_keep_sse_pool_bounded_and_recover_on_activate_and_pagehide(demo_server, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    errors: list[str] = []
    tabs = []
    try:
        # 先打开第 1 个标签页并记下其 client ID
        first = ctx.new_page()
        first.on("pageerror", lambda e: errors.append(str(e)))
        first.goto(demo_server)
        first.wait_for_selector(".doc-root > .row")
        wait_for(lambda: len(connected(demo_server)) == 1)
        first_id = connected(demo_server)[0]["id"]
        tabs.append(first)

        # 连续再打开 6 个标签页（共 7 个），活跃 SSE 始终 <= 2
        for _ in range(6):
            tab = ctx.new_page()
            tab.on("pageerror", lambda e: errors.append(str(e)))
            tab.goto(demo_server)
            tab.wait_for_selector(".doc-root > .row")
            wait_for(lambda: 1 <= len(connected(demo_server)) <= 2)
            assert len(connected(demo_server)) <= 2
            tabs.append(tab)

        # 第 7 个标签页能正常渲染正文并完成 api/papers 请求，不被 HTTP/1.1 6 连接池卡死
        seventh = tabs[-1]
        assert seventh.locator(".doc-root > .row").count() > 0
        papers_count = seventh.evaluate(
            "fetch('api/papers').then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then((d) => d.papers.length)"
        )
        assert papers_count >= 1
        active_ids = {c["id"] for c in connected(demo_server)}
        assert 1 <= len(active_ids) <= 2
        assert first_id not in active_ids

        # 激活并操作已让出 SSE 的第 1 个标签页，应立刻自动重连且可响应遥控指令，同时总数仍 <= 2
        first.bring_to_front()
        first.locator("#wbar").click(position={"x": 12, "y": 12})
        wait_for(lambda: first_id in {c["id"] for c in connected(demo_server)} and len(connected(demo_server)) <= 2)
        reply = send_command(demo_server, "layout", client=first_id)
        assert reply["client"] == first_id
        assert reply["result"]["client"] == first_id
        assert len(connected(demo_server)) <= 2

        # 对活跃标签页派发 pagehide（Safari BFCache 离开），服务端连接应立刻注销
        first.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))")
        wait_for(lambda: first_id not in {c["id"] for c in connected(demo_server)})
        assert len(connected(demo_server)) <= 2
        assert not errors, errors
    finally:
        ctx.close()


def test_desktop_root_viewport_desk_resize_observer_and_dpr_event(demo_server, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto(demo_server)
        page.wait_for_selector(".win .doc-root > .row")

        # 桌面端 html/body 铺满视口，且背景色均为 --desk
        geom = page.evaluate("""() => {
            const probe = document.createElement('div');
            probe.style.background = 'var(--desk)';
            document.body.appendChild(probe);
            const deskColor = getComputedStyle(probe).backgroundColor;
            probe.remove();
            const html = document.documentElement;
            const body = document.body;
            return {
                iw: window.innerWidth, ih: window.innerHeight,
                htmlW: html.clientWidth, htmlH: html.clientHeight,
                bodyW: body.clientWidth, bodyH: body.clientHeight,
                deskColor,
                htmlBg: getComputedStyle(html).backgroundColor,
                bodyBg: getComputedStyle(body).backgroundColor,
            };
        }""")
        assert (geom["htmlW"], geom["htmlH"]) == (1440, 900)
        assert (geom["bodyW"], geom["bodyH"]) == (1440, 900)
        assert geom["bodyBg"] == geom["deskColor"]
        assert geom["htmlBg"] == geom["deskColor"]

        # 模拟 Safari 全屏/外接屏热插拔：不派发 window.resize，仅改变 body / #desk 容器尺寸
        before = page.evaluate("""() => {
            const desk = document.querySelector('#desk');
            const wins = [...document.querySelectorAll('.ws:not(.off) > .win')].map((el) => ({
                id: el.dataset.id, left: el.offsetLeft, top: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight,
            }));
            return { deskW: desk.clientWidth, deskH: desk.clientHeight, wins };
        }""")
        assert before["deskW"] == 1440
        assert max(w["left"] + w["w"] for w in before["wins"]) > 1300

        page.evaluate("""() => {
            document.body.style.width = '960px';
            document.body.style.height = '640px';
        }""")
        wait_until(
            page,
            "(() => { const d = document.querySelector('#desk'); const ws = [...document.querySelectorAll('.ws:not(.off) > .win')];"
            " return d.clientWidth === 960 && ws.length > 0 && Math.max(...ws.map((e) => e.offsetLeft + e.offsetWidth)) <= 952; })()",
        )
        after = page.evaluate("""() => {
            const desk = document.querySelector('#desk');
            const wins = [...document.querySelectorAll('.ws:not(.off) > .win')].map((el) => ({
                id: el.dataset.id, left: el.offsetLeft, top: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight,
            }));
            return { deskW: desk.clientWidth, deskH: desk.clientHeight, wins };
        }""")
        assert after["deskW"] == 960 and after["deskH"] == 640 - 34
        right_edge = max(w["left"] + w["w"] for w in after["wins"])
        bottom_edge = max(w["top"] + w["h"] for w in after["wins"])
        # GAP_OUT = 10px：平铺窗口应严格贴合新的 #desk 边界，不溢出也不停留在旧宽度
        assert abs(right_edge - (after["deskW"] - 10)) <= 2
        assert abs(bottom_edge - (after["deskH"] - 10)) <= 2

        # 跨屏 devicePixelRatio 变化（1x → 2x → 1x）时发出 'dpr' 事件并重挂监听
        page.evaluate("""() => {
            document.body.style.width = '';
            document.body.style.height = '';
            window.__dprs = [];
            Tiling.env.on('dpr', (v) => window.__dprs.push(v));
        }""")
        cdp = ctx.new_cdp_session(page)
        cdp.send("Emulation.setDeviceMetricsOverride", {
            "width": 1280, "height": 800, "deviceScaleFactor": 2, "mobile": False,
        })
        wait_until(page, "window.__dprs.includes(2)")
        cdp.send("Emulation.setDeviceMetricsOverride", {
            "width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False,
        })
        wait_until(page, "window.__dprs.length >= 2 && window.__dprs[window.__dprs.length - 1] === 1")
        assert page.evaluate("window.__dprs") == [2, 1]
        assert not errors, errors
    finally:
        ctx.close()
