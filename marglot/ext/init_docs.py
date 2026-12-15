"""内置插件 init-docs：把当前（自动猜测或已声明的）文档清单写成 <论文>/paper-review.toml。

- 命令行 ``init-docs``（默认只打印，``--write`` 落盘，已有文件需 ``--force``）；
- HTTP ``GET /api/papers/{pid}/docs/declaration``：只返回文本，网页不写稿件目录；
- 前端：应用“文档管理”里的“生成/查看 paper-review.toml”（static/shell/apps/docs.js）。
清单格式与解析仍在核心 ``marglot.config``（文档注册属于核心）。
"""

from __future__ import annotations

import sys

from .. import config
from ..plugins import McpAction, Plugin, PluginContext

BUILD_HINT = "默认启用 builds 和 block-edit。保存源码会写回 .tex，配置 build 后可自动编译。请先确认稿件可信并核对本机命令。"


def add_parser(sub, add_common) -> None:
    init = sub.add_parser("init-docs", help="把当前（自动猜测的）文档清单写成 <论文>/paper-review.toml")
    add_common(init)
    init.add_argument("--paper", required=True)
    init.add_argument("--write", action="store_true", help="写入文件（默认只打印）")
    init.add_argument("--force", action="store_true", help="已有 paper-review.toml 时覆盖")


def run(cfg, paper, args) -> int:
    text = config.declaration_toml(paper)
    target = paper.dir / config.DECLARATION
    print(f"# {BUILD_HINT}", file=sys.stderr)
    if not args.write:
        print(text)
        print(f"# 写入：python -m marglot init-docs --paper {paper.name} --write", file=sys.stderr)
        return 0
    if target.exists() and not args.force:
        print(f"错误：{target} 已存在（加 --force 覆盖）", file=sys.stderr)
        return 2
    target.write_text(text, encoding="utf-8")
    print(f"已写入 {target}")
    return 0


def routes(app, services) -> None:
    registry = services["registry"]

    @app.get("/api/papers/{pid}/docs/declaration")
    def declaration(pid: str) -> dict:
        """把当前文档清单写成 paper-review.toml 文本（只返回文本，不写文件；用 CLI init-docs --write 落盘）。"""
        paper = registry.paper(pid)
        return {"path": paper.name + "/" + config.DECLARATION, "toml": f"# {BUILD_HINT}\n" + config.declaration_toml(paper),
                "command": f"python -m marglot init-docs --paper {paper.name} --write"}


def _setup(ctx: PluginContext) -> None:
    ctx.add_command("init-docs", add_parser, run, order=60, group="paper", actions={
        "init-docs": McpAction("init-docs(paper) write* 写文档清单，force 覆盖")})
    ctx.add_routes(routes)


INIT_DOCS = Plugin(
    name="init-docs", display_name="文档清单", category="编译与导出", version="1", summary="生成文档清单 paper-review.toml（命令行写入；网页只显示文本）",
    setup=_setup, capabilities=("write:<论文>/paper-review.toml（仅命令行 --write）",),
)
