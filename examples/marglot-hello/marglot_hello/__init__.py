"""示例第三方插件 marglot-hello：不改核心，加一个 HTTP 接口、一个命令行子命令和一个事件订阅。

安装（在 examples/marglot-hello 下）：``python -m pip install -e .``；然后在 config.toml 里点名启用：

    [plugins]
    enable = ["hello"]
    [plugins.hello]
    greeting = "你好"

没有点名的已安装插件不会被加载。
"""

from __future__ import annotations

from marglot.plugins import Plugin, PluginContext


def _setup(ctx: PluginContext) -> None:
    greeting = ctx.config.get("greeting", "hello")
    rounds: list[int] = []

    def routes(app, services) -> None:
        @app.get("/api/x-hello")
        def hello() -> dict:
            return {"greeting": greeting, "papers": [p.id for p in services["cfg"].papers], "rounds": rounds}

    def add_parser(sub, add_common) -> None:
        cmd = sub.add_parser("hello", help="示例插件：打印问候")
        add_common(cmd)
        cmd.add_argument("--paper", default=None)

    def run(cfg, paper, args) -> int:
        print(f"{greeting}，{paper.name}")
        return 0

    ctx.add_routes(routes)
    ctx.add_command("hello", add_parser, run, order=80)
    ctx.on("round.submitted", lambda submitted, **kw: rounds.append(submitted["round"]))


PLUGIN = Plugin(name="hello", version="0.1", summary="示例第三方插件：/api/x-hello、hello 命令、订阅 round.submitted",
                setup=_setup, default=False)
