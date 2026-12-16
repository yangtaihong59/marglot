"""只读示例。不会自动启用，也不访问真实数据。"""

from __future__ import annotations

from marglot.plugins import Plugin, PluginContext


def resolve(registry, link: dict) -> dict:
    pid = registry.paper(link["paper"]).id
    if link.get("revision", "1") != "1":
        raise ValueError("示例版本已失效")
    return dict(link, paper=pid)


def setup(ctx: PluginContext) -> None:
    ctx.add_link(
        "sdk-demo",
        title="插件示例",
        path=("paper",),
        query=("revision",),
        version_field="revision",
        resolve=resolve,
        describe_object=lambda registry, link: dict(preview="只读示例"),
    )
    ctx.add_script("static/shell/apps/sdk-demo.js")

    def routes(app, services):
        @app.get("/api/sdk-demo")
        def info():
            return {"version": "1", "title": "只读示例"}

    ctx.add_routes(routes)


PLUGIN = Plugin("sdk-demo", "1.0", "显示论文编号的只读窗口", setup, default=False)
