# SPDX-License-Identifier: MPL-2.0

"""沿正文顺序读段落。只查作者明确写下的边界，语义衔接留给读者判断。"""

from __future__ import annotations

from collections import defaultdict

from . import skeleton as sk
from .source import FRONT, plain


def _ordered(skel, sections, reading):
    """已有段以正文为准。待写段插在骨架中其后第一个已有段前，节末待写段跟随本节。"""
    plans = {str(p.get("id")): p for s in skel.get("sections") or [] for p in s.get("paras") or []}
    actual = {p.id for sec in sections for p in sec.paras}
    before, end = defaultdict(list), defaultdict(list)
    for sec, chain in ([] if reading else sk.chains(skel)):
        dest = end[sec.get("ref")]
        for p in reversed(sec.get("paras") or []):
            pid = str(p.get("id"))
            if pid in actual:
                dest = before[pid]
            elif p.get("planned") and p.get("role") not in sk.NO_CLAIM:
                dest.append((sec.get("ref"), sec.get("title"), pid, p, None, [s.get("ref") for s in chain]))
    parents = []
    for sec in sections:
        while parents and parents[-1].level >= sec.level:
            parents.pop()
        parents.append(sec)
        for p in sec.paras:
            yield from reversed(before[p.id])
            plan = plans.get(p.id, {})
            if not p.is_float and (reading or plan.get("role") not in sk.NO_CLAIM):
                yield sec.ref, sec.title, p.id, plan, p, [s.ref for s in parents]
        yield from reversed(end.pop(sec.ref, []))
    for group in end.values():
        yield from reversed(group)


def _plan(p, row, sentences):
    def flag(code, msg, level="error", **where):
        row["issues"].append(sk.issue(level, code, msg, para=row["id"], **where))

    reader = p.get("reader") if p.get("reader") is not None else {}
    if not isinstance(reader, dict):
        flag("reader_plan", "reader 应按 expects、learns、next 分项写")
        reader = {}
    for source, keys in ((reader, ("expects", "learns", "next", "answer_at", "bridge")),
                         (p, ("focus", "stop_when"))):
        for key in keys:
            value = source.get(key)
            if value is None:
                continue
            if isinstance(value, str):
                row[key] = value.strip()
            else:
                flag("reader_plan", f"{key} 应为文字")
    stop = p.get("stop_after")
    if stop is not None:
        if type(stop) is not int or stop < 1:
            flag("reader_plan", "stop_after 应为从 1 开始的句子序号")
        else:
            row["stop_after"] = stop
            if len(sentences) > stop and not row["stale"]:
                flag("reader_overrun", f"计划写到第 {stop} 句，后面还有 {len(sentences) - stop} 句。"
                     f"从「{sentences[stop]}」开始还需要吗？", "info", sentence=stop + 1)
    for item in sk.as_list(p.get("defer")):
        if isinstance(item, str):
            row["defer"].append(item)
            continue
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip() for k in ("match", "to")):
            flag("reader_plan", "defer 每项写一句话，或用 match 与 to 指定要留到后文的字面词和位置")
            continue
        term, dest = item["match"].strip(), item["to"].strip()
        row["defer"].append(f"{term} → {dest}")
        for i, sentence in enumerate(sentences, 1):
            if term.casefold() in sentence.casefold():
                flag("reader_deferred", f"「{term}」原计划留给{dest}，第 {i} 句已提及。这里需要展开吗？",
                     "info", sentence=i)
                break


