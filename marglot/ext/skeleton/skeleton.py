"""论证骨架（marglot.skeleton.v1）：生成空骨架、检查、三种视图（结构 / 按问题 / 主张索引）。格式与词表见 docs/skeleton.md。"""

from __future__ import annotations

from pathlib import Path

import re

import yaml

from .source import LEVELS as SECTION_LEVELS
from .source import Para, Section, parse, plain

SCHEMA = "marglot.skeleton.v1"
SENTENCE_ROLES = ("主张", "证据", "解释", "举例", "限定", "过渡", "框架", "定义", "小结")
RELS = ("展开", "因此", "因为", "对比", "并列", "让步", "递进")
FROM_RELS = (*RELS, "转折")  # 段与上一段的关系（段的 from）
REASONING = ("因此", "因为", "对比", "让步", "递进")  # 句间有推理的关系
PARA_ROLES = ("引入", "动机", "方法", "设定", "结果", "分析", "总结", "路标", "定义", "图表", "元信息")
NO_CLAIM = ("图表", "元信息")  # 不要求 claim 的段 role（图表块；标题、作者、关键词等）
SIGNPOST = "路标"              # 不要求“主张”句
UNSUPPORTED = (SIGNPOST, *NO_CLAIM)  # 不要求 supports 挂到本节 parts 的段 role
UNPOINTED = ("过渡", "框架")         # 段写了 points 时，不要求对应要点的句 role
ROUNDUP = ("主张", "小结")           # 总结性块里同时回答 ≥2 个问题的这类句子视为收束句
LONG_POINT = 4                       # 一个要点由这么多句服务时提示“可能写长了”
WORDY_CHARS = 120                    # 段正文字数 / 要点数超过它时提示“可能写长了”
HINT_CHARS = 20
EN_DROP = 2                          # 英文比中文少这么多句，或
EN_MIN_ZH, EN_RATIO = 3, 0.8         # 中文 ≥3 句且英文句数 ≤ 中文的 80% 时，提示英文可能合并 / 删去了句子
LEVELS = ("error", "warn", "info")

HEADER = f"""# 论证骨架（{SCHEMA}）。说明见 Marglot 文档的“论证骨架”一节。
# 节 level：{"、".join(SECTION_LEVELS)}；answers：本节服务的问题；summary: true 为总结性节（摘要/前置、引言、结论）
# 段 role：{"、".join(PARA_ROLES)}
# 句 role：{"、".join(SENTENCE_ROLES)}；rel（与上一句的关系，首句可省）：{"、".join(RELS)}
# 选填承接：节 takes / gives（接过什么 / 交出什么）、takes_from（接自哪节或哪个问题，默认上一个非旁支节）、branch: true（旁支）；段 from（与上一段的关系：{"、".join(FROM_RELS)}）、
#   link（接住上一段的什么）、supports（支撑本节 answer 的哪一部分）；句 link（接住前文的哪个东西）
# 选填支撑链：全文与节 parts（把 thesis / answer 拆成几部分）；段与子节 supports 取所在节（顶层节取全文）parts 之一
# 选填要点：段 points（本段要写的几个要点），句 point（要点序号或文字）；段 planned: true 为骨架里先写、尚无正文的段
"""


def as_list(v) -> list:
    """选填字段：一个值或列表。"""
    return [] if v is None else list(v) if isinstance(v, list) else [v]


def homes_of(p: dict) -> list[str]:
    """段的 home：一个 key 或 key 列表（一段多个主张）。"""
    return as_list(p.get("home"))


def load(path: Path) -> dict | None:
    if not path.is_file():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


# ---------------------------------------------------------------------------- extract

def extract(sections: list[Section], doc: str, only: str | None = None, sentences: bool = False) -> str:
    """空骨架 YAML：节结构与层级、段编号与指纹（跳过图表块）；sentences 时每句给原文前 20 字作提示（hint，check 不读）。"""
    out = []
    for sec in sections:
        if only and sec.ref != only:
            continue
        paras = []
        for p in sec.paras:
            if p.is_float:
                continue
            item = {"id": p.id, "zh": p.sha, "role": "", "claim": ""}
            if sentences:
                item["sentences"] = [{"role": "", **({"rel": ""} if k else {}), "gist": "", "hint": s[:HINT_CHARS].strip()}
                                     for k, s in enumerate(p.sentences())]
            paras.append(item)
        out.append({"ref": sec.ref, "title": sec.title, "level": SECTION_LEVELS[max(sec.level, 1) - 1],
                    "question": "", "answer": "", "paras": paras})
    if only and not out:
        raise KeyError(f"正文里没有节 {only}")
    data = {"schema": SCHEMA, "doc": doc, "thesis": "", "questions": {"Q1": ""}, "sections": out}
    return HEADER + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000)


