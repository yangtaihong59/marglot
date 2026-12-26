# SPDX-License-Identifier: MPL-2.0

"""篇幅预算与定稿锁的命令输出和 HTTP 数据：budget、budget-apply、locks、lock、unlock。"""

from __future__ import annotations

from pathlib import Path

from ...output import compact, emit, navigated
from . import budget, lock
from . import skeleton as sk
from .queries import help_step, step

ACTIONS = ("budget", "budget-apply", "locks", "lock", "unlock")
CONSENT = "定稿锁属于用户。Agent 须先经用户同意才能解锁或重新锁定，并在理由里引用用户原话。"


def languages(doc) -> dict[str, list]:
    return {lang: sk.parse_doc(doc, lang) for lang in doc.langs()}


def extras(doc, path: Path, skel: dict) -> tuple[dict, list[dict]]:
    """payload 的附加字段与问题。骨架既没写预算也没有锁时两者都为空。"""
    data = lock.load(path)
    held = bool(data["locks"] or data["sections"])
    if not held and not budget.has_budget(skel):
        return {}, []
    by_lang = languages(doc)
    rep = budget.report(skel, by_lang, lock.locked_ids(data))
    return ({"length": rep, "locks": lock.status(data, skel, by_lang)},
            budget.check(rep) + lock.check(data, skel, by_lang))


def run(args, doc, path: Path, by: str) -> int:
    skel, by_lang = sk.load(path), languages(doc)
    if args.action == "budget":
        return show_budget(args, path, skel, by_lang)
    if args.action == "budget-apply":
        return apply_profile(args, path, skel, by_lang)
    if args.action == "locks":
        return show_locks(args, path, skel, by_lang)
    if bool(args.para) == bool(args.section):
        raise ValueError(f"{args.action} 需要 --para 或 --section 之一（摘要用 --section 摘要）")
    target = dict(para=args.para or "", section=args.section or "")
    where, saved = args.section or args.para, lock.locks_path(path)
    if args.action == "lock":
        got = lock.lock(path, skel, by_lang, by, args.reason or "", **target)
        text = f"{where} 已定稿，新锁 {len(got['locked'])} 段，原已锁定 {len(got['unchanged'])} 段"
        text += f"，移出已删的 {'、'.join(got['dropped'])}\n" if got["dropped"] else "\n"
        return emit(text, hint=f"已写 {saved}。勿重试。")
    got = lock.unlock(path, skel, by_lang, by, args.reason or "", **target)
    text = f"{where} 已解锁 {len(got['unlocked'])} 段。改完请用户确认，再重新 lock\n"
    return emit(text, hint=f"已写 {saved}。勿重试。")


# ---------------------------------------------------------------------------- 预算

def line(name: str, row: dict, u: str) -> str:
    """现有（折合英文词）/ 目标区间 / 差多少，后接状态与锁。没写预算的只列现有字数和占比。"""
    text = f"{name} {row['now']} {u}" + (f"（合 {row['words']} 词）" if "words" in row else "")
    if budget.span(row):
        text += f" / {budget.span(row)}"
    if row.get("target"):
        text += f"（中位 {row['target']}）"
    text += "".join(f" {x}" for x in (row["state"], budget.gap(row)) if x)
    if row.get("hard"):
        text += " 硬上限"
    if row.get("items"):
        ref = row.get("items_ref") or {}
        text += f"，{len(row['items'])} 条" + (f"（常见 {ref['min']}–{ref['max']} 条）" if ref else "") + f"，每条 {'、'.join(map(str, row['items']))}"
        if each := row.get("item_ref"):
            text += f"（常见 {each['min']}–{each['max']}）"
    elif row.get("long"):
        text += f" 长段，同类段常见 {row['typical']['min']}–{row['typical']['max']}"
    if row.get("share") is not None:
        text += f" 占 {row['share']:.0%}"
    if row.get("locked") and row["state"] != "已定稿":
        text += " 已锁"
    return text


def others(row: dict) -> str:
    """其他语言的现有字数与对照结果。"""
    return "；".join(line(f"{lang} 稿现有", r, budget.unit(lang)) for lang, r in row["langs"].items())


KEYS = ("now", "words", "min", "target", "max", "state", "diff", "pct", "hard", "locked")


