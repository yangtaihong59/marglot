"""论证骨架的对象清单检查（objects / section kind / inventory）与角色—章节匹配检查。"""

from __future__ import annotations

import re
from collections import Counter
from itertools import zip_longest
from typing import NamedTuple
from unicodedata import east_asian_width

from ...output import compact
from .source import FRONT, LABEL, LEVELS, Para, Section, braced, plain, uncomment

SECTION_KINDS = ("intro", "related", "setup", "method", "results", "analysis", "discussion", "conclusion", "front")
ROLE_TO_KIND = {"设定": "setup", "方法": "method", "结果": "results", "分析": "analysis", "引入": "intro", "动机": "intro"}
SUMMARY_TITLE_KINDS = (
    ("front", ("摘要", "前置", "abstract")),
    ("intro", ("引言", "introduction")),
    ("conclusion", ("结论", "conclusion")),
)
# 启发式：判断句级 gist 或正文句子是否像实验/数据/训练设定（用于 mixed_setup_para）
SETUP_HINT_RE = re.compile(
    r"\d+\s*(?:条|次|步|个|组)\s*[×x*]\s*\d+"
    r"|数据|训练|样本|对照|配置|设定|参数|种子|生成|划分|上限|迭代|重复|批大小|学习率|轮"
    r"|dataset|train|baseline|seeds?|setup|iterations|repeats|batch|learning\s+rate|epochs",
    re.I,
)
# 强设置单句规则（用于 setup_sentence_in_results）：同句同时命中硬件模式与规模数字模式
SETUP_HARDWARE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:GPU|CPU|MCU)s?|RTX(?:\d{3,4})?|A100|H100|STM32[A-Za-z0-9]*|H743|F411"
    r"|Threadripper|Ryzen|Xeon|EPYC|Cortex-[ARM]\d+|Core\s+i[3579]|i[3579]-\d{4,5}[A-Za-z]*|(?-i:\d{4}X(?:3D)?))(?![A-Za-z0-9])"
    r"|微控制器|显卡",
    re.I,
)
SETUP_SCALE_RE = re.compile(r"\d+\s*(?:条|步|次)|上限|×|\d+\s*[x*]\s*\d+", re.I)
DEFAULT_KINDS = ("system", "dataset")
# 主对象交代失衡阈值（setup + method 节段数：最多/最少 >= 比值 且 最少 <= 上限）
COVERAGE_IMBALANCE_RATIO = 4
COVERAGE_IMBALANCE_MIN_PARAS = 2

_NORM_STRIP = re.compile(r"\\[,;:! ()]|[~${}\s]+")
_SENT_NORM = re.compile(r"\\times\b|\\[,;:! ()]|[~${}]")
_TABLE_ENV = re.compile(r"\\begin\{(table\*?|longtable)\}(.*?)\\end\{\1\}", re.S)
_TABULAR_BEGIN = re.compile(r"\\begin\{([a-zA-Z]*tabular[a-zA-Z]*\*?|longtable)\}")
_CAPTION = re.compile(r"\\caption\*?(?:\[[^\]]*\])?\s*\{")
_SPAN_MACRO = re.compile(r"\\(?:multicolumn|multirow)\b")
_SPLIT_TOK = re.compile(r"\\(?:begin|end)\{[^{}]+\}|\\\\\*?[ \t]*(?:\[[^\]]*\])?|\\.|[{}&]", re.S)
_RULE_CMDS = re.compile(
    r"\\(?:toprule|midrule|bottomrule|hline|addlinespace(?:\[[^\]]*\])?"
    r"|cmidrule(?:\([^)]*\))?\{[^{}]*\}|cline\{[^{}]*\})\s*"
)
_MIDRULE, _HLINE = re.compile(r"\\midrule\b"), re.compile(r"\\hline\b")
_NOISE_CELL = re.compile(r"^[\s\-–—·.,:;/%()（）\d]+$")
_ENV_TOKEN = re.compile(r"\\(begin|end)\{([^{}]+)\}")

