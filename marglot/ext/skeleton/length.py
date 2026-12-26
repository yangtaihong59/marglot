# SPDX-License-Identifier: MPL-2.0

"""段落字数：正文、图注表注、表格分开计，行间公式按个数计。命令、引用、编号和公式不计词。

中文只计汉字，其他语言计词（与网页字数统计同一套英文词规则）。网页底栏的中文字数把夹杂的英文词也算作 1，与这里不同。
"""

from __future__ import annotations

import re

from .source import MATH_SPAN, braced, plain, uncomment

KINDS = ("text", "caption", "table", "equation")
LETTER = r"A-Za-z0-9\u00C0-\u024F\u1E00-\u1EFF"
WORD = re.compile(rf"[{LETTER}]+(?:[.'’\-][{LETTER}]+)*")
HAN = re.compile(r"[\u3400-\u9fff]")
FLOAT_ENV = re.compile(r"\\begin\{(figure|table)(\*?)\}.*?\\end\{\1\2\}", re.S)
TABULAR = re.compile(r"\\begin\{(tabular\w*)(\*?)\}(.*?)\\end\{\1\2\}", re.S)
CAPTION = re.compile(r"\\caption\*?\s*(?:\[[^\]]*\])?\s*(?=\{)")
NOT_PROSE = re.compile(r"\\(?:begin|end)\{[^{}]*\}(?:\[[^\]]*\])?"
                       r"|\\(?:vspace|hspace|input|include|includegraphics|bibliography\w*)\*?(?:\[[^\]]*\])?\{[^{}]*\}")
LIST_ENV = re.compile(r"\\begin\{(itemize|enumerate|compactitem|compactenum)\*?\}(.*?)\\end\{\1\*?\}", re.S)
MARKS = re.compile(r"\[(?:文献|编号)\]|〔(?:代码)?链接〕")


def words(tex: str, lang: str) -> int:
    text = MARKS.sub(" ", plain(NOT_PROSE.sub(" ", MATH_SPAN.sub(" ", tex))))
    return len((HAN if lang == "zh" else WORD).findall(text))


def count(body: str, lang: str) -> dict[str, int]:
    text = uncomment(body)
    out = dict.fromkeys(KINDS, 0)
    for m in FLOAT_ENV.finditer(text):
        out["caption"] += sum(words(braced(m[0], c.end())[0], lang) for c in CAPTION.finditer(m[0]))
    text = FLOAT_ENV.sub(lambda m: "\n".join(t[0] for t in TABULAR.finditer(m[0])), text)
    for m in TABULAR.finditer(text):
        # 列格式参数不是表中文字
        cells = re.sub(r"^(?:(?:\[[^\]]*\]|\{(?:[^{}]|\{[^{}]*\})*\}))+", "", m[3])
        out["table"] += words(cells.replace("&", " "), lang)
    text = TABULAR.sub(" ", text)
    out["equation"] = sum(not m[0].startswith("\\(") and (m[0].startswith("$$") or m[0][0] != "$")
                          for m in MATH_SPAN.finditer(text))
    out["text"] = words(text, lang)
    return out


def items(body: str, lang: str) -> list[int]:
    """列表段（itemize、enumerate 等）每条的字数，没有列表时为空。"""
    m = LIST_ENV.search(uncomment(body))
    return [words(x, lang) for x in re.split(r"\\item\b", m[2])[1:]] if m else []


def total(counts) -> dict[str, int]:
    counts = list(counts)
    return {k: sum(c[k] for c in counts) for k in KINDS}