def table(rep: dict) -> list[dict]:
    """给人讨论用的一张表：全文、各节，以及单独写了预算的段（如贡献列表）。命令行与 MCP 共用。"""
    pick = lambda row, **more: {**more, **{k: row[k] for k in KEYS if k in row},   # noqa: E731
                                "langs": {code: {k: r[k] for k in KEYS if k in r} for code, r in row["langs"].items()}}
    out = [pick(rep, ref="", title="全文", depth=0)]
    for r in rep["sections"]:
        own = [i for i in r["paras"] if budget.span(rep["paras"][i])]
        if not r["depth"] or budget.span(r) or own:
            out.append(pick(r, ref=r["ref"], title=r["title"] or r["ref"], depth=r["depth"]))
        for i in own:
            row = rep["paras"][i]
            out.append(pick(row, para=i, title=i, depth=r["depth"] + 1, items=row.get("items", []), items_ref=row.get("items_ref"), item_ref=row.get("item_ref")))
    return out


def markdown(rep: dict, rows: list[dict]) -> str:
    base, lang = rep["counted"], rep["lang"]
    u = budget.unit(base)
    folded = base != lang
    span = lambda r: budget.span(r) + ("（硬上限）" if r.get("hard") else "") if budget.span(r) else "—"   # noqa: E731
    judged = lambda r: " ".join(x for x in (r.get("state"), budget.gap(r)) if x) or "—"   # noqa: E731
    head = ["部分", f"现有（{u}）", *(["合英文词"] if folded else []), f"参考区间（{u}）", "对照"]
    also = [code for code in rep["langs"]]
    head += [f"{code} 稿现有 / 参考" for code in also] + [f"{code} 稿对照" for code in also]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        name = "　" * r["depth"] + r["title"] + (f"（{len(r['items'])} 条）" if r.get("items") else "")
        cells = [name, str(r["now"]), *([str(r.get("words", "—"))] if folded else []), span(r), judged(r)]
        cells += [f"{r['langs'][c]['now']} / {span(r['langs'][c])}" for c in also] + [judged(r["langs"][c]) for c in also]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def show_budget(args, path, skel, by_lang) -> int:
    rep = budget.report(skel, by_lang, lock.locked_ids(lock.load(path)))
    u = budget.unit(rep["counted"])
    if args.para:
        if args.para not in rep["paras"]:
            raise KeyError(f"骨架和正文里没有段 {args.para}")
        data = {"para": args.para, **rep["paras"][args.para]}
        c = data["counts"]
        lines = [line(args.para, data, u),
                 f"图注表注 {c['caption']}，表格 {c['table']}，公式 {c['equation']} 个，都不计入", others(data)]
        steps = [step(args)]
    elif args.section:
        ref = lock.section_ref(args.section)
        at = next((i for i, r in enumerate(rep["sections"]) if r["ref"] == ref), None)
        if at is None:
            raise KeyError(f"骨架里没有节 {args.section}")
        rows = rep["sections"][at:]
        rows = rows[:next((i for i, r in enumerate(rows) if i and r["depth"] <= rows[0]["depth"]), len(rows))]
        data = {"section": rows[0], "children": rows[1:],
                "paras": {i: rep["paras"][i] for r in rows for i in r["paras"]}}
        lines = [line(ref, rows[0], u), others(rows[0])]
        if rows[0]["state"] in ("偏长", "偏短"):
            lines.append(budget.section_message(rows[0], u))
        for r in rows:
            if r is not rows[0]:
                lines.append(f"{'  ' * (r['depth'] - rows[0]['depth'])}{line(r['title'] or r['ref'], r, u)}")
            lines += [f"{'  ' * (r['depth'] - rows[0]['depth'] + 1)}{line(i, data['paras'][i], u)}" for i in r["paras"]]
        locked = [i for i, p in data["paras"].items() if p["locked"]]
        lines.append(f"已锁 {len(locked)} 段，不得改动：{'、'.join(locked)}" if locked else "没有已锁的段")
        steps = [step(args, para=next(iter(data["paras"]), None))]
    else:
        rows = table(rep)
        data = {**{k: v for k, v in rep.items() if k not in ("paras", "sections", "langs", *KEYS)}, "table": rows}
        lines = [f"{rep['journal']}，{rep.get('source', '')}".rstrip("，")] if rep.get("journal") else []
        lines.append(f"按 {rep['counted']} 正文段落计数，图注表注、表格、公式、引用、命令不计"
                     + (f"。区间由 {rep['lang']} 词数按各节比例折算，全文约 {rep['ratio']} 字合 1 词" if rep["ratio"] not in (None, 1) else ""))
        lines += ["区间是同类论文的四分位范围，只作参考。标明硬上限的除外", f"\n{markdown(rep, rows)}\n"]
        if "left" in rep:
            lines.append(f"已定稿占 {rep['locked_words']} {u}，剩余额度 {rep['left']} {u}，未定稿部分现有 {rep['open_now']} {u}")
        if not budget.has_budget(skel):
            lines.append("骨架还没写预算。用 skeleton budget-apply 套期刊画像，或手写 budget 字段")
        first = next((r["ref"] for r in rows if r.get("ref")), None)
        steps = [step(args, section=first)] if first else [help_step(args)]
    if args.json:
        return emit(compact({**data, "nextSteps": steps}) + "\n", hint="用 --section 或 --para 定位。")
    return emit(navigated("\n".join(x for x in lines if x) + "\n", steps, args), hint="用 --section 或 --para 定位。")


