"""读取稿件导言区（shared/macros.tex、lang-*.tex 等）的宏定义。

只展开“安全”的宏：宏体不含条件、\\csname、\\def 等 TeX 编程原语。其余宏保持未知，
由渲染器以可见源码显示，绝不静默丢弃。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .texutil import ALIASABLE_ENVS, TexError, match_brace, read_optional, skip_ws, uncomment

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
    """解析 \\newcommand 系列与简单 \\def、\\DeclareMathOperator 定义。

    写在别的宏体里的定义（如 ``\\renewcommand{\\bibliography}[1]{\\renewcommand{\\emph}[1]{\\textit{##1}}…}``）
    只在外层宏被调用时才生效，这里跳过，不覆盖导言区的顶层定义。"""
    text = uncomment(text)
    found: list[Macro] = []
    bodies: list[tuple[int, int]] = []  # 已收的宏体范围

    def nested(pos: int) -> bool:
        return any(start < pos < end for start, end in bodies)

    for match in DEFINE.finditer(text):
        if nested(match.start()):
            continue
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
            bodies.append((j, end))
            found.append(Macro(name, nargs, default, text[j + 1 : end - 1], source))
        except (TexError, ValueError):
            continue
    for match in re.finditer(r"\\def\s*\\([A-Za-z@]+)\s*\{", text):
        if nested(match.start()):
            continue
        try:
            end = match_brace(text, match.end() - 1)
        except TexError:
            continue
        found.append(Macro(match[1], 0, None, text[match.end() : end - 1], source))
    for match in re.finditer(r"\\DeclareMathOperator\*?\s*\{\\([A-Za-z]+)\}\s*\{", text):
        if nested(match.start()):
            continue
        try:
            end = match_brace(text, match.end() - 1)
        except TexError:
            continue
        found.append(Macro(match[1], 0, None, r"\operatorname{" + text[match.end() : end - 1] + "}", source))
    return found


@dataclass
class UserEnv:
    """\\newenvironment 定义的普通环境：渲染时把开始、结束代码按参数展开后包住正文。"""
    name: str
    nargs: int
    default: str | None
    begin: str
    end: str

    @property
    def safe(self) -> bool:
        code = self.begin + self.end
        return not UNSAFE.search(code) and all(int(m[1]) <= self.nargs for m in re.finditer(r"#([1-9])", code))

    @property
    def signature(self) -> str:
        return "o" + "m" * (self.nargs - 1) if self.default is not None else "m" * self.nargs

    def expand(self, args: list[str | None]) -> tuple[str, str]:
        values = [self.default if value is None else value for value in args]
        # 单次替换，避免实参里的 #1 被后续替换再次展开。
        def substitute(code: str) -> str:
            return re.sub(r"#([1-9])", lambda m: values[int(m[1]) - 1] or "", code)

        return substitute(self.begin), substitute(self.end)


def parse_user_envs(text: str) -> dict[str, UserEnv]:
    """解析全部 \\newenvironment / \\renewenvironment 定义（含表格、列表包装环境）。"""
    text = uncomment(text)
    found: dict[str, UserEnv] = {}
    for match in ENV_DEFINE.finditer(text):
        try:
            j = skip_ws(text, match.end())
            if j >= len(text) or text[j] != "{":
                continue
            end = match_brace(text, j)
            name = text[j + 1 : end - 1].strip()
            nargs_text, i = read_optional(text, end)
            nargs = int(nargs_text) if nargs_text is not None else 0
            if not 0 <= nargs <= 9:
                continue
            default, i = read_optional(text, i) if nargs else (None, i)
            groups = []
            for _ in range(2):
                j = skip_ws(text, i)
                if j >= len(text) or text[j] != "{":
                    raise ValueError
                i = match_brace(text, j)
                groups.append(text[j + 1 : i - 1])
        except (TexError, ValueError):
            continue
        if name:
            found[name] = UserEnv(name, nargs, default, groups[0], groups[1])
    return found


def parse_env_aliases(text: str) -> dict[str, str]:
    """收集表格、列表包装环境的目标，供跨块上下文及旧式表格别名使用。"""
    aliases = {}
    for name, user in parse_user_envs(text).items():
        target = next((m[1].strip() for m in BEGIN_ENV.finditer(user.begin)
                       if m[1].strip() in ALIASABLE_ENVS), None)
        if target is not None:
            aliases[name] = "itemize" if target == "list" else target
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
