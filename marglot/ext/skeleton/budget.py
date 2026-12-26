# SPDX-License-Identifier: MPL-2.0

"""篇幅预算：骨架里写各节的字数区间，与正文现有字数对照。期刊画像给出区间初值。

只算正文段落（见 length.py），标题、作者、关键词（段 role 为“元信息”）不算。预算按投稿语言计。长短按骨架的语言（正在写的
那种）判断，区间用 convert（每个投稿语言词合多少字）折算过来，其他语言的结果列在 langs。区间是参考，只有 hard 是硬上限。
提醒只指出哪块内容可以取舍，不建议压缩句子。
"""

from __future__ import annotations

from pathlib import Path

import yaml

from . import length
from . import skeleton as sk
from .source import FRONT

SCHEMA = "marglot.journal-profile.v1"
PROFILES = Path(__file__).with_name("profiles")
SLACK = 0.05        # 出区间不到这个比例不提醒
TARGET_ONLY = 0.15  # 只写 target 时，区间取其上下这个比例
ADVICE = "先定哪块内容可以不写、并入别段或挪到补充材料，不要逐句压缩。"
FULL = "全文"


# ---------------------------------------------------------------------------- 对照

def has_budget(skel: dict) -> bool:
    return bool(skel.get("budget")) or any(
        x.get("budget") for sec in skel.get("sections") or [] for x in (sec, *(sec.get("paras") or [])))


def limits(budget: dict) -> tuple[float | None, float | None]:
    low, high, target = (budget.get(k) for k in ("min", "max", "target"))
    if low is None and high is None and target:
        return round(target * (1 - TARGET_ONLY)), round(target * (1 + TARGET_ONLY))
    return low, high


def judge(now: int, budget: dict | None, locked: bool = False) -> dict:
    """现有字数 → {state, min, target, max, diff, pct}。diff 为超出上限（正）或不足下限（负）的字数，区间内为 0；
    pct 是 diff 占所越界限的百分比。"""
    if not budget:
        return {"state": "已定稿" if locked else ""}
    low, high = limits(budget)
    diff = now - high if high is not None and now > high else now - low if low is not None and now < low else 0
    if locked:
        state = "已定稿"
    elif diff > 0 and (budget.get("hard") or now > high * (1 + SLACK)):
        state = "偏长"
    elif diff < 0 and now < low * (1 - SLACK):
        state = "偏短"
    else:
        state = "合适"
    pct = round(100 * diff / (high if diff > 0 else low)) if diff and (high if diff > 0 else low) else 0
    return {"state": state, "min": low, "target": budget.get("target"), "max": high, "diff": diff, "pct": pct,
            **{k: budget[k] for k in ("part", "hard") if k in budget}}


def scaled(budget: dict, ratio: float) -> dict:
    """把区间换成另一种语言的字数，取整到 10。"""
    low, high = limits(budget)
    size = {k: tidy(v * ratio) for k, v in (("min", low), ("target", budget.get("target")), ("max", high)) if v is not None}
    return {**{k: budget[k] for k in ("part", "hard") if k in budget}, **size}


def rate(lang: str, *budgets: dict | None) -> float | None:
    """convert 里 lang 的折算比例，前面的预算优先。"""
    found = next((r for b in budgets if (r := ((b or {}).get("convert") or {}).get(lang))), None)
    return float(found) if found else None   # 骨架里名为 zh 的键按指纹读成文字


def members(skel: dict, by_lang: dict[str, list], ref: str) -> list[str]:
    """节 ref（含子节）的正文段编号，不含元信息段。摘要之前没有上级节，front 只算自己。

    没有 label 的节以标题为 ref，译稿里标题不同，所以先按骨架的语言找，再补上译稿独有的段。
    正文里找不到这一节（改名或并掉）时用骨架列的段。
    """
    meta = {str(p.get("id")) for s in skel.get("sections") or [] for p in s.get("paras") or [] if p.get("role") == "元信息"}
    out: dict[str, None] = {}
    for lang in sorted(by_lang, key=lambda code: code != sk.skeleton_lang(skel)):
        level = None
        for s in by_lang[lang]:
            if s.ref == ref:
                level = s.level
            elif level is not None and (ref == FRONT or s.level <= level):
                break
            if level is not None:
                out.update((p.id, None) for p in s.paras if p.id and p.id not in meta)
    if not out:
        plan = next((s for s in skel.get("sections") or [] if s["ref"] == ref), {})
        out.update((str(p["id"]), None) for p in plan.get("paras") or [] if p.get("id") and p.get("role") != "元信息")
    return list(out)


