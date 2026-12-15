# SPDX-License-Identifier: MPL-2.0

"""写作倾向窗口与三种提醒。"""

from argparse import Namespace
from contextlib import contextmanager

from fastapi import HTTPException, Request

from ...output import read_step
from ...plugins import Plugin
from ...server import json_body
from ...store import StoreError
from . import cli, memory, sources


@contextmanager
def request_errors():
    try:
        yield
    except StoreError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def routes(app, services):
    registry = services["registry"]
    root = registry.state_root
    url = "/api/papers/{pid}/style"

    @app.get(url)
    def read(pid: str):
        with request_errors():
            return memory.layers(registry.paper(pid), root)

    @app.post(url)
    async def write(pid: str, request: Request):
        op = await json_body(request)
        with request_errors():
            return memory.apply(registry.paper(pid), root, registry.store(pid), op, author=True)

    @app.get(url + "/sources")
    def query(pid: str, id: int | None = None, round: str | None = None, doc: str | None = None,
              para: str | None = None, limit: int | None = None, offset: int = 0, full: bool = False):
        with request_errors():
            return sources.select(registry.store(pid), Namespace(id=id, round=round, doc=doc, para=para,
                                                                  limit=limit, offset=offset), include_replies=full)


def receipt(command, paper, args, round_info):
    if command == "rebuild":
        if any(layer["items"] for layer in memory.layers(paper, args.state_dir).values()):
            step = read_step(args, "style", "show")
            step["arguments"]["paper"] = paper.id
            return {"nextSteps": [step]}
    if (command == "export" and args.status == "open" and args.doc == "all" and not args.include_ai_notes
            and round_info and round_info["submitted_at"]):
        text = memory.render(paper, args.state_dir)
        if text:
            return {"writingStyle": text}
    return {}


def setup(ctx):
    def instructions(cfg, paper):
        # 合并去重和八条限额须一次计算。只在连接时提供，不随批注索引重复发送。
        if "mcp_paper" in ctx.options and paper is ctx.options["mcp_paper"]:
            return memory.render(paper, ctx.options["state_root"], initial=True)
        return ""

    ctx.add_hook("mcp.instructions", instructions)
    ctx.add_hook("cli.receipt", receipt)
    ctx.add_command("style", cli.add_parser, cli.run, group="style", actions=cli.ACTIONS)
    ctx.add_routes(routes)
    ctx.add_script("static/shell/apps/style-memory.js")
    ctx.add_style("static/style-memory.css")


STYLE_MEMORY = Plugin("style-memory", "1", "写作倾向：从已处理批注整理论文和全局写法", setup, display_name="写作倾向", category="写作质量", default=False,
                      capabilities=("write:<论文>/writing-style.yaml 与论文状态目录的锁文件",
                                    "write:$XDG_CONFIG_HOME/marglot/writing-style.yaml 与锁文件（或 --state-dir 下两层）"))
