"""插件 skeleton 的三种“看着不累”的视图数据（不调模型，规则拼接）：

- reading：读稿视图，把骨架拼成一篇短文：全文一段（thesis + 问题），每节一段（本节各段 claim 按段间关系接起来）；
- argument_map：论证地图，节按 answers（含继承）放进各问题列，不专属问题的放“共用 / 铺垫”列，takes / gives 给出节间交接；
- ordered_issues：问题页签，全部问题按 全文 → 节 → 段 → 句 分组、组内按文中顺序。
"""

from __future__ import annotations

from .skeleton import NO_CLAIM, SIGNPOST, as_list, chains, question_text, sources
from .source import Section

# 段 from（与上一段的关系）→ 连接词；“并列”不加
FROM_WORD = {"展开": "具体而言，", "因此": "因此，", "因为": "这是因为", "对比": "相比之下，", "让步": "诚然，",
             "递进": "进一步，", "转折": "但"}
# 没写 from 时按（上一段 role，本段 role）选连接词；* 为任意其他 role；同 role 相接与没列出的不加
ROLE_WORD = {("动机", "方法"): "为此，", ("结果", "分析"): "进一步，", ("方法", "分析"): "进一步，",
             ("*", "总结"): "总之，"}
SHARED = "共用"  # 论证地图里不专属某问题的列


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text[-1:] in "。！？" else text + "。"


def _join(word: str, claim: str) -> str:
    return word + claim if word else claim


def section_text(sec: dict) -> list[dict]:
    """一节自身的段落拼成的句子：[{para, text}]。路标、图表、元信息段不进正文；没有可用段时用本节 answer。"""
    paras = [p for p in sec.get("paras") or [] if p.get("claim") and p.get("role") not in (SIGNPOST, *NO_CLAIM)]
    if not paras:
        first = next((str(p.get("id")) for p in sec.get("paras") or []), None)
        return [{"para": first, "text": _sentence(sec["answer"])}] if sec.get("answer") else []
    out, prev = [], None
    for p in paras:
        role = p.get("role", "")
        if prev is None:
            word = ""
        elif p.get("from"):
            word = FROM_WORD.get(p["from"], "")
        else:
            word = "" if prev == role else ROLE_WORD.get((prev, role)) or ROLE_WORD.get(("*", role), "")
        out.append({"para": str(p.get("id", "")), "text": _sentence(_join(word, p["claim"].strip()))})
        prev = role
    return out


def reading(skel: dict) -> dict:
    """读稿视图：{lead, sections: [{ref, title, depth, parts: [{para, text}]}]}（节按文中顺序，depth 供缩进）。"""
    qs = skel.get("questions") or {}
    lead = _sentence(skel["thesis"]) if skel.get("thesis") else ""
    if qs:
        lead += f"全文回答{'一两三四五六七八九'[len(qs) - 1] if len(qs) < 10 else len(qs)}个问题：{'、'.join(map(question_text, qs.values()))}。"
    return {"lead": lead, "sections": [{"ref": sec.get("ref", ""), "title": sec.get("title") or sec.get("ref", ""),
                                        "depth": len(chain) - 1, "parts": section_text(sec)} for sec, chain in chains(skel)]}


