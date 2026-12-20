"""内置插件 lang-profiles：语言档案（钩子 ``lang.profile``）。内置 zh、en、es 三种语言。

档案是声明性数据，核心只认钩子，不认语言名；稿件声明的语言没有档案时，核心用代码本身作最小档案。
字段：
- name / native：英文名 / 本语言自称；label / short：界面里的中文名（“西班牙文”）与一字简称（“西”，语言选择按钮用）；html_lang：HTML lang 属性；script：书写系统（han / latin）；
- count：字数口径（chars 按字、words 按词）；sentence：断句规则名（cjk / latin）；
- diff_tokens：改动对比的分词（char / word）；number：数字写法（plain / comma-thousands / dot-thousands）；
- term_match：术语匹配（substring / word-boundary）；engine：LaTeX 引擎偏好（xelatex / pdflatex）。
"""

from __future__ import annotations

from ..plugins import Plugin, PluginContext

PROFILES = {
    "zh": {"name": "Chinese", "native": "中文", "label": "中文", "short": "中", "html_lang": "zh-CN", "script": "han", "count": "chars", "sentence": "cjk",
           "diff_tokens": "char", "number": "plain", "term_match": "substring", "engine": "xelatex"},
    "en": {"name": "English", "native": "English", "label": "英文", "short": "英", "html_lang": "en", "script": "latin", "count": "words", "sentence": "latin",
           "diff_tokens": "word", "number": "comma-thousands", "term_match": "word-boundary", "engine": "pdflatex"},
    "es": {"name": "Spanish", "native": "Español", "label": "西班牙文", "short": "西", "html_lang": "es", "script": "latin", "count": "words", "sentence": "latin",
           "diff_tokens": "word", "number": "dot-thousands", "term_match": "word-boundary", "engine": "pdflatex"},
}


def _setup(ctx: PluginContext) -> None:
    ctx.add_hook("lang.profile", lambda: {code: dict(profile) for code, profile in PROFILES.items()})


LANG_PROFILES = Plugin(
    name="lang-profiles", display_name="语言档案", category="稿件解析与渲染", version="1", summary="各语言的档案（字数口径、断句、分词、数字写法、术语匹配、引擎偏好）；内置中文、英文、西班牙文",
    setup=_setup,
)
