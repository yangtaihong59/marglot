"""浏览器端：界面遥控（static/shell/remote.js，DESIGN.md §10）。页面经 SSE 收指令、执行后应答：
layout 回读、open（dwindle 开窗）、goto（中英两侧对应句高亮，--pdf 时 PDF 也定位）、workspace（绑定论文并按首次打开的版面开窗）、
view / focus / close，以及页面执行失败时的报错。用 test_ui_pdf 的 demo 稿件（fill-nn 段中英各 9 句、按句序对应）。"""

from __future__ import annotations

import json
import shutil
import time
import urllib.error
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from conftest import wait_until  # noqa: E402
from test_ui_pdf import COVERS, W1, demo_url, open_demo  # noqa: E402,F401 - demo_url 是夹具（test_ui_pdf 的 demo 稿件）

pytestmark = pytest.mark.skipif(not shutil.which("pdflatex"), reason="需要 pdflatex 编译 demo 稿件")


def base(url: str) -> str:
    return url.split("?")[0]


def command(url: str, action: str, **args) -> dict:
    """POST /api/ui/command（与 marglot ui 相同），返回页面的结果；失败时抛 HTTPError。"""
    body = json.dumps({"action": action, "args": args}).encode()
    request = urllib.request.Request(base(url) + "api/ui/command", data=body, method="POST",
                                     headers={"X-Paper-Review": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(request, timeout=30).read())["result"]


def connected(url: str) -> list[dict]:
    return json.loads(urllib.request.urlopen(base(url) + "api/ui/clients", timeout=10).read())["clients"]


def windows(layout: dict, n: int) -> dict:
    ws = next(w for w in layout["workspaces"] if w["n"] == n)
    return {w["id"]: w for w in ws["windows"]}


def test_remote_open_goto_workspace_layout(demo_url, browser):  # noqa: F811 - demo_url 是导入的夹具
    ctx, page, errors = open_demo(browser, demo_url)
    page.click(f"{W1} .win-tools [data-view=dual]")
    for _ in range(50):
        if connected(demo_url):
            break
        page.wait_for_timeout(100)
    client = connected(demo_url)
    assert len(client) == 1 and client[0]["mode"] == "desk"

    # layout：工作区、窗口、应用、视图、焦点
    lay = command(demo_url, "layout")
    assert lay["client"] == client[0]["id"] and lay["active"] == 1 and lay["focus"] == "w1"
    assert {"doc", "pdf"} <= set(lay["apps"])
    w1 = windows(lay, 1)["w1"]
    assert (w1["app"], w1["pid"], w1["doc"], w1["view"]) == ("doc", "demo", "main", "dual")

    # open：PDF 窗口按 dwindle 切开焦点窗口，获得焦点
    opened = command(demo_url, "open", app="pdf")
    page.wait_for_selector(".win:has(.pdf-app)")
    lay = command(demo_url, "layout")
    ws1 = next(w for w in lay["workspaces"] if w["n"] == 1)
    assert opened == {"window": "w2", "workspace": 1}
    assert ws1["tree"] == {"split": "h", "ratio": 0.5, "a": {"win": "w1"}, "b": {"win": "w2"}} and ws1["focus"] == "w2"
    with pytest.raises(urllib.error.HTTPError) as err:
        command(demo_url, "open", app="nope")
    assert err.value.code == 422 and "没有应用 nope" in json.loads(err.value.read())["detail"]

    # goto：按引文找句（中文找不到再找英文），中英对应句一起高亮；--pdf 时 PDF 上也高亮
    page.wait_for_timeout(1500)   # 等 PDF 载入
    got = command(demo_url, "goto", paper="demo", para="fill-08", quote="Sentence 2 of paragraph 08", pdf=True)
    assert got["window"] == "w1" and got["highlight"]["en"].startswith("Sentence 2 of paragraph 08")
    assert got["highlight"]["zh"].startswith("第08段第2句")
    wait_until(page, f"document.querySelectorAll('{W1} .sent-hit').length > 1")
    covers = lambda lang, needle: page.evaluate(COVERS, [W1, "fill-08", lang, needle])  # noqa: E731
    assert covers("en", "Sentence 2 of") and covers("zh", "第08段第2句") and not covers("zh", "第08段第1句")
    assert not page.evaluate(f"document.querySelector('{W1} .sent-hit.whole')")
    wait_until(page, "document.querySelectorAll('.win:has(.pdf-app) .pdf-hit').length > 0")
    # 第 N 句（中文一侧从 1 数：第 1 句是段首）
    got = command(demo_url, "goto", paper="demo", para="fill-03", sentence=4)
    assert got["highlight"]["zh"].startswith("第03段第1句") and got["highlight"]["en"].startswith("Sentence 1 of paragraph 03")
    page.wait_for_timeout(400)
    covers = lambda lang, needle: page.evaluate(COVERS, [W1, "fill-03", lang, needle])  # noqa: E731
    assert covers("zh", "第03段第1句") and covers("en", "Sentence 1 of")
    with pytest.raises(urllib.error.HTTPError) as err:
        command(demo_url, "goto", paper="demo", para="no-such")
    assert "没有段落 no-such" in json.loads(err.value.read())["detail"]

    # view：只改这个阅读窗口
    assert command(demo_url, "view", window="w1", view="en") == {"window": "w1", "view": "en"}
    assert page.get_attribute(f"{W1} .win-tools [data-view=en]", "aria-pressed") == "true"

    # workspace：切到 2 并绑定论文，空工作区按首次打开的版面开窗（左目录、右阅读，焦点在阅读窗口）
    assert command(demo_url, "workspace", n=2, paper="demo") == {"workspace": 2, "paper": "demo"}
    lay = command(demo_url, "layout")
    ws2 = next(w for w in lay["workspaces"] if w["n"] == 2)
    apps = {w["id"]: w["app"] for w in ws2["windows"]}
    assert lay["active"] == 2 and ws2["paper"] == "demo" and sorted(apps.values()) == ["doc", "toc"]
    assert apps[ws2["focus"]] == "doc" and apps[ws2["tree"]["a"]["win"]] == "toc"
    assert page.evaluate("Tiling.state.active") == 2

    # focus：窗口在别的工作区时先切过去；close：关窗
    assert command(demo_url, "focus", window="w2") == {"window": "w2", "workspace": 1}
    assert command(demo_url, "close", window="w2") == {"closed": "w2"}
    assert "w2" not in windows(command(demo_url, "layout"), 1)

    # close-workspace：关掉整个工作区（窗口与论文绑定），应答关掉的窗口数；页面给撤销提示；空工作区关 0 个
    assert command(demo_url, "close-workspace", n=2) == {"workspace": 2, "closed": 2}
    ws2 = next(w for w in command(demo_url, "layout")["workspaces"] if w["n"] == 2)
    assert ws2["windows"] == [] and ws2["paper"] is None
    assert "已关闭工作区 2（2 个窗口）" in page.inner_text("#toast")
    assert command(demo_url, "close-workspace", n=2) == {"workspace": 2, "closed": 0}
    assert not errors, errors

    # 页面关掉后不再列出，指令报“没有已连接的页面”
    ctx.close()
    for _ in range(50):
        if not connected(demo_url):
            break
        time.sleep(0.1)
    with pytest.raises(urllib.error.HTTPError) as err:
        command(demo_url, "layout")
    assert err.value.code == 404
