"""盲读对照：blind-pack 导出只含正文的阅读包（不含任何骨架内容），blind-compare 把读者作答与骨架并排。

lang="en" 时阅读包取英文稿（同样的段编号），读者仍用中文作答，与中文骨架按段编号对照（里程碑时用，见 docs/skeleton.md）。
插件不调模型、不做语义打分：读者（没看过骨架的人或代理）照阅读包作答，对照报告把两边原文摆在一起供人判断；
字符二元组重叠只用于排序，越靠前越可能不同。
"""

from __future__ import annotations

import json
import re

from .skeleton import FROM_RELS
from .source import FRONT, Section, plain

LIMIT = 2000  # 分块时每块约 2000 字以内，超长按段拆


def numbered(sections: list[Section]) -> list[tuple[str, Section]]:
    """节编号：前置为 0，其余按层级 1、1.2、1.2.3。"""
    out, counter = [], [0, 0, 0]
    for sec in sections:
        if sec.ref == FRONT:
            out.append(("0", sec))
            continue
        counter[sec.level - 1] += 1
        counter[sec.level :] = [0] * (3 - sec.level)
        out.append((".".join(str(c) for c in counter[: sec.level]), sec))
    return out


def _select(sections: list[Section], only: str | None) -> list[tuple[str, Section]]:
    """--section：只要这一节及其子节。"""
    nums = numbered(sections)
    if not only:
        return nums
    head = next((n for n, s in nums if s.ref == only), None)
    if head is None:
        raise KeyError(f"正文里没有节 {only}")
    return [(n, s) for n, s in nums if n == head or n.startswith(head + ".")]


INSTRUCTIONS = f"""## 作答说明

你是一位认真但没参与写作的读者。只读下面的“正文”，不要打开任何其他文件（尤其是 skeleton.yaml 或改稿记录）。
节编号写在 `§` 后，段编号写在方括号里，句子编号为〔1〕〔2〕…。读完后把作答填进文末的 JSON 模板，存成 reader.json：

1. `thesis`：全文在回答什么问题、结论是什么（一两句，用你自己的话）。
2. `sections[]`：`takes` 回答“本节接的是前文哪一个问题、定义或结果？”可写“独立旁支”或“本块看不出”。
   `gives` 回答“它给后文什么，或到这里结束？”
3. `paras[]`：每段
   - `gist`：一句话要点（这段要读者接受什么）；
   - `from`：与上一段的关系，取 {"、".join(FROM_RELS)} 之一，都不合适就写“其他：…”；节内首段与上一节末段比；
   - `breaks`：相邻两句读不出衔接时记 `{{"sentence": k, "why": "…"}}`（k 为后一句的号码，理由一句话）；没有就留空列表；
   - `loose`：整段读着散（句子各讲各的、看不出为什么放在一起）时写一句理由，不散留空字符串。

照实写读到的，不要猜作者原意；说不清的地方直接写“读不出”，这正是要找的。
"""


EN_NOTE = """
正文是论文的英文版，句子按英文切分编号；作答仍一律用中文写。
"""


CHUNK_NOTE = """
你只读到全文的一块。块头用上文末句帮助定位，本块首段的 `from` 与这句比。不用填 `thesis`，`sections` 只答模板列出的字段。
节首有 `takes` 时，按本块能读到的内容回答本节接的是前文哪一个问题、定义或结果，可写“独立旁支”或“本块看不出”。
节末有 `gives` 时，回答本节给后文什么，或到这里结束。
"""


def _title(sec: Section) -> str:
    return "前置" if sec.ref == FRONT else sec.title


def _sentences(p) -> list[str]:
    return [] if p.is_float else [plain(s) for s in p.sentences()]


def _para_line(pid: str, sents: list[str]) -> str:
    return f"[{pid}] " + " ".join(f"〔{k}〕{s}" for k, s in enumerate(sents, 1)) + "\n"


def _para_tmpl(pid: str) -> dict:
    return {"id": pid, "gist": "", "from": "", "breaks": [], "loose": ""}


def _sec_tmpl(num: str, sec: Section) -> dict:
    return {"sec": num, "title": _title(sec), "takes": "", "gives": ""}