_Occ = NamedTuple("_Occ", [("order", int), ("meta", dict), ("para", str), ("in_skel", bool), ("count", int)])


def _as_list(v) -> list:
    return [] if v is None else list(v) if isinstance(v, list) else [v]


def _norm_match(text: str) -> str:
    """轻量 TeX 规范化（去 $、\\( \\)、{ }、\\, 与 ~ 及空白）并转小写。"""
    return _NORM_STRIP.sub("", text).lower()


def _object_pattern(obj: dict) -> re.Pattern | None:
    terms = sorted(
        {norm for raw in (obj.get("name"), *_as_list(obj.get("aliases"))) if raw and (norm := _norm_match(str(raw)))},
        key=len, reverse=True,
    )
    return re.compile("|".join(re.escape(t) for t in terms)) if terms else None


def _norm_sent(text: str) -> str:
    return _SENT_NORM.sub(lambda m: "×" if m[0] == r"\times" else " ", text)


def _is_setup_text(text: str) -> bool:
    return bool(SETUP_HINT_RE.search(_norm_sent(text)))


def _is_strong_setup_sent(text: str) -> bool:
    norm = _norm_sent(text)
    return bool(SETUP_HARDWARE_RE.search(norm) and SETUP_SCALE_RE.search(norm))


# ---------------------------------------------------------------------------- 章节 kind 推断

def section_kinds(skel: dict, chains_fn) -> dict[int, tuple[str | None, bool]]:
    """返回 {id(sec): (kind, inferred)}。summary 节未写 kind 时按标题推断 front/intro/conclusion，否则归 summary。"""
    out: dict[int, tuple[str | None, bool]] = {}
    for sec, chain in chains_fn(skel):
        if (explicit := next((str(a["kind"]) for a in reversed(chain) if a.get("kind")), None)) is not None:
            out[id(sec)] = (explicit, False)
        elif sec.get("ref") == FRONT:
            out[id(sec)] = ("front", True)
        elif any(s.get("summary") for s in chain):
            hit = next(
                (kind for s in reversed(chain) if s is sec or s.get("summary")
                 for kind, keys in SUMMARY_TITLE_KINDS if any(k in str(s.get("title") or "").lower() for k in keys)),
                None,
            )
            out[id(sec)] = (hit, True) if hit else ("summary", False)
        else:
            top = Counter(ROLE_TO_KIND[p["role"]] for p in sec.get("paras") or [] if p.get("role") in ROLE_TO_KIND).most_common(2)
            out[id(sec)] = (top[0][0], True) if top and (len(top) == 1 or top[0][1] > top[1][1]) else (None, False)
    return out


# ---------------------------------------------------------------------------- LaTeX 表格解析

def _read_tex_args(text: str, pos: int, count: int) -> tuple[list[str], int]:
    args: list[str] = []
    while pos < len(text) and len(args) < count:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos < len(text) and text[pos] == "[":
            _, pos = braced(text, pos, "[]")
        elif pos < len(text) and text[pos] == "{":
            val, pos = braced(text, pos, "{}")
            args.append(val)
        else:
            break
    return args, pos


def _unwrap_spans(text: str) -> str:
    out, pos = [], 0
    for m in _SPAN_MACRO.finditer(text):
        if m.start() >= pos:
            out.append(text[pos : m.start()])
            args, pos = _read_tex_args(text, m.end(), 3)
            out.append(args[2] if len(args) == 3 else text[m.start() : pos])
    return "".join([*out, text[pos:]])


def _split_top(text: str, sep: str) -> list[str]:
    chunks, start, bd, ed = [], 0, 0, 0
    for m in _SPLIT_TOK.finditer(text):
        tok = m[0]
        if tok in "{}":
            bd = max(bd + (1 if tok == "{" else -1), 0)
        elif tok.startswith(("\\begin{", "\\end{")):
            ed = max(ed + (1 if tok[1] == "b" else -1), 0)
        elif not bd and not ed and ((sep == "&" and tok == "&") or (sep == "\\\\" and tok.startswith("\\\\"))):
            chunks.append(text[start : m.start()])
            start = m.end()
    return [*chunks, text[start:]] if start < len(text) else chunks


