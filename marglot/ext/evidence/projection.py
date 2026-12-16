"""从已核实的主张格式投影摘录。只读，不把主张级别的结论算作单句评价。"""
from __future__ import annotations

import hashlib
import json

from .evidence import EvidenceStore, summarize


def project(store: EvidenceStore, bib: str):
    claims, _ = store.claims()
    records = store.attestations()
    for claim in claims:
        anchor = claim.get("anchor") or {}
        linked = {s.get("bib") for s in (claim.get("sources") or []) if isinstance(s, dict) and s.get("bib")}
        linked.update(key for key in anchor.get("cite") or [] if isinstance(key, str))
        state = None
        seen = set()
        for item in claim.get("evidence") or []:
            if item.get("kind") != "excerpt" or not item.get("original"):
                continue
            src = item.get("source") or {}
            if not isinstance(src, dict):
                continue
            key = src.get("bib")
            if not key and src.get("pdf"):
                key = next((s.get("bib") for s in (claim.get("sources") or []) if isinstance(s, dict)
                            and s.get("pdf") == src["pdf"]), None)
            if key != bib and (key or linked != {bib}):
                continue
            # 同一主张同一句同一来源的重复摘录只展示一次，不以数组下标为身份。
            identity = json.dumps([claim["id"], src, item["original"]], sort_keys=True)
            uid = hashlib.sha256(identity.encode()).hexdigest()
            if uid in seen:
                continue
            seen.add(uid)
            if not state:
                state = summarize(claim, records)
            yield {
                "id": uid, "doc": anchor.get("doc") or claim.get("doc") or "main",
                "para": anchor.get("para"), "claim": claim["id"], "statement": claim.get("statement", ""),
                "anchor": anchor.get("quote") or {},
                "source": {**src, "bib": bib}, "original": item["original"],
                "prefix": item.get("prefix") or src.get("prefix") or "",
                "suffix": item.get("suffix") or src.get("suffix") or "",
                "translation": item.get("translation") or "", "notes": item.get("notes") or claim.get("notes") or "",
                "overall": {"status_name": state["status_name"], "ai": state["ai"], "author": state["author"]},
            }
