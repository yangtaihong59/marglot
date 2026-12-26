# SPDX-License-Identifier: MPL-2.0

"""定稿锁：骨架旁的 skeleton-locks.yaml 记下锁定时各语言的原文、指纹和字数，之后内容有变由 check 报错。

按段存。锁一节就是锁它（含子节）现有的全部段，并记下这一节已锁，之后新增段也算改动。标题、作者、关键词
（段 role 为“元信息”）不在内。指纹与已读记录相同，不受注释、空白、换行和段落位置影响。
重新锁定和解锁把旧条目（含原文）移入 history。锁只能事后检出改动，不能阻止改文件。
"""

from __future__ import annotations

import difflib
import os
import re
import tempfile
from pathlib import Path

import yaml

from ...store import now
from . import length
from . import skeleton as sk
from .budget import members, unit
from .source import FRONT, normalized

SCHEMA = "marglot.locks.v1"
HEADER = f"""# 定稿锁（{SCHEMA}），由 skeleton lock / unlock 或网页写入，不要手改。说明见 docs/skeleton.md。
# text 是锁定时的原文。解锁和重新锁定须经用户同意，旧原文留在 history。
"""
ABSTRACT = "摘要"  # --section 摘要 等同于 front
CONTEXT = {"zh": 8}


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(str, lambda d, s: d.represent_scalar("tag:yaml.org,2002:str", s, style="|" if "\n" in s else None))


def locks_path(skeleton: Path) -> Path:
    return skeleton.with_name(f"{skeleton.stem}-locks.yaml")


def load(skeleton: Path) -> dict:
    path = locks_path(skeleton)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return {"schema": SCHEMA, "locks": [], "sections": [], "history": [], **(data or {})}