# ---------------------------------------------------------------------------- 节树与位置记录

def depth(sec: dict) -> int:
    lv = sec.get("level") or "section"
    return SECTION_LEVELS.index(lv) if lv in SECTION_LEVELS else 0


def chains(skel: dict) -> list[tuple[dict, list[dict]]]:
    """[(节, 从顶层到本节的祖先链)]：父节是前面最近的更高层节。"""
    out, stack = [], []
    for sec in skel.get("sections") or []:
        while stack and depth(stack[-1]) >= depth(sec):
            stack.pop()
        stack.append(sec)
        out.append((sec, list(stack)))
    return out


def places(skel: dict) -> list[dict]:
    """每个段与句的位置记录（文中顺序）。answers 为自身所标；scope 为所在节及祖先节的 answers；
    summary 为所在节或祖先节是总结性节。"""
    out = []
    for sec, chain in chains(skel):
        base = {"ref": sec.get("ref", ""), "title": sec.get("title") or sec.get("ref", ""),
                "path": " › ".join(s.get("title") or s.get("ref", "") for s in chain),
                "scope": sorted({q for s in chain for q in s.get("answers") or []}),
                "summary": any(s.get("summary") for s in chain)}
        for p in sec.get("paras") or []:
            pid = str(p.get("id", ""))
            out.append({**base, "para": pid, "sentence": None, "role": p.get("role", ""), "text": p.get("claim", ""),
                        "answers": list(p.get("answers") or []), "homes": homes_of(p), "cites": list(p.get("cites") or [])})
            for k, s in enumerate(p.get("sentences") or [], 1):
                out.append({**base, "para": pid, "sentence": k, "role": s.get("role", ""), "text": s.get("gist") or s.get("hint", ""),
                            "answers": list(s.get("answers") or []), "homes": [], "cites": list(s.get("cites") or [])})
    return out


def claims(skel: dict, recs: list[dict] | None = None) -> list[dict]:
    """主张索引：每个 key 的主场段与全部引用处（段 / 句），按主场出现顺序；只被引用、没有主场的 key 排在最后。"""
    recs = places(skel) if recs is None else recs
    index: dict[str, dict] = {}
    for r in recs:
        for key in r["homes"]:
            index.setdefault(key, {"key": key, "homes": [], "refs": []})["homes"].append(r)
    for r in recs:
        for key in r["cites"]:
            index.setdefault(key, {"key": key, "homes": [], "refs": []})["refs"].append(r)
    return list(index.values())


def by_question(skel: dict, recs: list[dict] | None = None) -> list[dict]:
    """按问题：每个 Q 下服务它的节、主场段（段自身或所在节标了 Q）、其余自身标了 Q 的段 / 句（引用处）。"""
    recs = places(skel) if recs is None else recs
    out = []
    for q, text in (skel.get("questions") or {}).items():
        secs = [{"ref": sec.get("ref", ""), "title": sec.get("title") or sec.get("ref", ""),
                 "para": str((sec.get("paras") or [{}])[0].get("id") or "") or None}
                for sec, _ in chains(skel) if q in (sec.get("answers") or [])]
        homes = [r for r in recs if r["homes"] and (q in r["answers"] or q in r["scope"])]
        refs = [r for r in recs if q in r["answers"] and not r["homes"]]
        out.append({"q": q, "text": text, "sections": secs, "homes": homes, "refs": refs})
    return out


def home_labels(index: list[dict]) -> dict[str, str]:
    """key → “主场 res-06：<claim 前 20 字>”（骨架里只写 key，给人看时换成这种形式）。"""
    out = {}
    for c in index:
        if c["homes"]:
            h = c["homes"][0]
            text = h["text"] if len(h["text"]) <= HINT_CHARS else h["text"][:HINT_CHARS] + "…"
            out[c["key"]] = f"主场 {h['para']}：{text}"
    return out