def is_weak(p: dict) -> bool:
    """骨架没有写明这一段支撑什么：段与句都没有 answers、supports、home。"""
    return p.get("role") not in sk.UNSUPPORTED and not any(
        x.get(k) for x in (p, *(p.get("sentences") or [])) for k in ("answers", "supports", "home"))


def report(skel: dict, by_lang: dict[str, list], locked: set[str]) -> dict:
    """{budget 顶层信息, now, sections: [...], paras: {段编号: ...}}。by_lang 为各语言的正文节，locked 为已锁段编号。

    counted 是判断长短所用的语言（骨架的语言），与预算语言 lang 不同时 words 为折合的投稿语言词数。
    """
    top = skel.get("budget") or {}
    lang = top.get("lang", "en")
    base = sk.skeleton_lang(skel)
    plan = {str(p["id"]): p for sec in skel.get("sections") or [] for p in sec.get("paras") or [] if p.get("id")}
    bodies = {code: {p.id: p.body for s in secs for p in s.paras} for code, secs in by_lang.items()}
    counts = {code: {pid: length.count(body, code) for pid, body in each.items()} for code, each in bodies.items()}
    for each in counts.values():
        for pid in each:
            if plan.get(pid, {}).get("role") == "元信息":
                each[pid]["text"] = 0
    sums = {code: sum(c["text"] for c in each.values()) for code, each in counts.items()}
    fallback = {code: n / sums[lang] for code, n in sums.items()} if sums.get(lang) else {}

    def convert(code: str, *budgets) -> float | None:
        return 1 if code == lang else rate(code, *budgets, top) or fallback.get(code)

    def measured(ids: list[str], budget: dict | None, done: bool, *parents) -> dict:
        """counted 语言的判断，其他语言的放进 langs。"""
        got = {}
        for code in counts:
            now = sum(counts[code][i]["text"] for i in ids if i in counts[code])
            ratio = convert(code, budget, *parents)
            row = {"now": now, **judge(now, scaled(budget, ratio) if budget and ratio and ratio != 1 else budget, done)}
            if budget and not ratio and not done:
                row = {"now": now, "state": "无法折算", "diff": 0}
            if code != lang and ratio:
                row["words"] = round(now / ratio)
            got[code] = row
        return {**got.pop(base), "langs": got}

    def listed(pid: str, budget: dict | None, *parents) -> dict:
        """列表段（如贡献列表）的条数和每条字数，以及同类论文常见的条数和每条字数。"""
        each = length.items(bodies[base][pid], base)
        ref, ratio = (budget or {}).get("item"), convert(base, budget, *parents)
        return {"items": each, "items_ref": (budget or {}).get("items"),
                "item_ref": {k: round(v * ratio) for k, v in ref.items()} if ref and ratio else None} if each else {}

    sections, paras, strays, placed = [], {}, {}, set()
    whole = sums[base]
    typical = {}
    for sec, chain in sk.chains(skel):
        ids = [i for i in members(skel, by_lang, sec["ref"]) if i in counts[base]]
        prose = [i for i in ids if counts[base][i]["text"]]
        budget = sec.get("budget")
        parents = [s.get("budget") for s in reversed(chain[:-1])]
        done = bool(prose) and all(i in locked for i in prose)
        row = {"ref": sec["ref"], "title": sec.get("title", ""), "depth": len(chain) - 1,
               "counts": length.total(counts[base][i] for i in ids), **measured(ids, budget, done, *parents), "locked": done,
               "locked_words": sum(counts[base][i]["text"] for i in prose if i in locked)}
        row["share"] = round(row["now"] / whole, 3) if whole else 0
        near = next((b["para"] for b in (budget, *parents) if b and b.get("para")), None)
        ratio = convert(base, budget, *parents)
        typical[sec["ref"]] = {k: tidy(v * ratio) for k, v in near.items()} if near and ratio else None
        if row["state"] == "偏长":
            open_ids = [i for i in prose if i not in locked]
            row["longest"] = [{"para": i, "now": counts[base][i]["text"]}
                              for i in sorted(open_ids, key=lambda i: -counts[base][i]["text"])[:3]]
            row["weak"] = [i for i in open_ids if i in plan and is_weak(plan[i])]
        sections.append(row)
        row["paras"] = [i for i in map(str, (p.get("id") for p in sec.get("paras") or [])) if i in counts[base]]
        strays[sec["ref"]] = [i for i in ids if i not in plan]
    # 正文里有、骨架没写的段也要能看到字数和锁，归到最里层的节
    for row in reversed(sections):
        row["paras"] += [i for i in strays[row["ref"]] if i not in placed]
        placed.update(row["paras"])
    chain_of = {sec["ref"]: [s.get("budget") for s in reversed(chain)] for sec, chain in sk.chains(skel)}
    for row in sections:
        for pid in row["paras"]:
            b = plan.get(pid, {}).get("budget")
            paras[pid] = {"counts": counts[base][pid], **measured([pid], b, pid in locked, *chain_of[row["ref"]]),
                          "locked": pid in locked, **listed(pid, b, *chain_of[row["ref"]])}
            now = paras[pid]["now"]
            paras[pid]["share"] = round(now / row["now"], 3) if row["now"] else 0
            if (ref := typical[row["ref"]]) and not b and now and not paras[pid].get("items"):
                paras[pid]["typical"] = ref
                paras[pid]["long"] = bool(ref.get("long") and now > ref["long"] and pid not in locked)
    used = sum(c["text"] for i, c in counts[base].items() if i in locked)
    whole_budget = top if limits(top) != (None, None) else None
    out = {**{k: top[k] for k in ("journal", "source") if k in top}, "lang": lang, "counted": base,
           "ratio": round(convert(base) or 0, 3) or None, **measured(list(counts[base]), whole_budget, False),
           "locked_words": used, "sections": sections, "paras": paras}
    if out.get("target"):
        out["left"] = out["target"] - used
        out["open_now"] = whole - used
    return out