def extract_tables(sections: list[Section]) -> list[dict]:
    """从全部节的段落源码中提取 table / table* / longtable 及其单元格。"""
    tables = []
    for sec in sections:
        for p in sec.paras:
            for m in _TABLE_ENV.finditer(uncomment(p.body)):
                block, rows, body_rows = m[0], [], []
                if tm := _TABULAR_BEGIN.search(block):
                    _, start = _read_tex_args(block, tm.end(), 2 if tm[1].endswith(("*", "x")) else 1)
                    depth, end = 1, len(block)
                    for tok in _ENV_TOKEN.finditer(block, start):
                        if (depth := depth + (1 if tok[1] == "begin" else -1)) == 0:
                            end = tok.start()
                            break
                    parsed = [
                        (bool(_MIDRULE.search(raw)), bool(_HLINE.search(raw)), cells)
                        for raw in _split_top(block[start:end], "\\\\")
                        if any(cells := [plain(_RULE_CMDS.sub(" ", _unwrap_spans(c))).strip() for c in _split_top(raw, "&")])
                    ]
                    if parsed:
                        rows = [cells for _, _, cells in parsed]
                        bstart = (next((i for i, (mid, _, _) in enumerate(parsed) if i and mid), None)
                                  or next((i for i, (_, hl, _) in enumerate(parsed) if i and hl), None)
                                  or int(len(rows) > 1))
                        body_rows = rows[bstart:]
                labels, cap_m = LABEL.findall(block), _CAPTION.search(block)
                tables.append({"label": labels[0] if labels else "", "labels": labels,
                               "caption": plain(braced(block, cap_m.end() - 1)[0]) if cap_m else "",
                               "section": sec.ref, "para": p.id, "rows": rows, "body_rows": body_rows})
    return tables


# ---------------------------------------------------------------------------- 对象出现分析

def analyze_objects(skel: dict, sections: list[Section], chains_fn, depth_fn) -> tuple[list[dict], list[dict]]:
    """分析每个声明对象的出现记录与各节元信息。"""
    tables = {lb: t for t in extract_tables(sections) for lb in t["labels"]}
    actual = {p.id: p for s in sections for p in s.paras}
    src_by_ref = {s.ref: s for s in sections}
    skel_pids = {str(p.get("id", "")) for s in skel.get("sections") or [] for p in s.get("paras") or []}
    kinds = section_kinds(skel, chains_fn)

    sec_meta: list[dict] = []
    para_texts: list[tuple[dict, Para, bool, int, str]] = []
    for sec, chain in chains_fn(skel):
        ref, (kind, inferred) = sec.get("ref", ""), kinds[id(sec)]
        meta = {"ref": ref, "title": sec.get("title") or ref, "level": sec.get("level") or "section",
                "depth": depth_fn(sec), "kind": kind, "inferred": inferred, "summary": any(s.get("summary") for s in chain), "paras": []}
        sec_meta.append(meta)
        cand = [(actual[pid], True) for p in sec.get("paras") or []
                if not p.get("planned") and (pid := str(p.get("id", ""))) in actual and not actual[pid].is_float]
        seen = {p.id for p, _ in cand}
        cand += [(p, False) for p in (src_by_ref[ref].paras if ref in src_by_ref else ())
                 if not p.is_float and p.id not in skel_pids and p.id not in seen]
        meta["paras"] = [p.id for p, _ in cand]
        for p, in_skel in cand:
            para_texts.append((meta, p, in_skel, len(para_texts), _norm_match(plain(uncomment(p.body)))))

    results = []
    for obj in skel.get("objects") or []:
        pat = _object_pattern(obj)
        occs = [_Occ(idx, meta, p.id, in_skel, cnt)
                for meta, p, in_skel, idx, text in para_texts if pat and (cnt := len(pat.findall(text)))]
        tlabel = str(obj.get("table") or "").strip() or None
        tbl = tables.get(tlabel) if tlabel else None
        in_table = bool(tbl and pat and any(pat.search(_norm_match(c)) for r in tbl["rows"] for c in r)) if tlabel else None
        results.append({
            "id": str(obj.get("id") or obj.get("name") or ""), "kind": str(obj.get("kind") or "other"),
            "name": str(obj.get("name") or obj.get("id") or ""),
            "aliases": [str(a) for a in _as_list(obj.get("aliases"))], "rank": str(obj.get("rank") or "primary"),
            "default": bool(obj.get("default")),
            "per": [str(x) for x in _as_list(obj.get("per")) if str(x).strip()],
            "table": tlabel, "table_section": tbl["section"] if tbl else None, "in_table": in_table, "occs": occs,
        })
    return results, sec_meta


