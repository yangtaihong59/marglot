"""在已登记文档的源文件上扫描静态交叉引用，保留行列和重复引用。"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict

from ...providers import WorktreeProvider
from .auxdata import parse_aux, tex_to_plain
from .pipeline import lang_env
from .rules import user_rules
from .structure import Heading
from .texutil import MATH_ENVS, VERBATIM_ENVS, TexError, match_brace

# 以空格遮掉非正文内容，保留原始偏移和换行。先匹配转义的反斜线、百分号。
_IGNORE = re.compile(
    r"\\\\|\\%|%[^\n]*|\\verb\*?(?P<delimiter>[^\w\s]).*?(?P=delimiter)"
    r"|\\begin\s*\{(?P<literal>"
    + "|".join(map(re.escape, sorted(VERBATIM_ENVS | {"Verbatim"})))
    + r")\}.*?(?:\\end\s*\{(?P=literal)\}|\Z)",
    re.S,
)
_TOKEN = re.compile(
    r"\\(?P<cmd>label|ref|eqref|pageref|autoref|nameref|[cC]ref|[cC]pageref|[vV]ref|subref|"
    r"begin|end|caption|part|chapter|(?:sub){0,2}section)\b\*?\s*(?:\[[^\]]*\]\s*)?\{"
)
_KINDS = {
    "fig": "figure",
    "tab": "table",
    "eq": "equation",
    "sec": "section",
    "chap": "section",
}
_HEADINGS = {"part", "chapter", "section", "subsection", "subsubsection"}


def _scan(text, anchors, section):
    text = _IGNORE.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text)
    starts = [0, *(m.end() for m in re.finditer("\n", text))]
    lines = sorted(anchors)
    stack = []
    events = []
    for match in _TOKEN.finditer(text):
        cmd = match["cmd"]
        try:
            end = match_brace(text, match.end() - 1)
        except TexError:
            continue
        value = text[match.end() : end - 1].strip()
        if cmd == "begin":
            name = value.rstrip("*")
            kind = (
                "equation"
                if value in MATH_ENVS
                else next((k for k in ("figure", "table") if name.endswith(k)), "")
            )
            if kind:
                stack.append({"name": value, "kind": kind, "title": ""})
            continue
        if cmd == "end":
            if value == "document":
                break
            if stack and stack[-1]["name"] == value:
                stack.pop()
            continue
        if cmd in _HEADINGS:
            section = tex_to_plain(value)[:240]
            continue
        if cmd == "caption":
            if stack:
                stack[-1]["title"] = tex_to_plain(value)[:240]
            continue
        pos = match.start()
        line = bisect_right(starts, pos)
        index = bisect_right(lines, line) - 1
        para = anchors[lines[index]] if index >= 0 else None
        snippet = " ".join(text[max(0, pos - 58) : end + 65].split())
        for key in value.split(",") if cmd.lower() in ("cref", "cpageref") else [value]:
            key = key.strip()
            if not key or any(c in key for c in "{}\\"):
                continue
            event = dict(
                label=key,
                command=cmd,
                para=para,
                line=line,
                column=pos - starts[line - 1] + 1,
                section=section,
                context=snippet[:300],
            )
            if cmd == "label":
                event["container"] = stack[-1] if stack else {}
            events.append(event)
    return events, section


def scan(doc, lang, settings):
    """返回语言内的定义、引用和 xr 声明。只读本文件的 aux，不跟随外部文件指令。"""
    provider = WorktreeProvider(doc.root)
    env = lang_env(provider, lang, False, doc, user_rules(settings))
    anchors = defaultdict(dict)
    for item in env.walk.items:
        pid = item.block_id if isinstance(item, Heading) else item.id
        if pid:
            anchors[item.file][item.line] = pid
    base = doc.lang_root(lang)
    aux_path = (
        doc.lang_dir(lang) / doc.build_dir / (doc.stem(lang) + ".aux")
    ).resolve()
    aux = None
    if aux_path.is_relative_to(provider.root) and aux_path.is_file():
        aux = parse_aux(aux_path, follow_inputs=False)
    events = []
    section = ""
    for rel in env.files:
        local = rel.removeprefix(base + "/") if base else rel
        text = provider.read(rel)
        if rel == doc.main(lang):
            start = re.search(r"\\begin\s*\{document\}", text)
            if start:
                text = re.sub(r"[^\n]", " ", text[: start.end()]) + text[start.end() :]
        rows, section = _scan(text, anchors[local], section)
        for row in rows:
            row.update(doc=doc.id, lang=lang, file=rel)
            if row["command"] == "label":
                box = row.pop("container")
                info = aux.labels.get(row["label"]) if aux else None
                kind = box.get("kind") or _KINDS.get(row["label"].partition(":")[0])
                if not kind and info and info.kind != "label":
                    kind = info.kind
                if not kind and row["section"]:
                    kind = "section"
                row.update(
                    kind=kind or "label",
                    number=info.number if info else "",
                    title=box.get("title")
                    or (row["section"] if kind == "section" else "")
                    or (info.title[:240] if info else ""),
                )
            events.append(row)
    stale = bool(aux and any(p.stat().st_mtime > aux.mtime for p in provider.reads))
    for row in events:
        if row.get("number"):
            row["number_status"] = "stale" if stale else "compiled"
    return events, env.externals
