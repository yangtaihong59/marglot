"""内置插件 floats：图表浮动体移到段落逻辑位置（首次引用之后或稿件声明的锚点；LaTeX/PDF 不变）。

钩子 ``doc.rows``（行变换）。配置沿用 config.toml 的 ``floats = "logical" | "source"`` 与 ``float_prefix_rule``
（``[defaults]`` 或 ``[[papers]]``，经 ``PaperConfig.settings`` 读取）。关闭后各行按源码顺序；
前端（文档扩展 static/shell/ext/floats.js）的“图表位置”设置与“PDF 中位于…”说明一并消失。
"""

from __future__ import annotations

from ...plugins import Plugin, PluginContext
from . import relocate as floats


def options(paper) -> tuple[str, bool]:
    """(floats, float_prefix_rule)；floats 只能是 logical 或 source。"""
    settings = getattr(paper, "settings", {}) or {}
    mode = settings.get("floats", "logical")
    if mode not in ("logical", "source"):
        raise ValueError(f"floats 只能是 logical 或 source：{mode}")
    return mode, bool(settings.get("float_prefix_rule", True))


def transform_rows(pipe, rows, item_of):
    paper, doc = pipe.paper, pipe.doc
    mode, prefix_rule = options(paper)
    if mode != "logical":
        for index, row in enumerate(rows):
            row["source_order"] = index
        return rows, []
    master = "zh" if "zh" in doc.langs() else doc.langs()[0]
    rows, warnings = floats.relocate(rows, item_of, master, prefix_rule)
    floats.recompute_sections(rows)
    return rows, warnings


def _setup(ctx: PluginContext) -> None:
    ctx.add_hook("doc.rows", transform_rows)


FLOATS = Plugin(
    name="floats", display_name="图表位置", category="稿件解析与渲染", version="1", summary="图表浮动体按段落逻辑位置显示（可在设置里切回 LaTeX 源码位置）",
    setup=_setup, requires=("source-latex",),
)