def unit(lang: str) -> str:
    return "字" if lang == "zh" else "词"


def span(row: dict) -> str:
    low, high = row.get("min"), row.get("max")
    if low is None and high is None:
        return ""
    return f"≤{high}" if low is None else f"≥{low}" if high is None else f"{low}–{high}"


def gap(row: dict) -> str:
    """差额，如“多 120，约 +15%”。"""
    diff = row.get("diff") or 0
    return f"{'多' if diff > 0 else '少'} {abs(diff)}，约 {row['pct']:+d}%" if diff else ""


def check(rep: dict) -> list[dict]:
    """超出区间的节与段。区间内、只差一点、已定稿的都不提醒。硬上限另按投稿语言核对。"""
    u, issues = unit(rep["counted"]), []
    if any(row["state"] == "无法折算" for row in (rep, *rep["sections"], *rep["paras"].values())):
        issues.append(sk.issue("info", "length_basis",
                               f"预算按 {rep['lang']} 计，稿件没有这种语言，须在 budget 写 convert: {{{rep['counted']}: 比例}} 才能判断长短"))
    for row in rep["sections"]:
        if row["state"] in ("偏长", "偏短"):
            issues.append(sk.issue("warn" if row["diff"] > 0 else "info",
                                   "length_over" if row["diff"] > 0 else "length_under",
                                   section_message(row, u), section=row["ref"]))
        final = row["langs"].get(rep["lang"], {})
        if final.get("hard") and final["state"] == "偏长":
            issues.append(sk.issue("warn", "length_over", f"{rep['lang']} 稿现有 {final['now']} {unit(rep['lang'])}，"
                                                          f"超过硬上限 {final['max']}，{gap(final)}", section=row["ref"]))
    for pid, row in rep["paras"].items():
        if row["state"] in ("偏长", "偏短"):
            over = row["diff"] > 0
            issues.append(sk.issue("warn" if over else "info", "length_over" if over else "length_under",
                                   f"现有 {row['now']} {u}，区间 {span(row)}，{gap(row)}{'。' + ADVICE if over else ''}", para=pid))
    if rep["state"] == "偏长":
        worst = sorted((r for r in rep["sections"] if r["state"] == "偏长" and not r["depth"]), key=lambda r: -r["diff"])
        where = "、".join(f"{r['ref']} 多 {r['diff']}" for r in worst) or "各节都在自己的区间内，请先核对各节预算"
        issues.append(sk.issue("warn", "length_over", f"全文现有 {rep['now']} {u}，上限 {rep['max']}，{gap(rep)}。"
                                                      f"只看未定稿的节：{where}"))
    return issues