def save(skeleton: Path, data: dict) -> None:
    f = tempfile.NamedTemporaryFile(dir=skeleton.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with f:
            f.write(HEADER + yaml.dump(data, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=1000))
        os.chmod(f.name, skeleton.stat().st_mode & 0o777)
        os.replace(f.name, locks_path(skeleton))
    finally:
        Path(f.name).unlink(missing_ok=True)


def locked_ids(data: dict) -> set[str]:
    return {x["para"] for x in data["locks"]}


def section_ref(ref: str) -> str:
    return FRONT if ref == ABSTRACT else ref


def _texts(by_lang: dict[str, list]) -> dict[str, dict]:
    """{段编号: {语言: Para}}"""
    out: dict[str, dict] = {}
    for lang, sections in by_lang.items():
        for p in (p for s in sections for p in s.paras if p.id):
            out.setdefault(p.id, {})[lang] = p
    return out


def changes(entry: dict, current: dict) -> dict[str, dict]:
    """{语言: {old, new, diff}}，只含变了的语言。该语言里段没了时 new 为 None。current 为 {语言: Para}。"""
    out = {}
    for lang, sha in entry["shas"].items():
        p = current.get(lang)
        if p is None or p.sha != sha:
            new = p and p.body
            out[lang] = {"old": entry["text"][lang], "new": new, "diff": diff(entry["text"][lang], new, lang) if p else []}
    return out


def diff(old: str, new: str, lang: str) -> list[dict]:
    """改动处 [{old, new}]，前后带少量原文以便定位。中文按字、其他语言按词比。"""
    a, b = (list(normalized(t)) if lang == "zh" else re.findall(r"\S+\s*", normalized(t)) for t in (old, new))
    groups = difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(CONTEXT.get(lang, 3))
    return [{"old": "".join(a[g[0][1]:g[-1][2]]).strip(), "new": "".join(b[g[0][3]:g[-1][4]]).strip()} for g in groups]


def status(data: dict, skel: dict, by_lang: dict[str, list]) -> dict:
    """{paras: {段: {at, by, reason, section, changed: [语言]}}, sections: {节: {at, by, reason, added: [段]}}}"""
    texts, ids = _texts(by_lang), locked_ids(data)
    return {
        "paras": {e["para"]: {**{k: e.get(k) for k in ("at", "by", "reason", "section")},
                              "changed": list(changes(e, texts.get(e["para"], {})))} for e in data["locks"]},
        "sections": {s["ref"]: {**{k: s.get(k) for k in ("at", "by", "reason")},
                                "added": [i for i in members(skel, by_lang, s["ref"]) if i not in ids]}
                     for s in data["sections"]},
    }


ASK = "不是用户要改的就恢复原文（skeleton locks --para 查锁定原文）。要改须先经用户同意，再 unlock 或重新 lock"


def check(data: dict, skel: dict, by_lang: dict[str, list]) -> list[dict]:
    texts, issues = _texts(by_lang), []
    for e in data["locks"]:
        for lang, c in changes(e, texts.get(e["para"], {})).items():
            if c["new"] is None:
                what = f"已定稿的段在 {lang} 稿中不见了"
            else:
                shown = "；".join(f"改前「{d['old']}」→ 改后「{d['new']}」" for d in c["diff"][:3])
                more = f"；另有 {len(c['diff']) - 3} 处" if len(c["diff"]) > 3 else ""
                what = f"已定稿的段在 {lang} 稿中被改动。{shown}{more}"
            issues.append(sk.issue("error", "lock_changed", f"{what}。{ASK}", para=e["para"]))
    for ref, s in status(data, skel, by_lang)["sections"].items():
        if s["added"]:
            issues.append(sk.issue("error", "lock_changed", f"已定稿的节新增了段 {'、'.join(s['added'])}。{ASK}", section=ref))
    return issues


def lock(skeleton: Path, skel: dict, by_lang: dict[str, list], by: str, reason: str = "",
         para: str = "", section: str = "") -> dict:
    """锁一段或一节，返回 {locked: [...], unchanged: [...]}。已锁且内容变了的重新锁定，须写理由。"""
    data, texts = load(skeleton), _texts(by_lang)
    ref = section_ref(section)
    ids = members(skel, by_lang, ref) if ref else [para]
    if not ids or any(i not in texts for i in ids):
        raise KeyError(f"正文里没有{'节 ' + section if ref else '段 ' + para}")
    held = {e["para"]: e for e in data["locks"]}
    gone = [i for i, e in held.items() if ref and e.get("section") == ref and i not in texts]
    stale = [i for i in ids if i in held and changes(held[i], texts[i])]
    known = any(s["ref"] == ref for s in data["sections"])
    fresh = [i for i in ids if i not in held]
    if (stale or gone or (known and fresh)) and not reason:
        raise ValueError(f"{'、'.join(stale + gone + (fresh if known else []))} 在定稿后有变，重新锁定须写理由（--reason），且须经用户同意")
    at = now()
    note = {"at": at, "by": by, "reason": reason}
    if stale or gone or (known and fresh):
        data["history"].append({"action": "重新锁定", **note, **({"section": ref} if ref else {}),
                                "paras": [held[i] for i in stale + gone]})
    for i in fresh + stale:
        held[i] = {"para": i, **({"section": ref} if ref else {}), **note,
                   "shas": {lang: p.sha for lang, p in texts[i].items()},
                   "counts": {lang: length.count(p.body, lang)["text"] for lang, p in texts[i].items()},
                   "text": {lang: p.body.strip("\n") for lang, p in texts[i].items()}}
    if ref:
        for i in ids:
            held[i].setdefault("section", ref)
        if not known or stale or gone or fresh:
            data["sections"] = [s for s in data["sections"] if s["ref"] != ref] + [{"ref": ref, **note}]
    data["locks"] = [e for i, e in held.items() if i not in gone]
    done = fresh + stale
    if done or gone or (ref and not known):
        save(skeleton, data)
    return {"locked": done, "unchanged": [i for i in ids if i not in done], "dropped": gone}


def unlock(skeleton: Path, skel: dict, by_lang: dict[str, list], by: str, reason: str, para: str = "", section: str = "") -> dict:
    """解锁一段或一节（含子节），理由必填。整节锁里只要解开了一段，这一节就不再是整节锁，其余段仍锁着。"""
    if not reason.strip():
        raise ValueError("解锁须写理由（--reason）：用户为什么同意改")
    data, ref = load(skeleton), section_ref(section)
    ids = set(members(skel, by_lang, ref)) if ref else {para}
    out = [e for e in data["locks"] if e["para"] in ids or (ref and e.get("section") == ref)]
    if not out and not any(s["ref"] == ref for s in data["sections"]):
        raise KeyError(f"{'节 ' + section if ref else '段 ' + para} 没有锁")
    freed = {e["para"] for e in out}
    opened = [s["ref"] for s in data["sections"]
              if s["ref"] == ref or freed & {*members(skel, by_lang, s["ref"]),
                                             *(e["para"] for e in out if e.get("section") == s["ref"])}]
    data["locks"] = [e for e in data["locks"] if e not in out]
    data["sections"] = [s for s in data["sections"] if s["ref"] not in opened]
    data["history"].append({"action": "解锁", "at": now(), "by": by, "reason": reason,
                            **({"section": ref} if ref else {}), "paras": out})
    save(skeleton, data)
    return {"unlocked": [e["para"] for e in out], "opened": opened}


def describe(data: dict, skel: dict, by_lang: dict[str, list], pid: str) -> str:
    """一段的锁定记录、锁定原文，变了时附改前改后，以及过去各版原文。"""
    entry = next((e for e in data["locks"] if e["para"] == pid), None)
    past = [(h, e) for h in data["history"] for e in h["paras"] if e["para"] == pid]
    if not entry and not past:
        raise KeyError(f"段 {pid} 没有锁，也没有锁定记录")
    lines = []
    if entry:
        lines.append(f"{pid} 已定稿  {_who(entry)}")
        lines += _text(entry)
        for lang, c in changes(entry, _texts(by_lang).get(pid, {})).items():
            lines.append(f"[{lang} 已改动]" if c["new"] is not None else f"[{lang} 稿中没有这一段]")
            lines += [f"  改前 {d['old']}\n  改后 {d['new']}" for d in c["diff"]]
    else:
        lines.append(f"{pid} 未锁")
    for h, e in reversed(past):
        lines.append(f"--- {h['action']}  {_who(h)}。之前锁定的原文（{_who(e)}）")
        lines += _text(e)
    return "\n".join(lines)


def _who(e: dict) -> str:
    return f"{e['at']}  {e['by']}" + (f"  {e['reason']}" if e.get("reason") else "")


def _text(e: dict) -> list[str]:
    return [f"[{lang} {e['counts'][lang]} {unit(lang)}]\n{t}" for lang, t in e["text"].items()]