def _main_results_section(occs: list[_Occ]) -> dict | None:
    by_sec: dict[str, dict] = {}
    for o in occs:
        if not o.meta["summary"] and o.meta["kind"] == "results":
            by_sec.setdefault(o.meta["ref"], {**o.meta, "count": 0})["count"] += o.count
    return max(by_sec.values(), key=lambda x: x["count"]) if by_sec else None


# ---------------------------------------------------------------------------- skeleton check 规则

def check_objects(skel: dict, sections: list[Section], issues: list[dict], *, issue_fn, chains_fn, depth_fn) -> None:
    """对象清单检查：默认主体校验、前后置、仅表出现、设而未用、主对象层级/篇幅/方法节交代、指标按系统定义。"""
    if not (skel.get("objects") or []):
        return
    entries, sec_meta = analyze_objects(skel, sections, chains_fn, depth_fn)
    active = [m for m in sec_meta if not m["summary"]]
    setup_secs = [m for m in active if m["kind"] == "setup"]
    method_secs = [m for m in active if m["kind"] == "method"]
    use_secs = [m for m in active if m["kind"] in ("results", "analysis")]
    skel_refs = {m["ref"] for m in sec_meta}
    inf_setup = bool(setup_secs) and all(m["inferred"] for m in setup_secs)
    inf_use = bool(use_secs) and all(m["inferred"] for m in use_secs)
    default_sm = (setup_secs or method_secs or [{}])[0].get("ref", "")
    default_method = (method_secs or [{}])[0].get("ref", "")
    by_id = {e["id"]: e for e in entries}

    def add(level: str, code: str, msg: str, **kw) -> None:
        issues.append(issue_fn(level, code, msg, **{k: v for k, v in kw.items() if v is not None and v != ""}))

    default_of: dict[str, str] = {}
    for kind in DEFAULT_KINDS:
        defs = [e for e in entries if e["default"] and e["kind"] == kind]
        if len(defs) > 1:
            add("error", "object_default_duplicate",
                f"同一 kind（{kind}）最多只能有一个 default 对象：{'、'.join(d['name'] for d in defs)}", kind=kind)
        elif defs:
            default_of[kind] = defs[0]["id"]
    for e in entries:
        if e["default"] and e["kind"] not in DEFAULT_KINDS:
            add("error", "object_default_invalid",
                f"对象「{e['name']}」类型为 {e['kind']}，default 仅可用于 {' / '.join(DEFAULT_KINDS)}", object=e["id"])

    def eff_paras(target_kinds: tuple[str, ...]) -> dict[str, set[tuple[str, str]]]:
        all_p = {(m["ref"], pid) for m in active if m["kind"] in target_kinds for pid in m["paras"]}
        out = {e["id"]: {(o.meta["ref"], o.para) for o in e["occs"]
                         if not o.meta["summary"] and o.meta["kind"] in target_kinds} for e in entries}
        for kind, did in default_of.items():
            out[did] |= all_p - set().union(*(out[e["id"]] for e in entries if e["kind"] == kind))
        return out

    sm_paras, method_paras = eff_paras(("setup", "method")), eff_paras(("method",))

    def tag(m: dict) -> str:
        return f"{m['ref']}{'（推断）' if m['inferred'] else ''}"

    def loc(o: _Occ) -> dict:
        return {"para": o.para} if o.in_skel else {"section": o.meta["ref"]}

    primary_by_kind: dict[str, list[dict]] = {}
    for e in entries:
        name, oid = e["name"], e["id"]
        occs = [o for o in e["occs"] if not o.meta["summary"]]
        setup_occs = [o for o in occs if o.meta["kind"] == "setup"]
        use_occs = [o for o in occs if o.meta["kind"] in ("results", "analysis")]

        if use_occs and (not setup_occs or use_occs[0].order < setup_occs[0].order):
            u = use_occs[0]
            msg = (f"对象「{name}」在 {u.meta['kind']} 节（{tag(u.meta)}）首次出现，早于 setup 节（{tag(setup_occs[0].meta)}）"
                   if setup_occs else f"对象「{name}」已在 {u.meta['kind']} 节（{tag(u.meta)}）使用，"
                   f"但未在任何 setup 节正文交代{'（setup 节由段角色推断）' if inf_setup and not u.meta['inferred'] else ''}")
            add("warn", "object_used_before_setup", msg, object=oid, **loc(u))

        if e["table"] and e["in_table"] and not setup_occs:
            tsec = setup_secs[0]["ref"] if setup_secs else (e["table_section"] if e["table_section"] in skel_refs else "")
            add("warn", "object_table_only",
                f"对象「{name}」仅出现在表 {e['table']} 的单元格里，未在 setup 节正文交代{'（setup 节由段角色推断）' if inf_setup else ''}",
                object=oid, table=e["table"], section=tsec)

        if setup_occs and not use_occs:
            s = setup_occs[0]
            add("info", "object_setup_unused",
                f"对象「{name}」在 setup 节（{tag(s.meta)}）交代，但未在 results 或 analysis 节使用"
                f"{'（结果/分析节由段角色推断）' if inf_use and not s.meta['inferred'] else ''}",
                object=oid, **loc(s))

        if e["kind"] in ("metric", "other"):
            for sys_id in e["per"]:
                if (target := by_id.get(sys_id)) is not None and not (sm_paras[oid] & sm_paras[sys_id]):
                    tsec = next((o.meta["ref"] for o in target["occs"]
                                 if not o.meta["summary"] and o.meta["kind"] in ("setup", "method")), default_sm)
                    add("warn", "object_scope_undefined", f"指标 {name} 在系统 {target['name']} 上没有交代定义",
                        object=oid, scope=sys_id, section=tsec)

        if e["rank"] == "primary":
            primary_by_kind.setdefault(e["kind"], []).append(e)

    for kind, group in primary_by_kind.items():
        if len(group) < 2:
            continue
        res_group = [(e, m) for e in group if (m := _main_results_section(e["occs"])) is not None]
        if len({m["depth"] for _, m in res_group}) > 1:
            ref_e, ref_m = min(res_group, key=lambda item: item[1]["depth"])
            for e, m in res_group:
                if m["depth"] != ref_m["depth"]:
                    add("info", "object_rank_mismatch",
                        f"主对象「{e['name']}」的主结果节 {m['ref']}（{m['level']}）与同为 primary 的「{ref_e['name']}」"
                        f"（{ref_m['ref']}，{ref_m['level']}）不在同一层级{'（节类型含推断）' if m['inferred'] or ref_m['inferred'] else ''}",
                        object=e["id"], section=m["ref"])
        counts = [(e, len(sm_paras[e["id"]])) for e in group]
        min_n, max_n = min(n for _, n in counts), max(n for _, n in counts)
        if min_n <= COVERAGE_IMBALANCE_MIN_PARAS and max_n >= COVERAGE_IMBALANCE_RATIO * max(min_n, 1):
            detail = "、".join(f"{e['name']} {n} 段" for e, n in counts)
            add("info", "object_coverage_imbalance",
                f"同为 primary 的 {kind} 对象在 setup/method 节的交代段数失衡：{detail}", kind=kind, section=default_sm)
        if kind in DEFAULT_KINDS and any(method_paras[e["id"]] for e in group):
            for e in group:
                if not method_paras[e["id"]]:
                    add("warn", "object_method_missing", f"{e['name']} 在方法节没有交代",
                        object=e["id"], section=default_method)


