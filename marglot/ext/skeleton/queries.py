# SPDX-License-Identifier: MPL-2.0

"""骨架检查与已存盲读报告的只读投影。"""

from __future__ import annotations

import json
from collections import Counter

from ...output import compact, navigated, next_step, read_step
from . import blind
from . import skeleton as sk


def step(args, **selectors):
    return read_step(args, "skeleton", args.action, doc=args.doc, **selectors)


def help_step(args):
    return next_step("skeleton", action="help", topic=args.action)


def check(args, path, res, sections):
    issues = res["issues"]
    counts = {lv: sum(i["level"] == lv for i in issues) for lv in sk.LEVELS}
    data = {"file": str(path), "counts": counts, "codes": Counter(i["code"] for i in issues)}
    lines = [f"{path}：error {counts['error']}，warn {counts['warn']}，info {counts['info']}"]
    steps = []
    if args.full and not (args.section or args.para):
        if args.json:
            return json.dumps({"file": str(path), "issues": issues}, ensure_ascii=False, indent=1) + "\n"
    else:
        refs = {p.id: sec.ref for sec in sections for p in sec.paras}
        refs.update({str(p.get("id", "")): sec["ref"] for sec, _ in sk.chains(res["skeleton"])
                     if sec.get("ref") for p in sec.get("paras") or []})
        located = [(i.get("section") or refs.get(i.get("para")), i) for i in issues]
        lines.append("各项 " + " ".join(f"{k}={v}" for k, v in data["codes"].items()))
        if args.section or args.para:
            issues = [i for ref, i in located if (not args.section or ref == args.section)
                      and (not args.para or i.get("para") == args.para)]
            if not args.full and not args.para:
                issues = [{k: v for k, v in i.items() if k != "message" or not i.get("para")} for i in issues]
            data.update(matched=len(issues), issues=issues)
            lines.append(f"命中 {len(issues)}")
            pid = next((i["para"] for i in issues if i.get("para")), None)
            if not issues:
                steps = [step(args, json=args.json)]
            elif not args.para and pid:
                steps = [step(args, section=args.section, para=pid, json=args.json)]
        else:
            groups, issues = {}, []
            for ref, i in located:
                if ref:
                    groups.setdefault(ref, dict.fromkeys(sk.LEVELS, 0))[i["level"]] += 1
                else:
                    issues.append(i)
            data.update(sections=groups, unassigned=issues)
            lines += [f"{ref} " + " ".join(f"{k}={v}" for k, v in levels.items()) for ref, levels in groups.items()]
            steps = [step(args, section=next(iter(groups)), json=args.json) if groups else help_step(args)]
    if args.full:
        steps = []
    if args.json:
        if steps:
            data["nextSteps"] = steps
        return compact(data) + "\n"
    for i in issues:
        where = "/".join(str(i[k]) for k in ("section", "para", "sentence", "home") if k in i)
        code = "" if args.full and not (args.section or args.para) else i["code"] + " "
        lines.append(f"  [{i['level']}] {code}{where} {i.get('message', '')}".rstrip())
    return navigated("\n".join(lines) + "\n", steps, args)


def comparison(args, path, report):
    """旧报告的段只有节标题，节与段按两个独立键查询。"""
    if args.full and not (args.section or args.para):
        return blind.report(report)
    data = {"file": str(path), "doc": args.doc, "lang": args.lang}
    keys = ("paras", "breaks", "loose")
    if not args.section and not args.para:
        rows = {}
        for k, key in enumerate(keys):
            for item in report[key]:
                rows.setdefault(item["id"], [0, 0, 0])[k] += 1
        refs = [s["ref"] for s in report["sections"]]
        data.update(sections=refs, columns=keys, counts={k: len(report[k]) for k in keys}, paragraphs=rows)
        if rows:
            target = step(args, lang=args.lang, para=next(iter(rows)))
        elif refs:
            target = step(args, lang=args.lang, section=refs[0])
        else:
            target = help_step(args)
        data["nextSteps"] = [target]
    else:
        if args.section:
            data["sections"] = [s for s in report["sections"] if s["ref"] == args.section]
        if args.para:
            for key in keys:
                data[key] = [i for i in report[key] if i["id"] == args.para]
            if args.full:
                data["fingerprints"] = {k: v for k, v in report.get("fingerprints", {}).items() if k == args.para}
            else:
                data["breaks"] = [b["sentence"] for b in data["breaks"]]
                data["loose"] = len(data["loose"])
        if not args.full and not any(data.get(k) for k in ("sections", *keys)):
            data["nextSteps"] = [step(args, lang=args.lang)]
        elif args.para and not args.full:
            data["nextSteps"] = [step(args, lang=args.lang, section=args.section, para=args.para, full=True)]
    return compact(data) + "\n"
