"""导出批注（JSON + 按段落分组的 Markdown 摘要）与批量回复文件的读取。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ...store import STATUSES, Store, StoreError

# 中文展示名；没登记的语言直接用语言代码（见 lang_name）
LANG_NAME = {"zh": "中文", "en": "英文", "es": "西班牙文", "all": "全部语言", "both": "中英", "auto": "自动"}


def lang_name(code: str) -> str:
    return LANG_NAME.get(code, code)
STATUS_NAME = {"open": "待处理", "replied": "待确认", "closed": "已完结"}
UTC8 = timezone(timedelta(hours=8))


def local_time(stamp: str | None) -> str:
    """UTC ISO 时间 → 新加坡时间（UTC+8）的可读形式。"""
    if not stamp:
        return ""
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return stamp
    return moment.astimezone(UTC8).strftime("%Y-%m-%d %H:%M")


def resolve_round(store: Store, selector: str | int | None) -> int | None:
    """--round：整数、latest（默认，最近提交的一轮；尚未提交过时为当前轮）、current 或 all（返回 None）。"""
    if selector is None or selector == "latest":
        latest = store.latest_submitted()
        return latest if latest is not None else store.current_round()["round"]
    if selector == "current":
        return store.current_round()["round"]
    if selector == "all":
        return None
    try:
        return int(selector)
    except (TypeError, ValueError):
        raise StoreError(f"--round 取值不合法：{selector}") from None


def row_context(doc: dict | None) -> tuple[dict, list[str]]:
    """段落编号 → 位置、所在章节与摘录；以及文档顺序。"""
    context: dict[str, dict] = {}
    order: list[str] = []
    if not doc:
        return context, order
    section = ""
    for row in doc.get("rows", []):
        if row.get("deleted"):
            continue
        if row["type"] == "heading":
            cell = next((c for c in (row.get("cells") or {}).values() if c), None) or {}
            if row.get("level") in ("chapter", "section", "subsection", "subsubsection"):
                section = f"{cell.get('number', '')} {cell.get('text', '')}".strip()
            pid = row.get("id") or row["key"]
        else:
            pid = row.get("id")
        if not pid:
            continue
        info = {"section": section, "location": {}, "excerpt": {}, "sha": {}}
        for lang, cell in (row.get("cells") or {}).items():
            if not cell:
                continue
            if cell.get("file"):
                info["location"][lang] = {"file": cell["file"], "line": cell.get("line")}
            text = re.sub(r"<[^>]+>", "", cell.get("html", ""))
            text = re.sub(r"\s+", " ", text).strip()
            info["excerpt"][lang] = text[:140] + ("…" if len(text) > 140 else "")
            info["sha"][lang] = cell.get("sha")
        context[pid] = info
        order.append(pid)
    return context, order


def select_notes(notes: list[dict], number: int | None, status: str | None, doc: str | None,
                 include_ai_notes: bool) -> list[dict]:
    if status and status not in STATUSES:
        raise StoreError(f"--status 必须是 {'/'.join(STATUSES)} 或 all")
    skipped_roots = set() if include_ai_notes else {n["id"] for n in notes if n.get("awaiting_human")}
    return [n for n in notes if (n["parent_id"] or n["id"]) not in skipped_roots
            and (number is None or n["round"] == number)
            and (not status or n["status"] == status)
            and (not doc or n["doc"] == doc)]


def export(store: Store, doc: dict | None, round_selector=None, status: str | None = None,
           docs: dict[str, dict | None] | None = None, doc_filter: str | None = None,
           doc_names: dict[str, str] | None = None, *, include_ai_notes: bool = False) -> tuple[dict, str]:
    """导出批注。docs 为 {文档 id: 渲染结果}（顺序即文档顺序）；只给 doc 时视为正文 main。doc_filter 只导出一个文档。"""
    if status in (None, "", "all"):
        status = None
    if docs is None:
        docs = {"main": doc}
    doc_names = doc_names or {}
    doc_rank = {d: i for i, d in enumerate(docs)}
    number = resolve_round(store, round_selector)
    all_notes = store.list()
    notes = select_notes(all_notes, number, status, doc_filter, include_ai_notes)
    for n in all_notes:
        n.pop("awaiting_human", None)
    contexts = {d: row_context(rendered) for d, rendered in docs.items()}
    context = {(d, pid): info for d, (ctx, _) in contexts.items() for pid, info in ctx.items()}
    rank = {(d, pid): i for d, (_, order) in contexts.items() for i, pid in enumerate(order)}
    # 不渲染或渲染失败时无法判断是否删除。只给根批注定位，追问沿用根批注的位置。
    everything = {n["id"]: n for n in all_notes}
    for n in all_notes:
        if n["parent_id"] or docs.get(n["doc"]) is None or (n["doc"], n["para_id"]) in context:
            continue
        anchor = next((p for p in n["para_ids"] if (n["doc"], p) in context), None)
        if anchor:
            n["anchor_id"] = anchor
        else:
            n["orphaned"] = True

    def position(n: dict) -> tuple[str, str]:
        root = everything[n["parent_id"]] if n["parent_id"] else n
        return root["doc"], root.get("anchor_id", root["para_id"])

    def sort_key(n: dict) -> tuple:
        return (doc_rank.get(n["doc"], len(doc_rank)), rank.get(position(n), len(rank)), n["id"])

    notes.sort(key=sort_key)
    header = (docs.get("main") or doc or next((d for d in docs.values() if d), None) or {}).get("header", {})
    records = []
    for note in notes:
        where = position(note)
        info = context.get(where, {})
        changed = {}
        for lang in (info.get("sha") or {}):
            then = (note.get("shas") or {}).get(lang) or note.get(f"{lang}_sha")
            current = info.get("sha", {}).get(lang)
            if then and current and where[1] == note["para_id"]:
                changed[lang] = then != current
        records.append({**note, "doc_name": doc_names.get(note["doc"], note["doc"]),
                        "section": info.get("section", ""), "location": info.get("location", {}),
                        "excerpt": info.get("excerpt", {}), "changed_since_note": changed,
                        "paras": [{"id": p, "section": context.get((note["doc"], p), {}).get("section", ""),
                                   "location": context.get((note["doc"], p), {}).get("location", {})}
                                  for p in note["para_ids"]]})
    # 对话串：选中的批注所属根批注与其全部追问（跨轮次），按根批注的文档顺序排列。
    selected = {r["id"] for r in records}
    root_ids = sorted({(n.get("parent_id") or n["id"]) for n in records if n["id"] in selected},
                      key=lambda rid: sort_key(everything[rid]))
    threads = []
    for rid in root_ids:
        entries = [everything[rid]] + sorted((n for n in everything.values() if n.get("parent_id") == rid),
                                              key=lambda n: n["id"])
        threads.append({"root": rid, "entries": [{"id": n["id"], "selected": n["id"] in selected} for n in entries]})
    context_notes = {}
    for thread in threads:
        for entry in thread["entries"]:
            if not entry["selected"]:
                n = everything[entry["id"]]
                info = context.get(position(n), {})
                context_notes[entry["id"]] = {**n, "doc_name": doc_names.get(n["doc"], n["doc"]), "section": info.get("section", ""), "location": info.get("location", {}),
                                              "changed_since_note": {}}
    tag_summary: dict[str, list[int]] = {}
    for r in records:
        for tag in r.get("tags") or []:
            tag_summary.setdefault(tag, []).append(r["id"])
    rounds = {r["round"]: r for r in store.rounds()}
    payload = {
        "schema": "paper_review.export.v2",
        "paper": store.paper,
        "doc": doc_filter or "all",
        "docs": {d: doc_names.get(d, d) for d in docs},
        "doc_summary": {d: sum(1 for r in records if r["doc"] == d) for d in
                        dict.fromkeys([*docs, *(r["doc"] for r in records)])},
        "round": number if number is not None else "all",
        "round_info": rounds.get(number) if number is not None else None,
        "status": status or "all",
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": (header.get("commit") or {}).get("short"),
        "sync_tag": (header.get("sync") or {}).get("tag"),
        "count": len(records),
        "annotations": records,
        "threads": threads,
        "context_notes": {str(k): v for k, v in context_notes.items()},
        "tag_summary": tag_summary,
    }
    return payload, markdown(payload)


def markdown(payload: dict) -> str:
    round_text = f"第 {payload['round']} 轮" if payload["round"] != "all" else "全部轮次"
    status_text = STATUS_NAME.get(payload["status"], "全部状态")
    lines = [
        f"# 批注汇总：{payload['paper']}，{round_text}，{status_text}（{payload['count']} 条）",
        *(["文档：" + "；".join(f"{payload['docs'].get(d, d)} {n} 条" for d, n in payload["doc_summary"].items() if n)]
          if len([n for n in payload.get("doc_summary", {}).values() if n]) > 1 or
          any(d != "main" and n for d, n in payload.get("doc_summary", {}).items()) else []),
        "",
        f"导出时间 {local_time(payload['exported_at'])}（UTC+8）；稿件提交 `{payload.get('commit') or '?'}`；"
        f"同步点 `{payload.get('sync_tag') or '无'}`。",
    ]
    info = payload.get("round_info") or {}
    if info.get("submitted_at"):
        lines.append(f"本轮提交于 {local_time(info['submitted_at'])}（UTC+8）。")
    elif payload["round"] != "all":
        lines.append("本轮尚未提交（用户可能仍在批注）。")
    lines += ["", "回复：`python -m marglot reply --paper <论文> --id <编号> --status replied [--declined] --reply \"…\"`。", ""]
    if not payload["annotations"]:
        lines += ["（没有符合条件的批注。）", ""]
        return "\n".join(lines)
    by_id = {n["id"]: n for n in payload["annotations"]}
    extra = {int(k): v for k, v in (payload.get("context_notes") or {}).items()}
    current = None
    for thread in payload.get("threads", []):
        root = by_id.get(thread["root"]) or extra.get(thread["root"])
        if root is None:
            continue
        anchor = root.get("anchor_id", root["para_id"])
        if (root["doc"], anchor) != current:
            current = (root["doc"], anchor)
            section = f" · {root['section']}" if root.get("section") else ""
            label = "" if root["doc"] == "main" else f"[{root.get('doc_name') or root['doc']}] "
            lines += ["", f"## {label}{anchor}{section}", ""]
            loc = root.get("location") or {}
            parts = []
            for lang in loc:
                if lang in loc:
                    parts.append(f"{lang_name(lang)} `{loc[lang]['file']}:{loc[lang]['line']}`")
            if parts:
                lines.append("位置：" + " · ".join(parts))
                lines.append("")
        for index, entry in enumerate(thread["entries"]):
            note = by_id.get(entry["id"]) or extra.get(entry["id"])
            if note is None:
                continue
            lines += note_lines(note, followup=index > 0, context=not entry["selected"])
        lines.append("")
    summary = payload.get("tag_summary") or {}
    if summary:
        lines += ["", "## 按标签汇总", ""]
        for tag, ids in summary.items():
            lines.append(f"- {tag}（{len(ids)}）：" + "、".join(f"#{i}" for i in ids))
    return "\n".join(lines).rstrip() + "\n"


def note_lines(note: dict, followup: bool = False, context: bool = False) -> list[str]:
    flags = []
    if note.get("orphaned"):
        flags.append("原段落已删除")
    changed = note.get("changed_since_note") or {}
    if any(changed.values()):
        flags.append("批注后段落已改：" + "、".join(lang_name(k) for k, v in changed.items() if v))
    status = STATUS_NAME.get(note["status"], note["status"])
    head = f"**#{note['id']}** {status} · 第 {note['round']} 轮 · {local_time(note['created_at'])}"
    if followup:
        head = "↳ 追问 " + head
    if context:
        head += " · （此前往复，供上下文）"
    # 语言与类别只有旧批注里真正选过时才写出（新批注记为 auto / 其他）。
    if note.get("category") and note["category"] != "其他":
        head += f" · 类别 {note['category']}"
    if note.get("lang") and note["lang"] != "auto":
        head += f" · 针对{lang_name(note['lang'])}"
    if note.get("tags"):
        head += " · 标签 " + "、".join(note["tags"])
    indent = "  " if not followup else "    "
    lines = [f"{'  ' if followup else ''}- {head}" + (f"（{'；'.join(flags)}）" if flags else "")]
    if len(note.get("para_ids") or []) > 1:
        lines.append(f"{indent}涉及段落：" + "、".join(note["para_ids"]))
    if note.get("quote"):
        for quote_line in note["quote"].splitlines() or [""]:
            lines.append(f"{indent}> {quote_line}")
    for text_line in note["text"].splitlines():
        lines.append(f"{indent}{text_line}" if text_line.strip() else "")
    if note["reply"] or note["declined"]:
        who = f"{note['reply_by']} 回复" if note.get("reply_by") else "回复"
        label = "未采纳，" if note["declined"] else ""
        lines.append(f"{indent}- {who}（{label}{local_time(note.get('replied_at'))}）：{note['reply'] or ''}")
    return lines


def write_export(payload: dict, md: str, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC8).strftime("%Y%m%d-%H%M%S")
    round_part = f"r{payload['round']}" if payload["round"] != "all" else "all"
    doc_part = f"-{payload['doc']}" if payload.get("doc") not in (None, "all") else ""
    base = out_dir / f"annotations-{round_part}{doc_part}-{payload['status']}-{stamp}"
    json_path = base.with_suffix(".json")
    md_path = base.with_suffix(".md")
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(md, encoding="utf-8")
    return json_path, md_path


def load_batch(path: Path) -> list[dict]:
    """批量回复文件：[{"id": 3, "reply": "…"}, …] 或 {"replies": [...]}。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("replies", data.get("annotations"))
    if not isinstance(data, list):
        raise StoreError("批量回复文件必须是列表，或含 replies 列表的对象")
    return data
