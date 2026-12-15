"""内置插件 katex：浏览器端用 KaTeX 排数学公式（static/vendor/katex），宏表取自稿件导言区。

- 后端：钩子 ``doc.finish`` 给 /document 响应加 ``katex_macros``（按语言；另加 \\devnum、\\todo 与修订宏）；
- 前端：KaTeX 脚本与样式（作为早期资源注入），文档扩展 static/shell/ext/katex.js 排版。关闭后公式以 TeX 源码显示。
"""

from __future__ import annotations

from ..plugins import Plugin, PluginContext

LANGS = ("zh", "en")


def finish(pipe, envs, payload, katex_macros) -> None:
    katex = {lang: katex_macros(envs[lang].macros) for lang in LANGS}
    for lang in LANGS:
        katex[lang]["\\devnum"] = "\\htmlClass{devnum}{#1}"
        katex[lang]["\\todo"] = "\\htmlClass{todo}{\\text{TODO }#1}"
        for name in ("revadd", "revdel", "revdelblk"):
            katex[lang]["\\" + name] = f"\\htmlClass{{{name}}}{{#1}}"
    payload["katex_macros"] = katex


def _setup(ctx: PluginContext) -> None:
    to_katex = ctx.service("source-latex", "katex_macros")  # 导言区宏 → KaTeX 宏表
    ctx.add_hook("doc.finish", lambda pipe, envs, payload: finish(pipe, envs, payload, to_katex))
    ctx.add_style("static/vendor/katex/katex.min.css", early=True)
    ctx.add_script("static/vendor/katex/katex.min.js", early=True)


KATEX = Plugin(
    name="katex", display_name="公式排版", category="稿件解析与渲染", version="1", summary="KaTeX 公式排版与稿件宏表（关闭后公式显示为 TeX 源码）",
    setup=_setup, requires=("source-latex",),
)
