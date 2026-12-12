"""金字塔逐级审读：``skeleton zoom`` 按层级把骨架切成块，一块一块读，再把握全局。

- level 0 全文：thesis、问题、各顶层节的 question / answer / takes / gives；
- level 1 一节：问答、接自（takes_from 来源，默认上一个非旁支节）的交出与下一节接过、各段 role + claim + 承接字段、子节 answer；
- level 2 一段：claim、上一段与下一段的 claim、每句 role / rel / link / gist；
- level 3 一段原文：逐句原文（去 LaTeX 噪声）配句号与骨架该句，核对骨架与文字是否一致。

每块顶部一行面包屑只给上层的一句话（主旨 → 所属问题 → 父节 answer → 所在节 answer）。
不给 block 时列出该层全部块的编号与字数；超过约 LIMIT 字的节块按段拆成 ref@1、ref@2…。
"""

from __future__ import annotations

from .blind import LIMIT
from .skeleton import NO_CLAIM, chains, homes_of, link_text, merge_note, outline_text, part_labels, question_text, sources
from .source import Section, plain


def _title(sec: dict) -> str:
    return sec.get("title") or sec.get("ref", "")


def _nodes(skel: dict) -> list[dict]:
    """每节：祖先链、同一父节下的上一节 / 下一节、直接子节。"""
    nodes, kids = [], {}
    for sec, chain in chains(skel):
        parent = chain[-2] if len(chain) > 1 else None
        kids.setdefault(id(parent), []).append(sec)
        nodes.append({"sec": sec, "chain": chain, "parent": parent})
    for n in nodes:
        sib = kids[id(n["parent"])]
        i = next(k for k, s in enumerate(sib) if s is n["sec"])
        n.update(prev=sib[i - 1] if i else None, next=sib[i + 1] if i + 1 < len(sib) else None,
                 children=kids.get(id(n["sec"]), []))
    return nodes


def crumb(skel: dict, chain: list[dict], with_self: bool) -> str:
    """面包屑：主旨 → 所属问题 → 父节 answer（→ 所在节 answer），各只一句。"""
    parts = [f"主旨：{skel.get('thesis') or '—'}"]
    qs = skel.get("questions") or {}
    scope = sorted({q for s in chain for q in s.get("answers") or []})
    if scope:
        parts.append("问题：" + "；".join(f"{q} {question_text(qs.get(q, ''))}".rstrip() for q in scope))
    parts += [f"{_title(s)}：{s['answer']}" for s in (chain if with_self else chain[:-1]) if s.get("answer")]
    return "面包屑：" + " → ".join(parts) + "\n"


def _para_line(p: dict, labels: dict[str, str]) -> str:
    return f"- [{p.get('role') or '?'}] {p.get('claim') or '—'}（{p.get('id')}）" + \
        (f" ⌂{','.join(homes_of(p))}" if p.get("home") else "") + link_text(p, labels) + outline_text(p, labels) + "\n"


def _qa(s: dict, labels: dict[str, str]) -> str:
    """节的问 / 答 / 接 / 交与 parts、supports（没填的不写）。"""
    return "".join(f"- {k}：{s[f]}\n" for f, k in (("question", "问"), ("answer", "答"), ("takes", "接"), ("gives", "交"))
                   if s.get(f)) + (f"-{outline_text(s, labels)}{link_text(s, labels)}\n" if s.get("parts") or s.get("supports") else "")


def _split(bid: str, head: str, items: list[tuple[str, str]], tail: str) -> list[tuple[str, str, str | None]]:
    """一节的段超过 LIMIT 字时按段拆块，每块重复块头，块尾只放在最后一块。"""
    groups: list[list[tuple[str, str]]] = [[]]
    for it in items:
        if groups[-1] and len(head) + sum(len(line) for _, line in groups[-1]) + len(it[1]) > LIMIT:
            groups.append([])
        groups[-1].append(it)
    out = []
    for k, group in enumerate(groups, 1):
        key = bid if len(groups) == 1 else f"{bid}@{k}"
        part = "" if len(groups) == 1 else f"（第 {k}/{len(groups)} 部分）\n"
        text = head + part + "".join(line for _, line in group) + (tail if k == len(groups) else "")
        out.append((key, text, group[0][0] if group else None))
    return out


def _lead_blocks(skel: dict, sections: list[Section]) -> list[tuple[str, str, str | None]]:
    """每节只看正文各段首句，顺序取自源码。"""
    real = {s.ref: s.paras for s in sections}
    roles = {str(p.get("id")): p.get("role") for s, _ in chains(skel) for p in s.get("paras") or []}
    out = []
    for sec, _ in chains(skel):
        ref = sec.get("ref", "")
        lines = [f"# {_title(sec)}（{ref}）", f"- 问：{sec.get('question') or '—'}", ""]
        first = None
        for p in real.get(ref, []):
            if roles.get(p.id) not in NO_CLAIM and not p.is_float and (sents := p.sentences()):
                if p.id in roles:
                    first = first or p.id
                lines.append(f"〔{p.id}〕{plain(sents[0])}")
        lines += ["", "只读上面各段首句，能否串成本节的论证？串不起来的段缺主题句。"]
        out.append((ref, "\n".join(lines) + "\n", first))
    return out