def views(skel: dict) -> dict:
    """接口给前端的两种视图（与 show --by-question / --claims 同一份数据）与 key 的可读标签。"""
    recs = places(skel)
    index = claims(skel, recs)
    return {"by_question": by_question(skel, recs), "claims": index, "labels": home_labels(index)}


# ---------------------------------------------------------------------------- check

def issue(level: str, code: str, message: str, **where) -> dict:
    return {"level": level, "code": code, "message": message, **where}


def _at(r: dict) -> tuple[str, dict]:
    """位置记录 → （提示用的“第 k 句”/“此段”，issue 的定位字段）。"""
    if r["sentence"]:
        return f"第 {r['sentence']} 句", {"para": r["para"], "sentence": r["sentence"]}
    return "此段", {"para": r["para"]}


def _check_sentences(p: dict, actual: list[str] | None, add) -> None:
    sents = p.get("sentences") or []
    if not sents:
        return
    if p.get("role") != SIGNPOST and not any(s.get("role") == "主张" for s in sents):
        add("warn", "no_claim_sentence", "句子级段落没有“主张”句")
    if actual is not None and len(actual) != len(sents):
        add("warn", "sentence_count", f"句数 {len(sents)} 与正文切出的 {len(actual)} 句不一致")
    for k, s in enumerate(sents, 1):
        if s.get("role") and s["role"] not in SENTENCE_ROLES:
            add("error", "unknown_role", f"第 {k} 句的 role “{s['role']}”不在词表内", sentence=k)
        if s.get("rel") and s["rel"] not in RELS:
            add("error", "unknown_rel", f"第 {k} 句的 rel “{s['rel']}”不在词表内", sentence=k)
        if k > 1 and not s.get("rel"):
            add("warn", "missing_rel", f"第 {k} 句缺 rel（与上一句的关系）", sentence=k)
    _hint_sentences(sents, add)


def _hint_sentences(sents: list[dict], add) -> None:
    """疑点提示（info，只看已填的 rel）：整段只有展开 / 并列；连续并列项前没有点明它们是什么的句子。"""
    rels = [s.get("rel") for s in sents[1:] if s.get("rel")]
    if len(sents) >= 4 and rels and not set(rels) & set(REASONING):
        add("info", "list_only", f"这段可能只有罗列、没有推理：{len(sents)} 句的句间关系只有{'/'.join(sorted(set(rels)))}，"
            f"没有{'、'.join(REASONING)}")
    k = 1
    while k < len(sents):  # 第 start 句之后连续 rel=并列：start..k 是一组并列项
        start = k
        while k < len(sents) and sents[k].get("rel") == "并列":
            k += 1
        n = k - start + 1
        if n >= 3 and not any(x.get("role") in ("主张", "框架") for x in sents[:start]):  # 首项自身是框架句也算点明
            add("info", "unframed_parallel", f"第 {start}–{k} 句并列 {n} 项，前面没有框架或主张句："
                "可能缺一句点明这些并列项是什么", sentence=start)
        k += 1


def _check_blind(report: dict, actual: dict[str, Para], issues: list[dict]) -> None:
    fingerprints = report.get("fingerprints", {})

    def add(item, code, message, **where):
        pid = item["id"]
        changed = pid in fingerprints and pid in actual and fingerprints[pid] != actual[pid].sha
        level, prefix = ("info", "盲读（已改，待重新盲读）：") if changed else ("warn", "盲读：")
        issues.append(issue(level, code, f"{prefix}{message}——{item['why']}", para=pid, **where))

    for item in report["loose"]:
        add(item, "blind_loose", "读着散")
    for item in report["breaks"]:
        k = item["sentence"]
        add(item, "blind_break", f"第 {k - 1}→{k} 句接不上", sentence=k)