def check_roles(skel: dict, sections: list[Section], issues: list[dict], stale_sents: set[str], *,
                issue_fn, chains_fn) -> None:
    """角色—章节匹配检查：role_in_results / result_in_setup / mixed_setup_para / setup_sentence_in_results。"""
    kinds, actual = section_kinds(skel, chains_fn), {p.id: p for s in sections for p in s.paras}
    for sec, chain in chains_fn(skel):
        if any(s.get("summary") for s in chain):
            continue
        ref, (kind, inferred) = sec.get("ref", ""), kinds[id(sec)]
        tag = f"{ref}{'（推断）' if inferred else ''}"
        for p in sec.get("paras") or []:
            pid, role = str(p.get("id", "")), p.get("role") or ""
            if kind == "results" and role in ("设定", "方法"):
                issues.append(issue_fn("warn", "role_in_results",
                                       f"results 节（{tag}）里的段 role 为“{role}”：设定或方法段不宜放在结果节", para=pid))
            elif kind in ("setup", "method") and role in ("结果", "分析", "总结"):
                issues.append(issue_fn("warn", "result_in_setup",
                                       f"{kind} 节（{tag}）里的段 role 为“{role}”：结果、分析或总结段不宜放在 {kind} 节", para=pid))
            body = ([plain(s) for s in actual[pid].sentences()]
                    if not p.get("planned") and pid in actual and not actual[pid].is_float else [])
            gists = [] if pid in stale_sents else [str(s.get("gist") or "") for s in p.get("sentences") or []]
            if role == "结果":
                texts, src = (gists, "gist") if p.get("sentences") else (body, "正文")
                if texts and (hits := sum(_is_setup_text(t) for t in texts)) * 2 > len(texts):
                    issues.append(issue_fn("info", "mixed_setup_para",
                                           f"段 role 为“结果”，但 {hits}/{len(texts)} 句的{src}含设定特征（启发式）：可能混入了数据、训练或对照设定",
                                           para=pid))
            if kind in ("results", "analysis") and role not in ("图表", "元信息"):
                for k, pair in enumerate(zip_longest(body, gists, fillvalue=""), 1):
                    if any(t and _is_strong_setup_sent(t) for t in pair):
                        issues.append(issue_fn("info", "setup_sentence_in_results",
                                               f"第 {k} 句同时含硬件与规模数字（{kind} 节 {tag}）：可能混入了实验设置句", para=pid))