def section_message(row: dict, u: str) -> str:
    text = f"现有 {row['now']} {u}，区间 {span(row)}，{gap(row)}"
    if row["state"] != "偏长":
        return text
    if row["longest"]:
        text += "。最长的段 " + "、".join(f"{x['para']} {x['now']}" for x in row["longest"])
    if row["weak"]:
        text += "。骨架没写明支撑什么的段 " + "、".join(row["weak"])
    return f"{text}。{ADVICE}"


# ---------------------------------------------------------------------------- 期刊画像

def profiles() -> list[dict]:
    return [load_profile(p.stem) for p in sorted(PROFILES.glob("*.yaml"))]


def load_profile(name: str) -> dict:
    """内置画像名或文件路径。"""
    path = PROFILES / f"{name}.yaml"
    if not path.is_file():
        path = Path(name)
    if not path.is_file():
        raise FileNotFoundError(f"没有画像 {name}。内置画像：{'、'.join(p.stem for p in sorted(PROFILES.glob('*.yaml')))}；也可传 YAML 文件路径")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError(f"{path} 不是期刊画像（schema 应为 {SCHEMA}）")
    if data.get("method", "prose") != "prose":
        raise ValueError(f"{path} 的词数不是只算正文段落（method: {data['method']}），不能与稿件字数直接比")
    return data


def tidy(value: float) -> int:
    return round(value / 10) * 10


def draft(profile: dict, mapping: dict[str, str], skel: dict, by_lang: dict[str, list]) -> dict[str, dict]:
    """{节或段: 预算初值}，单位为画像的语言。多个节对应同一部分时按现有字数分。"""
    base = sk.skeleton_lang(skel)
    bodies = {p.id: p.body for s in by_lang[base] for p in s.paras}
    refs = {s["ref"] for s in skel.get("sections") or []}
    ids = {str(p["id"]) for s in skel.get("sections") or [] for p in s.get("paras") or [] if p.get("id")}
    got = {}
    for ref, part in mapping.items():
        if ref not in refs and ref not in ids:
            raise KeyError(f"骨架里没有节或段 {ref}")
        if part not in profile["parts"]:
            raise KeyError(f"画像里没有部分 {part}，可选 {'、'.join(profile['parts'])}")
        got[ref] = sum(length.count(bodies[i], base)["text"]
                       for i in (members(skel, by_lang, ref) if ref in refs else [ref]) if i in bodies)
    rates = profile.get("convert") or {}
    out = {}
    for ref, part in mapping.items():
        spec = profile["parts"][part]
        same = [r for r, other in mapping.items() if other == part]
        whole = sum(got[r] for r in same)
        scale = got[ref] / whole if whole else 1 / len(same)
        budget = {"part": part}
        for key, source in (("min", "q1"), ("target", "median"), ("max", "q3")):
            value = spec.get(key, spec.get(source))
            if value is not None:
                budget[key] = value if spec.get("hard") else tidy(value * scale)
        if spec.get("hard"):
            budget["hard"] = True
        for key in ("para", "items", "item"):
            if spec.get(key):
                budget[key] = {k: spec[key][v] for k, v in (("min", "q1"), ("max", "q3"), ("long", "p90")) if v in spec[key]}
        if spec.get("convert"):
            budget["convert"] = spec["convert"]
        out[ref] = budget
    if rates:
        out[FULL] = {"convert": rates}
    return out