def check(skel: dict, sections: list[Section], en: list[Section] | None = None,
          blind: dict | None = None) -> list[dict]:
    """检查骨架，附英文句数对照（en）与最近一次中文盲读的问题（blind）。"""
    issues: list[dict] = []
    actual = {p.id: p for s in sections for p in s.paras}
    qids = set((skel.get("questions") or {}).keys())
    if skel.get("schema") != SCHEMA:
        issues.append(issue("error", "schema", f"schema 应为 {SCHEMA}"))
    seen: set[str] = set()
    for sec in skel.get("sections") or []:
        ref = sec.get("ref", "")
        if sec.get("level") and sec["level"] not in SECTION_LEVELS:
            issues.append(issue("error", "unknown_level", f"节 {ref} 的 level “{sec['level']}”不在词表内", section=ref))
        for q in sec.get("answers") or []:
            if q not in qids:
                issues.append(issue("error", "unknown_question", f"节 {ref} 服务的 {q} 不在全文 questions 里", section=ref))
        # 只有直接含论证段的节要求 question（只含子节的父节不要求）
        if not sec.get("question") and any(p.get("role") not in NO_CLAIM for p in sec.get("paras") or []):
            issues.append(issue("warn", "missing_question", f"节 {ref} 缺 question（这节回答什么）", section=ref))
        for p in sec.get("paras") or []:
            pid = str(p.get("id", ""))
            seen.add(pid)

            def add(level, code, message, **where):
                issues.append(issue(level, code, message, para=pid, **where))

            real = actual.get(pid)
            if p.get("planned"):  # 先写骨架、尚无正文的段：不比对正文
                if real is not None:
                    add("info", "planned_written", "正文已有此段：可去掉 planned 并补上指纹 zh")
                real = None
            elif real is None:
                add("error", "unknown_para", "骨架里的段在正文中不存在")
            elif p.get("zh") != real.sha:
                add("warn", "stale", f"骨架过期：段指纹 {p.get('zh') or '（无）'}，正文现为 {real.sha}")
            if p.get("role") and p["role"] not in PARA_ROLES:
                add("error", "unknown_role", f"段 role “{p['role']}”不在词表内")
            if not p.get("claim") and p.get("role") not in NO_CLAIM:
                add("error", "missing_claim", "段缺 claim（一句话主张）")
            if p.get("from") and p["from"] not in FROM_RELS:
                add("error", "unknown_rel", f"段 from “{p['from']}”不在词表内")
            _check_sentences(p, real.sentences() if real else None, add)
            _check_points(p, real.sentences() if real else None, add)
    _hint_sections(skel, issues)
    _check_parts(skel, issues)
    _check_summaries(skel, issues)
    if en is not None:
        _check_en(skel, sections, en, issues)

    recs = places(skel)
    for r in recs:
        here, where = _at(r)
        for q in r["answers"]:
            if q not in qids:
                issues.append(issue("error", "unknown_question", f"{here}标的 {q} 不在全文 questions 里", **where))
    index = claims(skel, recs)
    labels = home_labels(index)
    for c in index:
        key, homes = c["key"], c["homes"]
        if not homes:
            for r in c["refs"]:
                here, where = _at(r)
                issues.append(issue("error", "dangling_cite", f"{here}cites 的 “{key}” 没有对应的 home", **where))
            continue
        if len(homes) > 1:
            issues.append(issue("error", "duplicate_home", f"观点只设一个主场：home “{key}” 出现 {len(homes)} 次"
                                f"（{'、'.join(h['para'] for h in homes)}）", home=key))
        if all(h["summary"] for h in homes) and all(r["summary"] for r in c["refs"]):
            issues.append(issue("warn", "summary_only", f"主张 “{key}” 只在摘要/引言/结论出现，正文没有对应段",
                                para=homes[0]["para"], home=key))
        scope = sorted({q for h in homes for q in h["scope"]})
        for r in c["refs"]:  # 引用处标的问题与主场所在节服务的问题毫无交集
            if scope and r["answers"] and not set(r["answers"]) & set(scope):
                here, where = _at(r)
                issues.append(issue("warn", "question_mismatch",
                                    f"问题归属不一致：{here}标 {'、'.join(r['answers'])}，所引{labels[key]}"
                                    f"（{homes[0]['path']}）所在节服务 {'、'.join(scope)}", home=key, **where))
    for pid, real in actual.items():
        if pid not in seen and not real.is_float:
            issues.append(issue("info", "uncovered", "正文段落未写入骨架", para=pid))
    if blind is not None:
        _check_blind(blind, actual, issues)
    issues.sort(key=lambda x: LEVELS.index(x["level"]))
    return issues