# ---------------------------------------------------------------------------- inventory / --suggest

def format_inventory(skel: dict, sections: list[Section], *, as_json: bool, chains_fn, depth_fn) -> str:
    entries, sec_meta = analyze_objects(skel, sections, chains_fn, depth_fn)
    objs = []
    for e in entries:
        first_by_kind, counts_by_kind = {}, {}
        for o in e["occs"]:
            k = o.meta["kind"] or "unknown"
            counts_by_kind[k] = counts_by_kind.get(k, 0) + o.count
            first_by_kind.setdefault(k, {"section": o.meta["ref"], "title": o.meta["title"],
                                         "para": o.para, "inferred": o.meta["inferred"]})
        main_res = _main_results_section(e["occs"])
        objs.append({
            **{k: e[k] for k in ("id", "kind", "name", "rank", "default", "aliases", "per", "table", "in_table")},
            "first_by_kind": first_by_kind, "counts_by_kind": counts_by_kind, "total": sum(counts_by_kind.values()),
            "main_results": {k: main_res[k] for k in ("ref", "title", "level", "count")} if main_res else None,
        })
    inferred_sections = [m["ref"] for m in sec_meta if m["inferred"] and m["kind"]]
    if as_json:
        return compact({"objects": objs, "inferred_sections": inferred_sections}) + "\n"
    if not objs:
        return "骨架未声明 objects；可用 skeleton inventory --suggest 查看候选对象。\n"
    seen = {k for o in objs for k in o["counts_by_kind"]}
    cols = [k for k in (*SECTION_KINDS, "summary", "unknown") if k in seen or k in ("setup", "results")]
    headers = ["对象", "类型", "级别", *cols, "合计"]
    rows = [[f"{o['name']} ({o['id']})" if o["id"] and o["id"] != o["name"] else o["name"],
             o["kind"], o["rank"], *(str(o["counts_by_kind"].get(k, 0)) for k in cols), str(o["total"])] for o in objs]
    def w(s: str) -> int:
        return sum(2 if east_asian_width(ch) in "FW" else 1 for ch in s)
    widths = [max(w(h), *(w(r[i]) for r in rows)) for i, h in enumerate(headers)]

    def fmt(row: list[str]) -> str:
        return "  ".join((" " * max(widths[i] - w(v), 0) + v) if i >= 3 else (v + " " * max(widths[i] - w(v), 0))
                         for i, v in enumerate(row))

    lines = [f"对象清单（{len(objs)} 个对象）", "", "出现次数（按节类型）：", fmt(headers), *(fmt(r) for r in rows), "", "首次出现位置："]
    for o in objs:
        firsts = [f"{k}{'*' if loc['inferred'] else ''}→{loc['section']}({loc['para']})" for k, loc in o["first_by_kind"].items()]
        tbl = f"；表 {o['table']} {'✓' if o['in_table'] else '✗'}" if o["table"] else ""
        lines.append(f"- {o['name']} ({o['id']}) [{o['kind']}/{o['rank']}]：" + ("，".join(firsts) if firsts else "（正文未出现）") + tbl)
    return "\n".join([*lines, "\n* 表示该节类型为推断。"] if inferred_sections else lines) + "\n"


