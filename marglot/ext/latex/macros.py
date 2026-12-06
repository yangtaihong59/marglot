"""读取稿件导言区（shared/macros.tex、lang-*.tex 等）的宏定义。

只展开“安全”的宏：宏体不含条件、\\csname、\\def 等 TeX 编程原语。其余宏保持未知，
由渲染器以可见源码显示，绝不静默丢弃。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .texutil import TABULAR_ENVS, TexError, match_brace, read_optional, skip_ws, uncomment

DEFINE = re.compile(r"\\(newcommand|renewcommand|providecommand|DeclareRobustCommand)\*?\s*")
ENV_DEFINE = re.compile(r"\\(?:newenvironment|renewenvironment)\*?\s*")
BEGIN_ENV = re.compile(r"\\begin\s*\{([^{}]+)\}")
UNSAFE = re.compile(
    r"\\(?:if[A-Za-z]*|else|fi|csname|endcsname|expandafter|def|gdef|edef|xdef|let|global|detokenize"
    r"|makeatletter|makeatother|PackageError|begingroup|endgroup|@[A-Za-z]+|noexpand|futurelet"
    r"|afterassignment|relax|setbox|savebox|usebox|sbox|colorbox)(?![A-Za-z])"
)


@dataclass
class Macro:
    name: str
    nargs: int
    default: str | None
    body: str
    source: str

    @property
    def safe(self) -> bool:
        return not UNSAFE.search(self.body)

    def expand(self, args: list[str]) -> str:
        body = self.body
        # 从高位到低位替换，避免 #1 吞掉 #10。
        for index in range(len(args), 0, -1):
            body = body.replace(f"#{index}", args[index - 1])
        return body


def parse_definitions(text: str, source: str) -> list[Macro]:
    """解析 \\newcommand 系列与简单 \\def、\\DeclareMathOperator 定义。"""
    text = uncomment(text)
    found: list[Macro] = []
    for match in DEFINE.finditer(text):
        i = match.end()
        try:
            if text.startswith("{", i):
                end = match_brace(text, i)
                name_part = text[i + 1 : end - 1].strip()
                i = end
            else:
                m = re.match(r"\\([A-Za-z@]+|.)", text[i:])
                if not m:
                    continue
                name_part = "\\" + m[1]
                i += m.end()
            if not name_part.startswith("\\"):
                continue
            name = name_part[1:]
            nargs_text, i = read_optional(text, i)
            nargs = int(nargs_text) if nargs_text and nargs_text.strip().isdigit() else 0
            default, i = read_optional(text, i) if nargs else (None, i)
            j = skip_ws(text, i)
            if j >= len(text) or text[j] != "{":
                continue
            end = match_brace(text, j)
            found.append(Macro(name, nargs, default, text[j + 1 : end - 1], source))
        except (TexError, ValueError):
            continue
    for match in re.finditer(r"\\def\s*\\([A-Za-z@]+)\s*\{", text):
        try:
            end = match_brace(text, match.end() - 1)
        except TexError:
            continue
        found.append(Macro(match[1], 0, None, text[match.end() : end - 1], source))
    for match in re.finditer(r"\\DeclareMathOperator\*?\s*\{\\([A-Za-z]+)\}\s*\{", text):
        try:
            end = match_brace(text, match.end() - 1)
        except TexError:
            continue
        found.append(Macro(match[1], 0, None, r"\operatorname{" + text[match.end() : end - 1] + "}", source))
    return found


def parse_tabular_envs(text: str) -> dict[str, str]:
    """解析 \\newenvironment / \\renewenvironment：开始代码含 \\begin{X}（X 属 TABULAR_ENVS）时记为 X 的别名。"""
    text = uncomment(text)
    aliases: dict[str, str] = {}
    for match in ENV_DEFINE.finditer(text):
        i = match.end()
        try:
            j = skip_ws(text, i)
            if j >= len(text) or text[j] != "{":
                continue
            end = match_brace(text, j)
            name = text[j + 1 : end - 1].strip()
            if not name:
                continue
            nargs_text, i = read_optional(text, end)
            nargs = int(nargs_text) if nargs_text and nargs_text.strip().isdigit() else 0
            _, i = read_optional(text, i) if nargs else (None, i)
            j = skip_ws(text, i)
            if j >= len(text) or text[j] != "{":
                continue
            end = match_brace(text, j)
            begin_code = text[j + 1 : end - 1]
            # 确认结束代码组存在，跳过残缺定义。
            j = skip_ws(text, end)
            if j >= len(text) or text[j] != "{":
                continue
            match_brace(text, j)
        except (TexError, ValueError):
            continue
        target = next((m[1].strip() for m in BEGIN_ENV.finditer(begin_code) if m[1].strip() in TABULAR_ENVS), None)
        if target is not None:
            aliases[name] = target
        else:
            aliases.pop(name, None)
    return aliases


def katex_macros(macros: dict[str, Macro]) -> dict[str, str]:
    """导出给 KaTeX 的宏表（只含无可选参数、宏体不含 $ 的安全宏）。"""
    result = {}
    for name, macro in macros.items():
        if not macro.safe or macro.default is not None or "$" in macro.body:
            continue
        if re.search(r"\\(?:begin|end)\{(?:figure|table)", macro.body):
            continue
        result["\\" + name] = macro.body
    return result