def sources(skel: dict) -> dict[int, list[dict]]:
    """节 id → 本节接过的来源 [{name, gives, sec}]（sec 为来源节，问题与全文 parts 为 None）。
    takes_from 显式给（节 ref、问题编号或全文 parts 之一，可写列表）；不写时为同一父节下的上一节（跳过旁支节）。
    旁支节不在其中；对不上的 takes_from 值记 name=None（check 报 unknown_source）。"""
    qs = skel.get("questions") or {}
    parts = [str(x) for x in as_list(skel.get("parts"))]
    by_ref = {s.get("ref"): s for s in skel.get("sections") or []}
    out: dict[int, list[dict]] = {}
    prev: dict[int, dict] = {}  # 父节 id → 已见的最后一个非旁支子节
    for sec, chain in chains(skel):
        if sec.get("branch"):
            continue
        parent = id(chain[-2]) if len(chain) > 1 else 0
        before, prev[parent] = prev.get(parent), sec
        if sec.get("takes_from") is None:
            src = [before] if before is not None else []
        else:
            src = [by_ref.get(v, v) for v in as_list(sec["takes_from"])]
        out[id(sec)] = [{"name": s.get("title") or s.get("ref", ""), "gives": (s.get("gives") or "").strip(), "sec": s}
                        if isinstance(s, dict) else
                        {"name": s, "gives": str(qs[s]), "sec": None} if s in qs else
                        {"name": f"全文“{s}”", "gives": str(s), "sec": None} if str(s) in parts else
                        {"name": None, "gives": str(s), "sec": None} for s in src]
    return out


def _hint_sections(skel: dict, issues: list[dict]) -> None:
    """节写了 takes 时，与来源（takes_from，默认同一父节下的上一个非旁支节）交出的文字对照：没写或文字不同（互不包含）给 info；
    服务新问题的入口节开头没点明问题给 info。"""
    src = sources(skel)
    for sec, chain in chains(skel):
        ref = sec.get("ref", "")
        for x in src.get(id(sec), []):
            if x["name"] is None:
                issues.append(issue("error", "unknown_source", f"节 {ref} 的 takes_from “{x['gives']}”不是节 ref、问题编号或全文 parts",
                                    section=ref))
        _question_lead(sec, chain, issues)
        takes = (sec.get("takes") or "").strip()
        got = [x for x in src.get(id(sec), []) if x["name"]]
        if not takes or not got or any(x["gives"] and (takes in x["gives"] or x["gives"] in takes) for x in got):
            continue
        names = "、".join(x["name"] for x in got)
        if not any(x["gives"] for x in got):
            msg = f"本节写了接过“{takes}”，来源 {names} 没写 gives：可能承接没交代，请对照两者"
        else:
            msg = f"承接可能对不上：本节接过“{takes}”，来源交出：" + "；".join(f"{x['name']}“{x['gives']}”" for x in got if x["gives"]) \
                + "，请对照两者文字"
        issues.append(issue("info", "takes_gives", msg, section=ref))


LEADS = (SIGNPOST, "引入")  # 入口节首段是这些 role 时视为已点明问题


def _question_lead(sec: dict, chain: list[dict], issues: list[dict]) -> None:
    """takes_from 写了问题编号的节（“这一问”的入口节，接的是引言提出的问题），第一个子节之前没有自己的段，
    或首段既没标 answers、role 也不是路标 / 引入、首句也不是框架句：可能缺一句点明它回答哪个问题的开头。
    依赖链上的方法、设置小节不报：它们接的是前文定义，不必重述问题。"""
    eff = {q for s in chain for q in as_list(s.get("answers"))} & set(map(str, as_list(sec.get("takes_from"))))
    if not eff or any(s.get("summary") for s in chain):
        return
    first = (sec.get("paras") or [None])[0]
    if first and (first.get("answers") or first.get("role") in LEADS
                  or ((first.get("sentences") or [{}])[0].get("role") == "框架")):
        return
    issues.append(issue("info", "question_lead", f"节 {sec.get('title') or sec.get('ref', '')} 是回答 {'、'.join(sorted(eff))} 的入口节，"
                        "这一节可能缺一句点明它回答哪个问题的开头", section=sec.get("ref", "")))


def _point_index(points: list, v) -> int | None:
    """句的 point：要点序号（从 1 起）或要点文字 → 下标；对不上为 None。"""
    if isinstance(v, int) or str(v).isdigit():
        return int(v) - 1 if 1 <= int(v) <= len(points) else None
    return points.index(v) if v in points else None


