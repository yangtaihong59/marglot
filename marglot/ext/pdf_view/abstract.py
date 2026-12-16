"""按版面提取可追溯的候选原句。只有明确的节标题或句式才用于分类。"""
from __future__ import annotations

import re
from itertools import groupby

FIELDS = ("question", "method", "conclusion", "limitations", "relation")
EXTRACT_VERSION = 2
_HEADINGS = {
    "question": r"objectives?|research questions?|研究目的|研究问题",
    "method": r"(?:materials and )?methods?|methodology|研究方法|方法",
    "conclusion": r"conclusions?|结论",
    "results": r"results?|研究结果|结果",
    "limitations": r"limitations?|future work|局限性|未来工作",
    "abstract": r"abstract|摘要",
}
_TITLE = re.compile(
    r"^(?:(?:[0-9]+(?:\.[0-9]+)*|[IVX]+)\.?\s+)?(?:"
    + "|".join(f"(?P<{key}>{pattern})" for key, pattern in _HEADINGS.items())
    + r")(?:\s*[.:：。—–-]\s*|$)", re.I)
_RULES = {
    "limitations": r"\b(?:limitations? (?:of|is|are)|limited to|future work (?:will|should|may)|we did not)\b|局限|未来工作",
    "conclusion": r"\b(?:results? (?:show|demonstrate|indicate)s?|we (?:found|conclude|demonstrate)|"
                  r"our findings suggest)\b|实验表明|结果表明|我们发现",
    "method": r"\b(?:we (?:propose|use|develop|present|compare|implement)|our (?:method|approach|algorithm)|"
              r"(?:the|our) model (?:combines|uses|employs))\b|本文提出|我们采用|本研究采用",
    "question": r"\b(?:the (?:purpose|objective|aim) of|we (?:study|investigate|address|aim)|this study aims)\b|研究旨在|本文研究",
}


def _paragraphs(words):
    """跨块换行只在同一阅读流且有续行信号时保留。单独标题只关联其同栏下方的紧邻文字。"""
    titles = []
    for run in words.runs():
        lines = []
        for line, group in groupby(run, key=lambda word: word[1]):
            row = list(group)
            text = " ".join(w[0] for w in row)
            first = row[0]
            title = _TITLE.match(text)
            if title and title.end() == len(text):
                titles.append((title.lastgroup, first))
                continue
            section = title.lastgroup if title else None
            if title:
                text = text[title.end():]
            elif titles:
                for i in range(len(titles) - 1, -1, -1):
                    kind, prev = titles[i]
                    height = max(first[5] - first[3], prev[5] - prev[3])
                    if 0 < first[3] - prev[3] < 3 * height and abs(first[2] - prev[2]) < .05:
                        section = kind
                        titles.pop(i)
                        break
            if lines and not section:
                prev_line, label, prev_text = lines[-1]
                same_block = words.blocks[prev_line] == words.blocks[line]
                continuation = (text[0].islower() or prev_text.endswith((",", "-"))
                                or (same_block and "一" <= text[0] <= "鿿"))
                if not prev_text.endswith((".", "!", "?", "。", "！", "？")) and continuation:
                    join = prev_text[:-1] if prev_text.endswith("-") else prev_text + " "
                    lines[-1] = (line, label, join + text)
                    continue
            lines.append((line, section, text))
        for _, section, sentence in lines:
            yield section, sentence


def extract(pages) -> dict:
    best = {}
    first = None
    for page, words in enumerate(pages, 1):
        for section, paragraph in _paragraphs(words):
            for index, sentence in enumerate(re.split(r"(?<=[.!?])\s+|(?<=[。！？])\s*", paragraph)):
                quote = sentence.strip()
                if (not quote.endswith((".", "?", "!", "。", "！", "？")) or not 8 <= len(quote) <= 600
                        or "|" in quote or (len(quote.split()) < 3 and not re.search("[一-鿿]", quote))):
                    continue
                if first is None:
                    first = dict(field="excerpt", page=page, quote=quote)
                if index == 0 and section and section != "abstract":
                    key, score = ("conclusion", 2) if section == "results" else (section, 3)
                else:
                    key = next((k for k, pattern in _RULES.items() if re.search(pattern, quote, re.I)), None)
                    score = 1
                if key and score > best.get(key, (0,))[0]:
                    best[key] = score, dict(field=key, page=page, quote=quote)
    fields = {key: best[key][1]["quote"] if key in best else "" for key in FIELDS}
    citations = [best[key][1] for key in FIELDS if key in best]
    if not citations and first:
        citations.append(first)
    notice = ("按节标题与原句摘取，未判断与本文的关系。空白项待 Agent 核查。"
              if citations else "未找到可靠完整原句，请核对文字层或安装 pdftotext。已登记 Agent 摘要任务。")
    return dict(kind="extract", pending=True, sources=citations, notice=notice, **fields)


def agent_summary(data, pages, locate) -> dict:
    fields = {key: data.get(key, "") for key in FIELDS}
    if not all(isinstance(v, str) and len(v) <= 8000 for v in fields.values()) or not any(fields.values()):
        raise ValueError("请填写摘要字段")
    sources = data.get("sources", [])
    if not isinstance(sources, list) or len(sources) > 50:
        raise ValueError("摘要来源格式无效")
    clean = []
    for src in sources:
        if not isinstance(src, dict) or src.get("field") not in FIELDS:
            raise ValueError("摘要来源需指定字段")
        page, quote = src.get("page"), src.get("quote")
        if (type(page) is not int or page < 1 or not isinstance(quote, str) or not 0 < len(quote) <= 4000
                or locate(pages, quote, page)["location"] == "missing"):
            raise ValueError("摘要引文未在原件指定页找到")
        clean.append(dict(field=src["field"], page=page, quote=quote))
    return dict(kind="agent", pending=False, sources=clean, **fields,
                notice="Agent 提交的摘要，空白项尚未提供。" + ("" if clean else "未附原文页码和引文。"))