def _heading(num: str, sec: Section) -> str:
    return f"{'#' * (max(sec.level, 1) + 2)} §{num} {_title(sec)}\n"


def _name(lang: str) -> str:
    return {"en": "英文", "es": "西班牙文"}.get(lang, lang)


def _doc(doc: str, body: str, template: dict, note: str = "", lang: str = "zh") -> str:
    head, note = (f"{doc}，{_name(lang)}稿", EN_NOTE + note) if lang != "zh" else (doc, note)
    return (f"# 盲读阅读包（{head}）\n\n{INSTRUCTIONS}{note}\n## 正文\n\n{body}" +
            "\n## 作答模板（reader.json）\n\n```json\n" + json.dumps(template, ensure_ascii=False, indent=1) + "\n```\n")


def pack(sections: list[Section], doc: str, only: str | None = None, lang: str = "zh", *,
         reread: set[str] | None = None) -> str:
    """阅读包 Markdown：作答说明 → 正文（节、段、句编号；跳过图表块）→ JSON 作答模板。sections 为英文稿时 lang="en"。"""
    body, tmpl_secs, tmpl_paras = [], [], []
    for num, sec in _select(sections, only):
        if reread is not None and not any(p.id in reread for p in sec.paras):
            continue
        body.append(_heading(num, sec))
        tmpl_secs.append(_sec_tmpl(num, sec))
        for p in sec.paras:
            if sents := _sentences(p):
                body.append(_para_line(p.id, sents))
                tmpl_paras.append(_para_tmpl(p.id))
    if reread is not None and not tmpl_secs:
        return ""
    return _doc(doc, "\n".join(body), {"doc": doc, "thesis": "", "sections": tmpl_secs, "paras": tmpl_paras}, lang=lang)


def pack_blocks(sections: list[Section], doc: str, only: str | None = None, lang: str = "zh", *,
                reread: set[str] | None = None, catalog: list | None = None) -> list[tuple[str, str]]:
    """分块阅读包 [(块编号, Markdown)]：每节自身的段为一块，超过 LIMIT 字按段拆成 2.1@1、2.1@2…；
    块头只给节路径（标题来自正文）与上文末句，不含任何骨架内容。各块作答可一并交给 blind-compare。"""
    out, names, last = [], {}, ""
    for num, sec in _select(sections, only):
        names[num] = f"§{num} {_title(sec)}"
        if reread is not None and not any(p.id in reread for p in sec.paras):
            last = ""
            continue
        paras = [(p.id, sents) for p in sec.paras if (sents := _sentences(p))]
        groups: list[list] = []
        for item in paras:
            if not groups or sum(len(_para_line(*x)) for x in groups[-1]) + len(_para_line(*item)) > LIMIT:
                groups.append([])
            groups[-1].append(item)
        path = " › ".join(names[k] for k in (".".join(num.split(".")[: i + 1]) for i in range(num.count(".") + 1)) if k in names)
        for k, group in enumerate(groups, 1):
            bid = num + (f"@{k}" if len(groups) > 1 else "")
            body = f"位置：{path}" + (f"（第 {k}/{len(groups)} 部分）" if len(groups) > 1 else "") + "\n" + \
                (f"上文末句：{last}\n" if last else "") + "\n" + _heading(num, sec) + "\n" + \
                "\n".join(_para_line(*x) for x in group)
            # 节拆成几块时：首块答 takes，末块答 gives（merge 按节合并）
            fields = {"takes": ""} if k == 1 else {}
            fields |= {"gives": ""} if k == len(groups) else {}
            template = {"doc": doc, "block": bid, "sections": [{"sec": num, "title": _title(sec), **fields}],
                        "paras": [_para_tmpl(pid) for pid, _ in group]}
            out.append((bid, _doc(doc, body, template, CHUNK_NOTE, lang)))
            if catalog is not None:
                catalog.append((sec.ref, bid, len(group), len(out[-1][1])))
            last = group[-1][1][-1]
    return out