def _check_points(p: dict, actual: list[str] | None, add) -> None:
    """段写了 points 时：要点没写进正文（warn）；句不对应要点、要点写长了、段太长（info）。"""
    points = as_list(p.get("points"))
    if not points:
        return
    if actual is not None:
        chars = sum(len(re.sub(r"\s+", "", plain(s))) for s in actual)
        if chars > WORDY_CHARS * len(points):
            add("info", "wordy", f"这段可能写长了：正文 {chars} 字、{len(points)} 个要点，"
                f"平均每个要点 {chars // len(points)} 字（超过 {WORDY_CHARS}）")
    sents = p.get("sentences") or []
    if not sents:
        return
    served: list[list[int]] = [[] for _ in points]
    for k, s in enumerate(sents, 1):
        if s.get("point") is None:
            if s.get("role") not in UNPOINTED:
                add("info", "extra_sentence", f"第 {k} 句可能不对应任何要点（可删候选）", sentence=k)
            continue
        i = _point_index(points, s["point"])
        if i is None:
            add("warn", "unknown_point", f"第 {k} 句的 point “{s['point']}”不是本段 points 的序号或文字", sentence=k)
        else:
            served[i].append(k)
    for i, ks in enumerate(served):
        if not ks:
            add("warn", "point_missing", f"要点 {i + 1}“{points[i]}”没写进正文：没有句子的 point 指向它")
        elif len(ks) >= LONG_POINT:
            add("info", "long_point", f"要点 {i + 1}“{points[i]}”由 {len(ks)} 句（第 {'、'.join(map(str, ks))} 句）服务："
                "这个要点可能写长了", sentence=ks[0])


def _check_parts(skel: dict, issues: list[dict]) -> None:
    """支撑链：全文或节写了 parts 时，每部分要有段或子节的 supports 指向它（warn）；节内段没挂上（info，孤段）。"""
    kids: dict[int, list[dict]] = {}
    for sec, chain in chains(skel):
        kids.setdefault(id(chain[-2]) if len(chain) > 1 else id(skel), []).append(sec)
    for holder in (skel, *(skel.get("sections") or [])):
        parts = as_list(holder.get("parts"))
        if not parts:
            continue
        paras = [p for p in (holder.get("paras") or []) if p.get("role") not in UNSUPPORTED] if holder is not skel else []
        used = {v for x in (*paras, *kids.get(id(holder), [])) for v in as_list(x.get("supports"))}
        name = "全文主旨" if holder is skel else f"节 {holder.get('title') or holder.get('ref', '')} 答案"
        where = {} if holder is skel else {"section": holder.get("ref", "")}
        for part in parts:
            if part not in used:
                issues.append(issue("warn", "part_unsupported", f"{name}的“{part}”这一部分可能没有展开："
                                    "没有段或子节的 supports 指向它", **where))
        for p in paras:
            if not set(as_list(p.get("supports"))) & set(parts):
                issues.append(issue("info", "orphan_para", f"这段可能没挂到本节结论上（孤段）：supports 不在本节 parts"
                                    f"（{'、'.join(map(str, parts))}）里", para=str(p.get("id", ""))))


def _check_summaries(skel: dict, issues: list[dict]) -> None:
    """总结覆盖：每个总结性顶层块（摘要、引言、结论各自）的段 / 句 answers 合起来要覆盖全文全部问题（块内一个都没标时不查）；
    块内同时回答 ≥2 个问题的主张 / 小结句视为收束句，漏了问题给 info。"""
    qs = skel.get("questions") or {}
    blocks: dict[int, tuple[dict, set]] = {}
    for sec, chain in chains(skel):
        top = next((s for s in chain if s.get("summary")), None)
        if top is None:
            continue
        got = blocks.setdefault(id(top), (top, set()))[1]
        for p in sec.get("paras") or []:
            got |= set(as_list(p.get("answers")))
            for k, s in enumerate(p.get("sentences") or [], 1):
                ans = as_list(s.get("answers"))
                got |= set(ans)
                miss = [q for q in qs if q not in ans]
                if s.get("role") in ROUNDUP and len(ans) >= 2 and miss:
                    issues.append(issue("info", "summary_roundup", f"第 {k} 句像收束句（回答 {'、'.join(ans)}），"
                                        f"但没提 {'、'.join(f'{q} {qs[q]}' for q in miss)}",
                                        para=str(p.get("id", "")), sentence=k))
    for top, got in blocks.values():
        name = top.get("title") or top.get("ref", "")
        for q in qs:
            if got and q not in got:
                issues.append(issue("warn", "summary_missing", f"{name} 未总结 {q}（{qs[q]}）：块内没有段或句的 answers 含 {q}",
                                    section=top.get("ref", "")))


