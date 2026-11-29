"""浏览器端：工作/文档切换器（不重启服务）、单语文档固定为该语言、批注按文档分开、提交页按文档分组、
生成 paper-review.toml 的对话框。需要 playwright 与 chromium，缺少时跳过。"""

from __future__ import annotations

import threading
import time

import pytest

from test_multiwork import mini_paper, write

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    import uvicorn

    from paper_review import config as configmod
    from paper_review.server import create_app, server_config

    root = tmp_path_factory.mktemp("multiwork-ui")
    repo = root / "repo"
    repo.mkdir()
    mini_paper(repo, "2030-a")
    mini_paper(repo, "2030-b", letter=False)
    cfg = configmod.load(write(root / "config.toml", f'repo = "{repo}"\n'))
    app = create_app(cfg, "2030-a", root / "state")
    server = uvicorn.Server(server_config(app, "127.0.0.1", 0))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/", repo
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            instance = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"chromium 不可用：{exc}")
        yield instance
        instance.close()


def add_note(page, text: str) -> None:
    page.locator("#doc .row .act-note").first.click(force=True)
    page.fill(".note-editor textarea", text)
    page.keyboard.press("Enter")
    page.wait_for_selector(f".note:has-text('{text}')")


def test_switch_docs_and_works(site, browser):
    url, repo = site
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url + "?paper=2030-a", wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    assert page.input_value("#work-select") == "2030-a"
    options = page.eval_on_selector_all("#doc-select option", "os => os.map(o => o.value)")
    assert options == ["main", "cover_letter"]
    add_note(page, "正文里的批注")

    page.select_option("#doc-select", "cover_letter")
    page.wait_for_url("**doc=cover_letter**")
    page.wait_for_selector("#doc .row")
    assert "doc-mono" in page.evaluate("document.body.className")
    assert page.is_disabled("#view-toggle button[data-view=zh]")
    assert page.evaluate("document.body.classList.contains('view-en')")
    assert page.locator(".note:has-text('正文里的批注')").count() == 0
    add_note(page, "信里的批注")
    assert "提交批注 (2)" in page.inner_text("#submit-round")
    assert "本轮 1" in page.eval_on_selector("#doc-select", "s => s.selectedOptions[0].textContent")

    page.click("#submit-round")
    page.wait_for_selector("#submit-dialog[open]")
    listing = page.inner_text("#submit-list")
    assert "Cover letter（1 条）" in listing and "正文（1 条）" in listing
    page.click("#submit-dialog button[value=cancel]")

    page.click("#settings-btn")
    assert "自动识别" in page.inner_text("#docs-panel")
    page.click("#docs-panel button[data-act=declaration]")
    page.wait_for_selector("#toml-dialog[open]")
    assert 'id = "cover_letter"' in page.input_value("#toml-text")
    page.click("#toml-dialog button[value=cancel]")

    # 新增一篇论文：刷新即出现在切换器里，不用重启服务。
    mini_paper(repo, "2030-c", letter=False)
    page.goto(url + "?paper=2030-a", wait_until="networkidle")
    page.wait_for_selector("#doc .row")
    works = page.eval_on_selector_all("#work-select option", "os => os.map(o => o.value)")
    assert works == ["2030-a", "2030-b", "2030-c"]
    page.select_option("#work-select", "2030-b")
    page.wait_for_url("**paper=2030-b**")
    page.wait_for_selector("#doc .row")
    assert page.locator(".note").count() == 0
    assert not page.is_disabled("#view-toggle button[data-view=zh]")
    assert errors == []
    page.close()