def format_suggest(sections: list[Section], *, as_json: bool) -> str:
    """从表格首列和带 \\label 的节标题提取候选对象（只读、不写文件）。"""
    tables = [{"label": t["label"], "labels": t["labels"], "caption": t["caption"], "items": items}
              for t in extract_tables(sections)
              if (items := list(dict.fromkeys(c for r in t["body_rows"] if r and (c := r[0].strip()) and not _NOISE_CELL.match(c))))]
    secs = [{"ref": s.ref, "title": plain(s.title), "level": LEVELS[max(s.level, 1) - 1]}
            for s in sections if s.has_label and s.ref != FRONT]
    if as_json:
        return compact({"tables": tables, "sections": secs}) + "\n"
    lines = ["候选对象建议（只读，未修改 skeleton.yaml）：", "\n## 表格首列候选"]
    for t in tables:
        cap = f" — {t['caption']}" if t["caption"] else ""
        lines += [f"- 表 {t['label'] or '无 label'}{cap}：", *(f"    - {x}" for x in t["items"])]
    lines += ([] if tables else ["（未检测到带正文行的表格）"]) + ["\n## 带 \\label 的节标题候选"]
    lines += [f"- [{s['level']}] {s['ref']}：{s['title']}" for s in secs] or ["（未检测到带 \\label 的节）"]
    return "\n".join([*lines, "\n提示：挑选需追踪的并列系统、数据集、基线或指标，写入 skeleton.yaml 顶层 objects: 列表。"]) + "\n"