def argument_map(skel: dict) -> dict:
    """论证地图：{columns: [{q, text, cards}], links: [{source, target, text}]}。第一列为“共用 / 铺垫”，其后每个问题一列。

    节的有效问题 = 自身与祖先节 answers 的并集。顶层节、以及有效问题与父节不同的节成为卡片，放进每个有效问题的列
    （没有问题的放共用列）；其余节作为最近卡片的直接子节名列在卡片里。没有 answer、也没有子节名的卡片不画。
    交接：节写了 takes 或来源节（takes_from，默认同一父节下的上一个非旁支节）写了 gives，就从来源节所在卡片连到本节所在卡片；
    来源是问题或全文 parts 时不画。旁支节的卡片标 branch。"""
    qs = skel.get("questions") or {}
    cards: dict[int, dict] = {}   # 节 id → 卡片
    owner: dict[int, dict] = {}   # 节 id → 它所在的卡片
    order: list[dict] = []
    for sec, chain in chains(skel):
        eff = sorted({q for s in chain for q in as_list(s.get("answers"))})
        parent = chain[-2] if len(chain) > 1 else None
        p_eff = sorted({q for s in chain[:-1] for q in as_list(s.get("answers"))})
        if parent is None or eff != p_eff:
            card = {"ref": sec.get("ref", ""), "title": sec.get("title") or sec.get("ref", ""), "answer": sec.get("answer") or "",
                    "para": next((str(p.get("id")) for p in sec.get("paras") or []), None), "cols": eff or [SHARED], "subs": [],
                    "branch": bool(sec.get("branch"))}
            cards[id(sec)] = card
            order.append(card)
        else:
            card = owner[id(parent)]
            if card is cards.get(id(parent)):
                card["subs"].append(sec.get("title") or sec.get("ref", ""))
        owner[id(sec)] = card
    links, src = [], sources(skel)
    for sec, _ in chains(skel):
        for x in src.get(id(sec), []):
            s = x["sec"]
            if s is not None and (sec.get("takes") or x["gives"]) and owner[id(s)] is not owner[id(sec)]:
                links.append({"source": owner[id(s)]["ref"], "target": owner[id(sec)]["ref"], "text": sec.get("takes") or x["gives"]})
    shown = [c for c in order if c["answer"] or c["subs"]]
    columns = [{"q": SHARED, "text": "共用 / 铺垫", "cards": [c for c in shown if SHARED in c["cols"]]}]
    columns += [{"q": q, "text": question_text(t), "cards": [c for c in shown if q in c["cols"]]} for q, t in qs.items()]
    refs = {c["ref"] for c in shown}
    return {"columns": columns, "links": [x for x in links if x["source"] in refs and x["target"] in refs]}


def ordered_issues(skel: dict, issues: list[dict], sections: list[Section]) -> list[dict]:
    """问题页签：每条加 scope（全文 / 节 / 段 / 句）与 where（所在节标题），按 全文 → 节 → 段 → 句、组内文中顺序排列。
    段的顺序取骨架；未写入骨架的正文段排在正文里它前面最近的骨架段之后。"""
    sec_rank, sec_title, para_rank, para_sec = {}, {}, {}, {}
    for k, sec in enumerate(skel.get("sections") or []):
        sec_rank[sec.get("ref", "")] = k
        sec_title[sec.get("ref", "")] = sec.get("title") or sec.get("ref", "")
        for p in sec.get("paras") or []:
            para_rank[str(p.get("id", ""))] = (k, len(para_rank))
            para_sec[str(p.get("id", ""))] = sec_title[sec.get("ref", "")]
    last = (-1, -1)
    for s in sections:
        for p in s.paras:
            if p.id in para_rank:
                last = para_rank[p.id]
            elif p.id not in para_sec:
                para_rank[p.id], para_sec[p.id] = (*last, len(para_rank)), s.title or s.ref
                last = para_rank[p.id]
    out = []
    for i in issues:
        if "para" in i:
            scope = 3 if i.get("sentence") else 2
            rank, where = (*para_rank.get(i["para"], (len(sec_rank),)), i.get("sentence") or 0), para_sec.get(i["para"], "")
        elif "section" in i:
            scope, rank, where = 1, (sec_rank.get(i["section"], len(sec_rank)),), sec_title.get(i["section"], i["section"])
        else:
            scope, rank, where = 0, (), "全文"
        out.append(((scope, rank), {**i, "scope": ("全文", "节", "段", "句")[scope], "where": where}))
    out.sort(key=lambda x: x[0])
    return [i for _, i in out]