def _check_en(skel: dict, sections: list[Section], en: list[Section], issues: list[dict]) -> None:
    """英文句数明显少于中文（同编号段逐段比）：英文可能合并或删去了句子、丢了衔接（info）。
    列表段不比：条目标题在中文里自成一句（“预测。”），英文常写成“Prediction:”。"""
    skel_paras = {str(p.get("id")): p for sec in skel.get("sections") or [] for p in sec.get("paras") or []}
    en_paras = {p.id: p for s in en for p in s.paras}
    for p in (p for s in sections for p in s.paras):
        other = en_paras.get(p.id)
        if other is None or p.is_float or re.search(r"\\item\b", p.body):
            continue
        n, m = len(p.sentences()), len(other.sentences())
        if not (n - m >= EN_DROP or (n >= EN_MIN_ZH and m <= EN_RATIO * n)):
            continue
        marked = []  # 骨架里标了 link / point 的句：英文合并后最可能丢的就是它们
        for k, s in enumerate(skel_paras.get(p.id, {}).get("sentences") or [], 1):
            tags = ([f"link “{s['link']}”"] if s.get("link") else []) + \
                ([f"要点 {s['point']}"] if s.get("point") is not None else [])
            if tags:
                marked.append(f"第 {k} 句（{'；'.join(tags)}）")
        issues.append(issue("info", "en_sentence_drop", f"英文 {m} 句、中文 {n} 句：英文可能合并或删去了句子，核对衔接是否还在"
                            + (f"；骨架标了承接 / 要点的句：{'、'.join(marked)}" if marked else ""), para=p.id))


def para_status(issues: list[dict]) -> dict:
    """逐段状态：最严重的问题等级（没有问题为 ok）与该段的问题列表。"""
    out: dict = {}
    for it in issues:
        if "para" not in it:
            continue
        cur = out.setdefault(it["para"], {"status": "ok", "issues": []})
        cur["issues"].append(it)
        if cur["status"] == "ok" or LEVELS.index(it["level"]) < LEVELS.index(cur["status"]):
            cur["status"] = it["level"]
    return out


# ---------------------------------------------------------------------------- show

def _name(title: str, ref: str) -> str:
    """节名：标题（\\label）；没有 label 时 ref 就是标题，不重复。"""
    return title if not ref or title == ref else f"{title}（{ref}）"


def _loc(r: dict) -> str:
    return r["para"] + (f" 句{r['sentence']}" if r["sentence"] else "")


def _cites(keys: list[str], labels: dict[str, str]) -> str:
    return " →" + "；".join(labels.get(k, f"{k}（无主场）") for k in keys) if keys else ""


def _qs(qs: list[str]) -> str:
    return f" ({','.join(qs)})" if qs else ""


def link_text(x: dict) -> str:
    """承接字段：〈承上：递进；接：…；支撑：…〉（没填则空）。"""
    parts = [f"{k}：{'、'.join(map(str, as_list(x[f])))}" for f, k in (("from", "承上"), ("link", "接"), ("supports", "支撑"))
             if x.get(f)]
    if x.get("point") is not None:
        parts.append(f"要点：{x['point']}")
    return f" 〈{'；'.join(parts)}〉" if parts else ""


def outline_text(x: dict) -> str:
    """节 / 全文的 parts、段的 points：｛分：a · b｝｛要点：1 a · 2 b｝（没填则空）。"""
    out = ""
    if x.get("parts"):
        out += f" ｛分：{' · '.join(map(str, as_list(x['parts'])))}｝"
    if x.get("points"):
        out += f" ｛要点：{' · '.join(f'{k} {v}' for k, v in enumerate(as_list(x['points']), 1))}｝"
    return out + (" 〔待写〕" if x.get("planned") else "")