def merge(readers: list[dict]) -> dict:
    """多份作答（分块派读）合成一份：thesis 拼接，同一节的 takes / gives 合并，paras 依次连接。"""
    secs: dict[str, dict] = {}
    for r in readers:
        for x in r.get("sections") or []:
            cur = secs.setdefault(x.get("sec"), {})
            cur.update({k: v for k, v in x.items() if v or k not in cur})
    return {"thesis": "；".join(r["thesis"] for r in readers if r.get("thesis")),
            "sections": list(secs.values()),
            "paras": [p for r in readers for p in r.get("paras") or []]}


# ---------------------------------------------------------------------------- 对照

def overlap(a: str, b: str) -> float:
    """字符二元组的 Dice 系数（去标点）；只作排序参考。"""
    def grams(s: str) -> set[str]:
        t = re.sub(r"[\W_]+", "", s or "")
        return {t[i : i + 2] for i in range(len(t) - 1)}
    ga, gb = grams(a), grams(b)
    return round(2 * len(ga & gb) / (len(ga) + len(gb)), 2) if ga and gb else 0.0


def compare(skel: dict, sections: list[Section], reader: dict, lang: str = "zh", *, story_thesis: str | None = None) -> dict:
    """读者作答 × 骨架：全文 → 节间 → 段间（要点与 claim 按重叠升序）→ 段内（断裂的相邻句、读着散的段）。
    sections 是读者读的那份稿（lang="en" 为英文稿）；断裂句只在正文句数与骨架句数相同时附骨架该句的 rel / link。"""
    by_num = dict(numbered(sections))
    skel_secs = {s.get("ref"): s for s in skel.get("sections") or []}
    skel_paras = {str(p.get("id")): (p, sec) for sec in skel.get("sections") or [] for p in sec.get("paras") or []}
    real = {p.id: p for s in sections for p in s.paras}
    secs = []
    for r in reader.get("sections") or []:
        if not (r.get("takes") or r.get("gives")) or r.get("sec") not in by_num:
            continue
        sec = by_num[r["sec"]]
        s = skel_secs.get(sec.ref, {})
        secs.append({"sec": r["sec"], "ref": sec.ref, "title": r.get("title") or sec.title,
                     "para": sec.paras[0].id if sec.paras else None,
                     "reader_takes": r.get("takes", ""), "reader_gives": r.get("gives", ""),
                     **{k: s.get(k, "") for k in ("takes", "gives", "question", "answer")}})
    paras, breaks, loose = [], [], []
    for r in reader.get("paras") or []:
        pid = str(r.get("id"))
        p, sec = skel_paras.get(pid, ({}, {}))
        where = sec.get("title") or sec.get("ref", "")
        if r.get("gist"):
            paras.append({"id": pid, "section": where, "reader": r["gist"], "claim": p.get("claim", ""),
                          "overlap": overlap(r["gist"], p.get("claim", "")),
                          "reader_from": r.get("from", ""), "from": p.get("from", "")})
        sents = [plain(s) for s in real[pid].sentences()] if pid in real else []
        skel_sents = p.get("sentences") or []
        for b in r.get("breaks") or []:
            k = int(b.get("sentence", 0))
            mine = skel_sents[k - 1] if 0 < k <= len(skel_sents) == len(sents) else {}
            breaks.append({"id": pid, "section": where, "sentence": k, "why": b.get("why", ""),
                           "prev": sents[k - 2] if 1 < k <= len(sents) + 1 else "",
                           "cur": sents[k - 1] if 0 < k <= len(sents) else "",
                           "rel": mine.get("rel", ""), "link": mine.get("link", "")})
        if r.get("loose"):
            loose.append({"id": pid, "section": where, "why": r["loose"], "claim": p.get("claim", ""),
                          "rels": [s.get("rel", "") for s in skel_sents[1:]]})
    paras.sort(key=lambda x: x["overlap"])
    reported = {p["id"] for group in (paras, breaks, loose) for p in group}
    fingerprints = {pid: p.sha for pid, p in real.items() if pid in reported}
    thesis = {"reader": reader.get("thesis", ""), "skeleton": skel.get("thesis", "")}
    thesis["overlap"] = overlap(thesis["reader"], story_thesis or thesis["skeleton"])
    if story_thesis:
        thesis["story"] = story_thesis
    return {"doc": skel.get("doc", ""), "lang": lang, "thesis": thesis,
            "sections": secs, "paras": paras, "breaks": breaks, "loose": loose, "fingerprints": fingerprints}