def build(skel, sections, *, reading=False, primary=None):
    """对照时按读者实际读过的稿件排列。跨语言时，句子位置只在骨架对应语言上查。"""
    rows = []
    originals = {p.id: p.sha for s in primary or [] for p in s.paras}
    for ref, title, pid, p, real, path in _ordered(skel, sections, reading):
        sentences = [plain(s) for s in real.sentences()] if real else []
        if reading and not sentences:
            continue
        current_sha = originals.get(pid) if primary is not None else real.sha if real else None
        row = dict(id=pid, section=ref, title="前置" if ref == FRONT else title or ref, path=path,
                   planned=real is None, stale=bool(real and p and sk.para_sha(p) != current_sha),
                   lead=sentences[0] if sentences else "", tail=sentences[-1] if sentences else "",
                   claim=p.get("claim") or "", incoming=[], issues=[], defer=[])
        _plan(p, row, sentences if primary is None else [])
        rows.append(row)
    positions = {r["id"]: i for i, r in enumerate(rows)}
    for i, row in enumerate(rows):
        question, target = row.get("next"), row.get("answer_at")
        if not question and not target:
            continue
        j = positions.get(target) if target else i + 1
        if not question or j is None or j <= i:
            row["issues"].append(sk.issue("error", "reader_target", f"answer_at 需要 next，且 {target} 应为后文的论证段",
                                          para=row["id"]))
        elif j < len(rows):
            rows[j]["incoming"].append(dict(id=row["id"], question=question))
            if j > i + 1 and not row.get("bridge"):
                row["issues"].append(sk.issue("info", "reader_wait", f"「{question}」到 {target} 才接住。"
                                              f"中间 {j - i - 1} 段怎样帮读者走到这里？", para=row["id"]))
    return rows


def select(rows, section=None, para=None, answers=None):
    if section and not any(section in r["path"] for r in rows):
        raise KeyError(f"没有可顺读的节 {section}")
    readings = {a["id"]: a for a in answers or []}
    resolved = {pid: a["id"] for a in answers or [] for pid in a["resolved"]}
    result = []
    for i, row in enumerate(rows):
        pid = row["id"]
        if (section and section not in row["path"]) or (para and pid != para):
            continue
        if answers is not None and pid not in readings:
            continue
        item = dict(row)
        if i:
            prev = rows[i - 1]
            item["previous"] = dict(id=prev["id"], tail=prev["tail"], next=prev.get("next"))
        if i + 1 < len(rows):
            following = rows[i + 1]
            item["following"] = dict(id=following["id"], lead=following["lead"], expects=following.get("expects"))
        if pid in readings:
            item["read"] = dict(readings[pid], answered_at=resolved.get(pid))
        result.append(item)
    if para and not result:
        raise KeyError(f"所选范围没有论证段 {para}")
    return result


def describe(rows, detail=False):
    lines, last = [], None
    for index, r in enumerate(rows):
        if r["section"] != last:
            last = r["section"]
            lines.append(f"\n## {r['title']} [{last}]")
        status = "〔待写〕" if r["planned"] else "〔骨架过期〕" if r["stale"] else ""
        if detail and (prev := r.get("previous")):
            lines.append(f"  {prev['id']} → {prev['tail'] or prev['next'] or '〔待写〕'}")
        main = r.get("focus") or r.get("learns") or (r["claim"] if not r["stale"] else "") or r["lead"]
        lines.append(f"[{r['id']}]{status} {main}")
        for q in r["incoming"]:
            if not index or rows[index - 1]["id"] != q["id"]:
                lines.append(f"  接 {q['id']}  {q['question']}")
        for key, label in (("expects", "读前"), ("learns", "读后"), ("stop_when", "到此为止"),
                           ("defer", "留后"), ("next", "接下来"),
                           ("answer_at", "接在"), ("bridge", "中间先讲")):
            if val := r.get(key):
                if key != "learns" or r.get("focus"):
                    lines.append(f"  {label}  " + (" · ".join(val) if isinstance(val, list) else str(val)))
        if r.get("stop_after"):
            lines.append(f"  计划写到第 {r['stop_after']} 句")
        if r["lead"] and main != r["lead"] and (detail or r["incoming"] or r.get("expects")):
            lines.append(f"  首句  {r['lead']}")
        if detail and r["tail"] and r["tail"] != r["lead"]:
            lines.append(f"  段尾  {r['tail']}")
        if detail and (after := r.get("following")):
            lines.append(f"  → {after['id']}  {after['lead'] or after['expects'] or '〔待写〕'}")
        for issue in r["issues"]:
            lines.append(f"  · {issue['message']}")
        if a := r.get("read"):
            lines.append(f"  实读  {a['learns']}")
            if a["next"]:
                lines.append(f"  实际疑问  {a['next']} → {a['answered_at'] or '本次未解'}")
            if a["why"]:
                lines.append(f"  走神或卡住  {a['why']}")
    return "\n".join(lines).strip() + "\n"
