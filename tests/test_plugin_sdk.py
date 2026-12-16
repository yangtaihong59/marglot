import pytest
from conftest import serve
from examples.sdk_demo import PLUGIN
from marglot.plugins import PluginError
from scripts.check_plugin import inspect_plugin
from test_pdf_evidence import client, HEADERS


def test_sdk_checks():
    result = inspect_plugin([PLUGIN], PLUGIN.name)
    assert result["plugin"]["links"] == ["sdk-demo"]
    with pytest.raises(PluginError, match="版本"):
        inspect_plugin([PLUGIN], PLUGIN.name, expected=2)


def test_sdk_catalog(demo_cfg, tmp_path):
    state = tmp_path / "state"
    for active in (False, True, False, True):
        with client(demo_cfg, state, ("sdk-demo",) if active else (), PLUGIN) as c:
            doc = c.get("/api/sdk").json()
            assert doc["version"] == 1 and "activity.changed" in doc["events"]
            row = next(r for r in doc["plugins"] if r["name"] == "sdk-demo")
            assert bool(row["links"]) == active and bool(row["scripts"]) == active
            assert "extra_tools" not in row and "config" not in row
            assert c.get("/api/sdk-demo").status_code == (200 if active else 404)
            uri = "/api/objects/resolve"
            hit = c.get(uri, params=dict(url="marglot:sdk-demo/demo?revision=1")).json()
            assert hit["ok"] == active
            if active:
                assert hit["ref"]["version"] == {"policy": "pinned", "id": "1"}
                assert c.post(uri, json=hit["ref"], headers=HEADERS).json() == hit
                assert (
                    c.get(
                        uri, params=dict(url="marglot:sdk-demo/demo?revision=2")
                    ).json()["status"]
                    == "stale"
                )
            else:
                assert hit["status"] == "disabled"
    assert not state.exists()


def test_sdk_window(demo_cfg, tmp_path, browser):
    site = client(demo_cfg, tmp_path / "state", ("sdk-demo",), PLUGIN)
    server, thread, base = serve(site.app)
    page = browser.new_page()
    try:
        page.goto(base + "?to=sdk-demo/demo&revision=1")
        page.get_by_text("只读示例 · demo", exact=True).wait_for(timeout=7000)
        page.reload()
        page.get_by_text("只读示例 · demo", exact=True).wait_for(timeout=7000)
    finally:
        page.close()
        server.should_exit = True
        thread.join(5)


def test_agent_discovery_without_browser(demo_cfg, tmp_path):
    state = tmp_path / "state"
    with client(demo_cfg, state, ()) as c:
        sdk = c.get("/api/sdk").json()
        pages = next(row for row in sdk["plugins"] if row["name"] == "pages")
        assert {"pdf_text", "pdf_locate", "pdf_pages"} <= set(pages["services"])
        assert (
            "round.submitted" in sdk["events"] and "round.submitted" in pages["events"]
        )
        assert sdk["hooks"]["doc.reference_pdf"] == "many"
        assert "doc" in {row["kind"] for row in c.get("/api/objects").json()}
        assert c.get(
            "/api/objects/resolve", params=dict(url="marglot:doc/demo/main")
        ).json()["ok"]
        assert not state.exists()