def dismiss(report: dict, sections: list[Section], target: str, reason: str) -> None:
    """按 check 的位置标记单条误报。没有指纹的旧报告从本次标记起跟踪该段。"""
    pid, sep, sentence = target.partition("/")
    items = report["breaks"] if sep else report["loose"]
    matches = [i for i in items if i["id"] == pid and (not sep or str(i["sentence"]) == sentence)]
    if not matches:
        raise ValueError(f"{target} 没有对应的盲读警告")
    if len(matches) > 1:
        raise ValueError(f"{target} 有多条盲读警告，无法唯一定位")
    para = next((p for s in sections for p in s.paras if p.id == pid), None)
    if para is None:
        raise ValueError(f"正文里没有段 {pid}")
    fingerprints = report.setdefault("fingerprints", {})
    current = para.sha
    if fingerprints.setdefault(pid, current) != current:
        raise ValueError(f"{pid} 已改，待重新盲读")
    matches[0]["dismissed"] = reason


def _cell(s: str) -> str:
    return (s or "—").replace("|", "\\|").replace("\n", " ")


def report(res: dict) -> str:
    """对照报告 Markdown，按全文 → 节间 → 段间 → 段内排列。"""
    t = res["thesis"]
    reference = f"story.md 一句话主旨：{t['story']}" if "story" in t else f"骨架 thesis：{t['skeleton'] or '—'}"
    lines = [f"# 盲读对照（{res['doc']}{'，' + _name(res['lang']) + '稿' if res.get('lang') not in (None, 'zh') else ''}）", "",
             "读者没看过骨架。下面把读者读出的与骨架写的并排，由人判断是否一致；“重叠”是字符二元组重叠，只作排序参考。", "",
             "## 全文", "", f"- 读者：{t['reader'] or '—'}", f"- {reference}", f"- 重叠：{t['overlap']}", "",
             "## 节间", ""]
    for s in res["sections"]:
        lines += [f"### §{s['sec']} {s['title']}",
                  f"- 读者：接过“{s['reader_takes'] or '—'}”；交出“{s['reader_gives'] or '—'}”",
                  f"- 骨架：接过“{s['takes'] or '—'}”；交出“{s['gives'] or '—'}”；问“{s['question'] or '—'}”；答“{s['answer'] or '—'}”", ""]
    lines += ["## 段间：读者要点与骨架 claim（重叠升序，越靠前越可能不同）", "",
              "| 段 | 重叠 | 读者要点 | 骨架 claim | 承上（读者 / 骨架） |", "|---|---|---|---|---|"]
    lines += [f"| {p['id']} | {p['overlap']} | {_cell(p['reader'])} | {_cell(p['claim'])} | "
              f"{_cell(p['reader_from'])} / {_cell(p['from'])} |" for p in res["paras"]]
    lines += ["", "## 段内：读者读不出衔接的相邻句", ""]
    for b in res["breaks"]:
        mine = "；".join(x for x in (b["rel"] and f"骨架 rel：{b['rel']}", b["link"] and f"骨架 link：{b['link']}") if x)
        lines += [f"### {b['id']} 第 {b['sentence'] - 1}→{b['sentence']} 句（{b['section']}）", f"- 读者：{b['why'] or '—'}",
                  f"- 前句：{b['prev'] or '—'}", f"- 后句：{b['cur'] or '—'}"] + ([f"- {mine}"] if mine else []) + [""]
    if not res["breaks"]:
        lines += ["（读者没有标出断裂）", ""]
    lines += ["## 段内：读者说读着散的段", ""]
    for x in res["loose"]:
        rels = "、".join(r or "?" for r in x["rels"])
        lines += [f"- **{x['id']}**（{x['section']}）读者：{x['why']}；骨架 claim：{x['claim'] or '—'}"
                  + (f"；句间 rel：{rels}" if rels else "")]
    if not res["loose"]:
        lines.append("（读者没有标出读着散的段）")
    return "\n".join(lines).rstrip() + "\n"