def show(skel: dict, mode: str = "tree") -> str:
    """Markdown 文本。tree：节（#/##/### 按层级）→ 段 [role] claim → 句 [role|rel] gist；
    question：每个问题下的节、主场与引用处；claims：每个主张 key 的主场与引用处。"""
    recs = places(skel)
    index = claims(skel, recs)
    labels = home_labels(index)
    lines = [f"主旨：{skel.get('thesis') or '（未写 thesis）'}{outline_text(skel)}", ""]
    qs = skel.get("questions") or {}
    if qs:
        lines += ["问题：" + "；".join(f"{k} {v}" for k, v in qs.items()), ""]
    if mode == "question":
        for g in by_question(skel, recs):
            lines.append(f"# {g['q']} {g['text']}")
            lines.append("节：" + ("、".join(_name(s["title"], s["ref"]) for s in g["sections"]) or "—"))
            lines.append("主场：")
            lines += [f"- {_loc(r)} [{r['role'] or '?'}] {r['text'] or '—'}（{r['title']}）⌂{','.join(r['homes'])}"
                      for r in g["homes"]] or ["- —"]
            lines.append("引用处：")
            lines += [f"- {_loc(r)} [{r['role'] or '?'}] {r['text'] or '—'}（{r['title']}）{_cites(r['cites'], labels)}"
                      for r in g["refs"]] or ["- —"]
            lines.append("")
    elif mode == "claims":
        for c in index:
            lines.append(f"## {c['key']}")
            lines += [f"- 主场 {h['para']}（{h['path']}）：{h['text'] or '—'}{_qs(h['answers'] or h['scope'])}"
                      for h in c["homes"]] or ["- 主场：（无）"]
            lines += [f"- 引用 {_loc(r)}（{r['title']}）：{r['text'] or '—'}{_qs(r['answers'])}" for r in c["refs"]]
            lines.append("")
    else:
        for sec, _ in chains(skel):
            tags = [",".join(sec.get("answers") or []), "总结性" if sec.get("summary") else ""]
            lines.append(f"{'#' * (depth(sec) + 1)} {_name(sec.get('title') or sec.get('ref', ''), sec.get('ref', ''))}"
                         + "".join(f"〔{t}〕" for t in tags if t))
            if sec.get("question") or sec.get("answer") or sec.get("paras"):  # 只含子节的父节不写空问答
                lines.append(f"- 问：{sec.get('question') or '—'}")
                lines.append(f"- 答：{sec.get('answer') or '—'}")
            lines += [f"- {k}：{sec[f]}" for f, k in (("takes", "接"), ("gives", "交")) if sec.get(f)]
            if sec.get("parts") or sec.get("supports"):
                lines.append(f"-{outline_text(sec)}{link_text(sec)}")
            for p in sec.get("paras") or []:
                home = f" ⌂{','.join(homes_of(p))}" if p.get("home") else ""
                lines.append(f"  - [{p.get('role') or '?'}] {p.get('claim') or '—'}（{p.get('id')}）"
                             f"{_qs(p.get('answers') or [])}{home}{_cites(p.get('cites') or [], labels)}{link_text(p)}{outline_text(p)}")
                for s in p.get("sentences") or []:
                    tag = "|".join(x for x in (s.get("role") or "?", s.get("rel")) if x)
                    lines.append(f"    - [{tag}] {s.get('gist') or s.get('hint') or '—'}"
                                 f"{_qs(s.get('answers') or [])}{_cites(s.get('cites') or [], labels)}{link_text(s)}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def parse_doc(doc, lang: str = "zh") -> list[Section]:
    """文档的中文主稿（lang="en" 时为英文稿）→ 节列表（主文件所在目录找不到的 \\input 再到文档根目录找）。"""
    if not doc.main(lang):
        raise ValueError(f"文档 {doc.id} 没有{'中文主稿' if lang == 'zh' else '英文稿'}")
    return parse(doc.root / doc.main(lang), [doc.root], lang)


def skeleton_path(doc, filename: str) -> Path:
    """默认 <文档根目录>/skeleton.yaml；main 以外的文档加后缀，如 skeleton-supp.yaml。"""
    name = Path(filename)
    if doc.id != "main":
        name = name.with_name(f"{name.stem}-{doc.id}{name.suffix}")
    return doc.root / name