def pairs(items: list[str] | None) -> dict[str, str]:
    out = {}
    for item in items or []:
        ref, sep, part = item.rpartition("=")
        if not sep or not ref or not part:
            raise ValueError(f"--map 写成 节=部分，如 sec:intro=introduction，段写 段编号=部分，收到 {item}")
        out[lock.section_ref(ref)] = part
    return out


def part_line(key: str, spec: dict) -> str:
    if "median" in spec:
        size = f"中位数 {spec['median']}，区间 {spec['q1']}–{spec['q3']}" + (f"，{spec['n']} 篇" if "n" in spec else "")
    else:
        size = f"上限 {spec['max']}"
    return f"  {key} {spec.get('title', '')} {size}"


def apply_profile(args, path, skel, by_lang) -> int:
    if not args.profile:
        rows = [f"{p['name']} {p['title']}" for p in budget.profiles()]
        return emit(navigated("内置画像：\n" + "\n".join(rows) + "\n用 --profile 选一个，也可传 YAML 文件路径\n", [help_step(args)], args))
    profile = budget.load_profile(args.profile)
    if not args.map:
        rep = budget.report(skel, by_lang, set())
        parts = {s["ref"]: (s.get("budget") or {}).get("part") for s in skel["sections"]}
        lines = [f"{profile['title']}，{profile.get('method_note', '')}", "画像的部分："]
        lines += [part_line(k, v) for k, v in profile["parts"].items()]
        lines.append("骨架的顶层节：")
        lines += [f"  {r['ref']} {r['title']} 现有 {r['now']} {budget.unit(rep['counted'])}"
                  + (f"，已对应 {parts[r['ref']]}" if parts[r["ref"]] else "") for r in rep["sections"] if not r["depth"]]
        lines.append("由用户定对应关系，再用 --map 节=部分（可重复，贡献列表这样的段写 段编号=部分）写入")
        return emit(navigated("\n".join(lines) + "\n", [help_step(args)], args))
    got = budget.apply(path, profile, pairs(args.map), by_lang, args.overwrite)
    lines = [f"写入 {ref} {budget.span(b)}" + (f"（目标 {b['target']}）" if b.get("target") else "") for ref, b in got["written"].items()]
    lines += [f"跳过 {ref}，已有预算，要换须加 --overwrite" for ref in got["skipped"]]
    return emit("\n".join(lines) + "\n", hint=f"已写 {path}。勿重试。" if got["written"] else "")


# ---------------------------------------------------------------------------- 定稿锁

def show_locks(args, path, skel, by_lang) -> int:
    data = lock.load(path)
    if args.para:
        text = lock.describe(data, skel, by_lang, args.para)
        return emit(navigated(text + "\n", [step(args)], args), hint="单段原文过长，可直接读锁文件。")
    got = lock.status(data, skel, by_lang)
    only = set(budget.members(skel, by_lang, lock.section_ref(args.section))) if args.section else None
    paras = {i: e for i, e in got["paras"].items() if only is None or i in only}
    lines = [f"已锁 {len(paras)} 段，其中 {sum(bool(e['changed']) for e in paras.values())} 段在定稿后有改动"]
    lines += [f"整节 {ref} {s['at'][:16]} {s['by']} {s['reason']}".rstrip() + (f"，新增未锁 {'、'.join(s['added'])}" if s["added"] else "")
              for ref, s in got["sections"].items() if not args.section or ref == lock.section_ref(args.section)]
    lines += [f"{i} {e['at'][:16]} {e['by']}" + (f" 已改动 {'、'.join(e['changed'])}" if e["changed"] else "") for i, e in paras.items()]
    lines.append(CONSENT)
    first = next((i for i, e in paras.items() if e["changed"]), next(iter(paras), None))
    return emit(navigated("\n".join(lines) + "\n", [step(args, para=first)] if first else [help_step(args)], args),
                hint="用 --section 或 --para 定位。")