def blocks(skel: dict, sections: list[Section], level: int, *, ends: bool = False,
           story_text: str | None = None, leads: bool = False,
           merged: dict[str, list[str]] | None = None) -> list[tuple[str, str, str | None]]:
    """该层全部块 [(编号, 文本, 首个下钻段号)]。level 0 只有一块“全文”，1 以节 ref 编号，2、3 以段编号。"""
    nodes = _nodes(skel)
    labels = part_labels(skel)
    if level == 0:
        qs = skel.get("questions") or {}
        story_block = "未写 story.md\n" if story_text is None else f"主旨文件（story.md）：\n{story_text}\n"
        lines = [f"# 全文\n{story_block}主旨：{skel.get('thesis') or '—'}{outline_text(skel, labels)}\n"]
        lines += [f"- {k} {question_text(v)}\n" for k, v in qs.items()]
        for n in nodes:
            if n["parent"] is None:
                s = n["sec"]
                lines.append(f"## {_title(s)}\n" + _qa(s, labels))
                if not (s.get("question") or s.get("answer")):  # 自身无问答、只有子节的顶层节：列子节的问答
                    lines += [f"### {_title(c)}\n" + _qa(c, labels) for c in n["children"]]
        return [("全文", "".join(lines), None)]
    if level == 1:
        if leads:
            return _lead_blocks(skel, sections)
        out, src = [], sources(skel)
        for n in nodes:
            s = n["sec"]
            head = crumb(skel, n["chain"], False) + f"# {_title(s)}（{s.get('ref', '')}）\n" + _qa(s, labels)
            for x in src.get(id(s), []):
                if not x["name"]:
                    continue
                label = x["name"] if x["sec"] is not None else labels.get(x["name"], x["name"])
                detail = f"：{x['gives'] or '—'}" if label != f"{x['name']} {x['gives']}" else ""
                head += f"- 接自 {label}{detail}\n"
            if s.get("branch"):
                head += "- 旁支（不参与节间接力）\n"
            tail = "".join(f"- 子节 {_title(c)}：{c.get('answer') or '—'}\n" for c in n["children"])
            if n["next"] is not None:
                tail += f"- 下一节 {_title(n['next'])} 接过：{n['next'].get('takes') or '—'}\n"
            out += _split(s.get("ref", ""), head, [(str(p.get("id")), _para_line(p, labels)) for p in s.get("paras") or []], tail)
        return out
    real = {p.id: p for sec in sections for p in sec.paras}
    flat = [(p, n) for n in nodes for p in n["sec"].get("paras") or []]
    out = []
    for i, (p, n) in enumerate(flat):
        pid = str(p.get("id"))
        text = crumb(skel, n["chain"], True) + f"# {pid}（{_title(n['sec'])}）\n" + _para_line(p, labels)
        if srcs := (merged or {}).get(pid):
            text += merge_note(srcs) + "\n"
        sents = p.get("sentences") or []
        tag = lambda s: "|".join(x for x in (s.get("role") or "?", s.get("rel")) if x)  # noqa: E731
        if level == 2:
            for label, j in (("上一段", i - 1), ("下一段", i + 1)):
                if 0 <= j < len(flat):
                    text += f"- {label} {flat[j][0].get('id')}：{flat[j][0].get('claim') or '—'}\n"
            text += "".join(f"  {k}. [{tag(s)}] {s.get('gist') or s.get('hint') or '—'}{link_text(s, labels)}\n"
                            for k, s in enumerate(sents, 1))
        else:
            if p.get("planned"):
                text += "（待写，尚无正文）\n"
            for k, raw in enumerate(real[pid].sentences() if pid in real and not p.get("planned") else [], 1):
                sentence = plain(raw)
                if ends and len(sentence) > 28:
                    sentence = f"{sentence[:14]}…{sentence[-14:]}"
                text += f"〔{k}〕{sentence}\n"
                if k <= len(sents):
                    text += f"    骨架：[{tag(sents[k - 1])}] {sents[k - 1].get('gist') or '—'}{link_text(sents[k - 1], labels)}\n"
        out.append((pid, text, pid))
    return out


def zoom(skel: dict, sections: list[Section], level: int, block: str | None = None, *, ends: bool = False,
         story_text: str | None = None, leads: bool = False, merged: dict[str, list[str]] | None = None,
         full: bool = False) -> tuple[str, dict]:
    """返回正文和下一块的选择器。目录使用实际拆块号。"""
    if level == 0 and block is None and not full:
        level = 1
    items = blocks(skel, sections, level, ends=ends and block is not None, story_text=story_text, leads=leads, merged=merged)
    if block is None and level == 0:
        return items[0][1], {}
    if block is None:
        text = f"level {level}：{len(items)} 块（编号 字数）\n" + "".join(f"{b} {len(t)}\n" for b, t, _ in items)
        return text, dict(level=level, block=items[0][0], ends=ends or None, leads=leads or None) if items else {}
    for b, text, pid in items:
        if b == block:
            if pid and level < 3:
                return text, dict(level=level + 1, block=pid)
            if level == 3 and ends:
                return text, dict(level=3, block=pid)
            return text, {}
    raise KeyError(f"level {level} 没有块 {block}（不给 --block 可列出全部块）")
