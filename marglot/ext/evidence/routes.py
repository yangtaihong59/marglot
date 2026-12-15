"""证据与核实的接口：读取主张与状态、作者确认（唯一写入 <论文>/evidence/ 的网页操作）、图片与本地文献 PDF。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

from ...config import PaperConfig
from ...output import OUTPUT_LIMIT, compact
from .data import Graph, inputs
from .evidence import CLAIM_ID, EvidenceError, EvidenceStore, content_hash, payload


def evidence_store(paper: PaperConfig, evidence_repo: Path | None = None) -> EvidenceStore:
    """证据库默认在论文目录内；evidence_repo 给出时取 <evidence_repo>/<论文目录名>（预览与测试用）。PDF 总从论文目录读。"""
    base = (evidence_repo / paper.name) if evidence_repo else paper.dir
    return EvidenceStore(base, pdf_base=paper.dir, paper_id=paper.id)


def register(app: FastAPI, registry, evidence_repo: Path | None, get_built) -> None:
    def store_for(pid: str) -> EvidenceStore:
        store = evidence_store(registry.paper(pid), evidence_repo)
        store.read_rows = lambda doc: get_built(registry.state(pid, doc), None, False, True).doc["rows"]

        def read_doc(doc: str) -> dict | None:
            try:
                return get_built(registry.state(pid, doc), None, False, False).doc
            except HTTPException as exc:
                if exc.status_code == 404:
                    return None
                raise

        store.read_doc = read_doc
        return store

    def claim_or_404(store: EvidenceStore, cid: str) -> dict:
        if not CLAIM_ID.match(cid):
            raise HTTPException(400, "主张编号不合法")
        try:
            return store.claim(cid)
        except EvidenceError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.get("/api/papers/{pid}/evidence")
    def evidence(pid: str, doc: str | None = None) -> dict:
        store = store_for(pid)
        did = registry.doc(pid, doc).id
        built = get_built(registry.state(pid, did), None, False, False)
        return {**payload(store, built.doc["rows"], did), "has_store": store.root.is_dir()}

    @app.get("/api/papers/{pid}/evidence/data/{key}")
    def data_item(pid: str, key: str, offset: int = 0):
        graph = Graph(store_for(pid))
        try:
            node = graph.node(key)
            edges = inputs(node)
            if offset < 0:
                raise EvidenceError("offset 不能为负")
            check = graph.check(key)
            page = edges[offset:offset + 50]
            sources = []
            for edge in page:
                parent = graph.node(edge["ref"])
                sources.append({**edge, **{k: parent[k] for k in ("kind", "root", "rel", "metric", "value")
                                           if k in parent}})
            result = {"node": {k: v for k, v in node.items() if k != "inputs"}, "check": check,
                      "sources": sources, "total": len(edges)}
            if len(compact(result).encode()) > OUTPUT_LIMIT:
                raise HTTPException(413, "详情超过 32 KiB，请缩小记录")
            return result
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise HTTPException(404, str(exc) if isinstance(exc, EvidenceError) else "数据项不可用") from None

    @app.post("/api/papers/{pid}/evidence/{cid}/author")
    async def author(pid: str, cid: str, request: Request) -> dict:
        store = store_for(pid)
        claim = claim_or_404(store, cid)
        body = await request.json()
        verdict = body.get("verdict")
        if verdict not in ("confirm", "reject", "revoke"):
            raise HTTPException(400, "verdict 只能是 confirm / reject / revoke")
        if body.get("hash") != content_hash(claim):
            raise HTTPException(409, "主张或证据已变化，请刷新后再确认")
        note = str(body.get("note") or "")[:2000]
        try:
            store.append([{"claim": cid, "kind": "author", "verdict": verdict, "hash": body["hash"], "note": note,
                           "by": "author"}])
        except EvidenceError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"ok": True}

    def item_of(store: EvidenceStore, cid: str, n: int) -> dict:
        claim = claim_or_404(store, cid)
        items = claim.get("evidence") or []
        if not 1 <= n <= len(items):
            raise HTTPException(404, "没有这一项证据")
        return items[n - 1]

    @app.get("/api/papers/{pid}/evidence/{cid}/media/{n}")
    def media(pid: str, cid: str, n: int) -> FileResponse:
        store = store_for(pid)
        item = item_of(store, cid, n)
        if item.get("kind") != "image" or not item.get("file"):
            raise HTTPException(404, "这一项不是图片")
        try:
            path = store.media_path(item["file"])
        except EvidenceError as exc:
            raise HTTPException(403, str(exc)) from None
        if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(404, "图片不存在（可用 evidence crop 重新生成）")
        return FileResponse(path)

    @app.get("/api/papers/{pid}/evidence/{cid}/pdf/{n}")
    def pdf(pid: str, cid: str, n: int) -> FileResponse:
        store = store_for(pid)
        item = item_of(store, cid, n)
        rel = (item.get("source") or {}).get("pdf") or (item.get("crop") or {}).get("pdf")
        if not rel:
            raise HTTPException(404, "这一项没有登记 PDF")
        try:
            path = store.pdf_path(rel)
        except EvidenceError as exc:
            raise HTTPException(403, str(exc)) from None
        if not path.is_file():
            raise HTTPException(404, "本地没有这份 PDF")
        return FileResponse(path, media_type="application/pdf",
                            headers={"Content-Disposition": "inline", "Cache-Control": "no-store"})

    @app.get("/api/papers/{pid}/evidence/{cid}/source-pdf/{n}")
    def source_pdf(pid: str, cid: str, n: int) -> FileResponse:
        """主张 sources 第 n 篇被引文献的本地 PDF（同样只许论文目录内）。"""
        store = store_for(pid)
        claim = claim_or_404(store, cid)
        sources = claim.get("sources") or []
        if not 1 <= n <= len(sources) or not sources[n - 1].get("pdf"):
            raise HTTPException(404, "这篇文献没有登记本地 PDF")
        try:
            path = store.pdf_path(sources[n - 1]["pdf"])
        except EvidenceError as exc:
            raise HTTPException(403, str(exc)) from None
        if not path.is_file():
            raise HTTPException(404, "本地没有这份 PDF")
        return FileResponse(path, media_type="application/pdf",
                            headers={"Content-Disposition": "inline", "Cache-Control": "no-store"})