def apply(path: Path, profile: dict, mapping: dict[str, str], by_lang: dict[str, list], overwrite: bool = False) -> dict:
    """把画像写成骨架里的预算初值。已有预算的节、段与顶层保持原样，除非 overwrite。返回 {written, skipped}。"""
    skel = sk.load(path)
    new = draft(profile, mapping, skel, by_lang)
    extra = new.pop(FULL, {})
    old = {x.get("ref") or str(x.get("id")): x["budget"] for s in skel["sections"] for x in (s, *(s.get("paras") or [])) if x.get("budget")}
    skipped = [] if overwrite else [ref for ref in new if ref in old]
    written = {ref: b for ref, b in new.items() if ref not in skipped}
    if skel.get("budget") and not overwrite:
        skipped.append(FULL)
    elif written:
        whole = profile["parts"].get("total") or {}
        size = {k: tidy(whole[v]) for k, v in (("min", "q1"), ("target", "median"), ("max", "q3")) if v in whole}
        sample = profile.get("sample") or {}
        written = {FULL: {"journal": profile["title"], "source": f"{sample.get('source', '')}，{profile.get('method_note', '')}".strip("，"),
                          "lang": profile.get("lang", "en"), **size, **extra}, **written}
    if written:
        write(path, written)
    return {"written": written, "skipped": skipped}


def write(path: Path, budgets: dict[str, dict]) -> None:
    """只写 budget 字段（每处一行），骨架其余文字与注释不动。键为节 ref、段编号或“全文”。"""
    source = path.read_bytes().decode("utf-8")
    want = sk.parse_yaml(source)
    dump = lambda b: yaml.safe_dump(b, allow_unicode=True, sort_keys=False, default_flow_style=True, width=float("inf")).strip()   # noqa: E731
    lines = {ref: "budget: " + dump(b) for ref, b in budgets.items()}
    budgets = {ref: sk.parse_yaml(line)["budget"] for ref, line in lines.items()}   # 与骨架同一种读法，写后才能逐项比对
    root = yaml.compose(source)
    nodes = {FULL: (root, "sections")}
    for node, sec in zip(sk._yaml_field(root, "sections").value, want["sections"]):
        nodes[sec["ref"]] = (node, "paras")
        if sec["ref"] in budgets:
            sec["budget"] = budgets[sec["ref"]]
        if sec.get("paras"):
            for para, item in zip(sk._yaml_field(node, "paras").value, sec["paras"]):
                nodes.setdefault(str(item.get("id")), (para, "role"))
                if str(item.get("id")) in budgets:
                    item["budget"] = budgets[str(item["id"])]
    if FULL in budgets:
        want["budget"] = budgets[FULL]
    edits = []
    for ref in budgets:
        node, before = nodes[ref]
        keys = {k.value: (k, v) for k, v in node.value}
        line = lines[ref]
        if "budget" in keys:
            key, value = keys["budget"]
            edits.append((key.start_mark.index, sk._yaml_end(value), line))
        elif before in keys:
            at = keys[before][0].start_mark
            edits.append((at.index, at.index, f"{line}\n{' ' * at.column}"))
        else:
            key, value = keys.get("ref") or keys["id"]
            edits.append((value.end_mark.index, value.end_mark.index, f"\n{' ' * key.start_mark.column}{line}"))
    text = source
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    if sk.parse_yaml(text) != want:
        raise ValueError(f"{path.name} 的写法无法自动插入预算，请手工写 budget 字段")
    path.write_bytes(text.encode("utf-8"))
