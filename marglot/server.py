"""本机审阅服务（FastAPI）。

安全边界：
- 只监听回环地址（127.0.0.1 / localhost / ::1），远程查看用 SSH 端口转发；
- 校验 Host 头只能是回环名，防 DNS 重绑定；写操作要求自定义请求头 X-Paper-Review，防跨站请求；
- 论文只来自 config.toml 白名单；图片只按登记过的编号提供；不接受任意文件路径；
- 稿件源文件、构建产物、Git 只读；写入只发生在批注库（以及 paper-session/review/ 下的预览缓存）；
  唯一例外是作者确认证据，只追加到 <论文>/evidence/attestations.jsonl。
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import branding, builds, config, evidence_routes, gitinfo, pages as pagesmod
from .config import LOOPBACK, Config, DocConfig, PaperConfig
from .document import PaperState, manuscript_prefix
from .store import DOC_RE, Store, StoreError

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
CSRF_HEADER = "x-paper-review"
HOST_RE = re.compile(r"^(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?$", re.I)
# 额外允许的 Host 名（不含端口），用于经 tailscale serve 等私网反代访问；仍校验 Host，防 DNS 重绑定。
# 环境变量 MARGLOT_ALLOWED_HOSTS（旧名 PAPER_REVIEW_ALLOWED_HOSTS 仍接受，新名优先），逗号分隔，
# 例如 "myhost,myhost.example.ts.net"。
EXTRA_HOSTS = {h.strip().lower() for h in (branding.env("ALLOWED_HOSTS") or "").split(",") if h.strip()}



def index_html() -> str:
    """index.html 里的 {{APP_TITLE}} 等占位符换成 branding 中的名字。"""
    text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for key, value in branding.html_placeholders().items():
        text = text.replace("{{" + key + "}}", value)
    return text

def host_allowed(host: str) -> bool:
    if HOST_RE.match(host):
        return True
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return name.lower() in EXTRA_HOSTS


class Registry:
    """每篇论文、每个文档的渲染缓存与每篇论文的批注库（惰性创建）。论文与文档清单每次请求重新读取。"""

    def __init__(self, cfg: Config, state_root: Path | None):
        self.cfg = cfg
        self.state_root = state_root
        self.states: dict[tuple[str, str], PaperState] = {}
        self.stores: dict[str, Store] = {}
        self.lock = threading.Lock()

    def paper(self, pid: str) -> PaperConfig:
        for paper in self.cfg.papers:
            if paper.id == pid or paper.name == pid:
                return paper
        raise HTTPException(404, f"论文不在白名单中：{pid}")

    def doc(self, pid: str, doc: str | None) -> DocConfig:
        paper = self.paper(pid)
        if doc is not None and not DOC_RE.fullmatch(doc):
            raise HTTPException(400, "doc 不合法")
        try:
            return paper.doc(doc)
        except KeyError as exc:
            raise HTTPException(404, exc.args[0] if exc.args else str(exc)) from None

    def state(self, pid: str, doc: str | None = None) -> PaperState:
        paper = self.paper(pid)
        did = self.doc(pid, doc).id
        with self.lock:
            key = (paper.id, did)
            state = self.states.get(key)
            if state is None or state.paper.dir != paper.dir:
                state = self.states[key] = PaperState(paper, self.cfg.repo, paper.state_dir(self.state_root), did)
            else:
                state.paper = paper
            return state

    def store(self, pid: str) -> Store:
        paper = self.paper(pid)
        with self.lock:
            if paper.id not in self.stores:
                self.stores[paper.id] = Store(paper.state_dir(self.state_root) / "annotations.sqlite", paper.name)
            return self.stores[paper.id]

    def state_dir(self, pid: str) -> Path:
        return self.paper(pid).state_dir(self.state_root)


def create_app(cfg: Config, default_paper: str | None = None, state_root: Path | None = None,
               evidence_repo: Path | None = None) -> FastAPI:
    app = FastAPI(title=branding.APP_NAME, docs_url=None, redoc_url=None, openapi_url=None)
    registry = Registry(cfg, state_root)
    app.state.registry = registry

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        if not host_allowed(host):
            return JSONResponse({"detail": "只接受本机回环地址的请求（请通过 SSH 端口转发访问）"}, status_code=403)
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.headers.get(CSRF_HEADER) != "1":
            return JSONResponse({"detail": "缺少请求头 X-Paper-Review: 1"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.add_middleware(GZipMiddleware, minimum_size=2048)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    def store_error(exc: StoreError) -> HTTPException:
        return HTTPException(exc.status, str(exc))

    def get_built(state: PaperState, base: str | None, supp: bool, force: bool):
        try:
            return state.get(base_ref=base or None, include_supp=supp, force=force)
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - 解析失败时把原因交给页面显示
            raise HTTPException(422, f"解析 {state.paper.name}/{state.doc_id} 失败：{type(exc).__name__}: {exc}") from None

    def doc_entries(paper: PaperConfig) -> dict:
        docs, info = paper.docs()
        counts = registry.store(paper.id).doc_counts()
        state_dir = paper.state_dir(state_root)
        items = []
        for doc in docs:
            state = registry.states.get((paper.id, doc.id))
            items.append({**doc.as_dict(paper.dir), "counts": counts.get(doc.id, {}),
                          "status": builds.doc_status(paper, doc, state_dir, state.last if state else None)})
        known = {d.id for d in docs}
        orphans = {k: v for k, v in counts.items() if k not in known}
        return {"paper": {"id": paper.id, "dir": paper.name}, "docs": items, "declared": info["declared"],
                "declaration": paper.name + "/" + config.DECLARATION, "errors": info["errors"],
                "orphans": orphans}

    evidence_routes.register(app, registry, evidence_repo, get_built)

    @app.get("/")
    def index() -> Response:
        return Response(index_html(), media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})

    @app.get("/api/papers")
    def papers() -> dict:
        found = cfg.papers
        ids = {p.id for p in found}
        default = default_paper if default_paper in ids else (found[0].id if found else None)
        return {
            "default": default,
            "papers": [{"id": p.id, "dir": p.name, "name": p.display_name, "source": p.source} for p in found],
        }

    @app.get("/api/papers/{pid}/docs")
    def docs(pid: str) -> dict:
        return doc_entries(registry.paper(pid))

    @app.get("/api/papers/{pid}/docs/declaration")
    def declaration(pid: str) -> dict:
        """把当前文档清单写成 paper-review.toml 文本（只返回文本，不写文件；用 CLI init-docs --write 落盘）。"""
        paper = registry.paper(pid)
        return {"path": paper.name + "/" + config.DECLARATION, "toml": config.declaration_toml(paper),
                "command": f"python -m marglot init-docs --paper {paper.name} --write"}

    @app.get("/api/papers/{pid}/document")
    def document(pid: str, base: str | None = None, supp: int = 0, refresh: int = 0, doc: str | None = None) -> Response:
        state = registry.state(pid, doc)
        if base and (len(base) > 200 or base.startswith("-")):
            raise HTTPException(400, "基准 ref 不合法")
        built = get_built(state, base, bool(supp), bool(refresh))
        payload = dict(built.doc)
        payload["signature"] = built.signature
        store = registry.store(pid)
        payload["round"] = store.current_round()
        dconf = state.doc
        if dconf.id == "main":
            paper = registry.paper(pid)
            payload["pages"] = pagesmod.page_summary(dconf.root, dconf.build_dir, dconf.page_limit or paper.page_limit,
                                                     previous_pages(store, "main"))
        else:
            payload["pages"] = pagesmod.doc_page_summary(dconf, previous_pages(store, dconf.id))
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        return Response(body, media_type="application/json")

    @app.get("/api/papers/{pid}/version")
    def version(pid: str, base: str | None = None, supp: int = 0, doc: str | None = None) -> dict:
        state = registry.state(pid, doc)
        return {"signature": state.current_signature(base or None, bool(supp))}

    def rebuild_one(pid: str, did: str, base: str | None, supp: bool, compile_: bool) -> dict:
        paper = registry.paper(pid)
        state = registry.state(pid, did)
        out: dict = {"paper": paper.id, "doc": state.doc_id}
        if compile_:
            out["compile"] = builds.compile_doc(paper, state.doc, paper.state_dir(state_root))
        try:
            built = state.get(base_ref=base or None, include_supp=supp, force=True)
            out.update({"ok": True, "signature": built.signature, "stats": summary(built.stats)})
        except Exception as exc:  # noqa: BLE001
            out.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return out

    @app.post("/api/papers/{pid}/rebuild")
    def rebuild(pid: str, base: str | None = None, supp: int = 0, doc: str | None = None, compile: int = 0) -> dict:
        """重新解析（compile=1 时先按声明的 build 命令编译）。doc=all 重建这篇论文的全部文档。"""
        paper = registry.paper(pid)
        if doc == "all":
            results = [rebuild_one(pid, d.id, base, False, bool(compile)) for d in paper.docs()[0]]
            return {"results": results, "ok": all(r["ok"] for r in results)}
        result = rebuild_one(pid, registry.doc(pid, doc).id, base, bool(supp), bool(compile))
        if not result["ok"]:
            raise HTTPException(422, result["error"])
        return result

    @app.post("/api/rebuild-all")
    def rebuild_all(compile: int = 0) -> dict:
        results = []
        for paper in cfg.papers:
            for d in paper.docs()[0]:
                results.append(rebuild_one(paper.id, d.id, None, False, bool(compile)))
        return {"results": results, "ok": all(r["ok"] for r in results)}

    @app.get("/api/papers/{pid}/refs")
    def refs(pid: str) -> dict:
        paper = registry.paper(pid)
        options = []
        submitted = [r for r in registry.store(pid).rounds() if r.get("submitted_at")]
        for r in reversed(submitted[-6:]):
            ref = r.get("snapshot_sha") or r.get("commit_sha")
            if ref and gitinfo.resolve(cfg.repo, ref):
                what = "快照" if r.get("snapshot_sha") else "HEAD"
                options.append({"ref": ref, "label": f"第 {r['round']} 轮提交时（{what} {ref[:7]}）",
                                "group": "批注轮次", "available": True})
        return {"options": options + gitinfo.ref_options(cfg.repo, manuscript_prefix(paper, cfg.repo),
                                                         paper.manuscript, paper.name)}

    @app.get("/api/papers/{pid}/figures/{fid}.png")
    def figure(pid: str, fid: str, doc: str | None = None) -> FileResponse:
        if not re.fullmatch(r"[0-9a-f]{16}", fid):
            raise HTTPException(404, "图片编号不合法")
        state = registry.state(pid, doc)
        path = state.figures.preview(fid)
        if path is None or not path.is_file():
            raise HTTPException(404, "没有这张图的预览")
        media = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=3600"})

    # -- 批注 ----------------------------------------------------------------
    @app.get("/api/papers/{pid}/annotations")
    def list_annotations(pid: str, round: int | None = None, status: str | None = None, doc: str | None = None) -> dict:
        store = registry.store(pid)
        try:
            return {"annotations": store.list(round=round, status=status or None, doc=doc or None),
                    "rounds": store.rounds(), "doc_counts": store.doc_counts()}
        except StoreError as exc:
            raise store_error(exc) from None

    @app.post("/api/papers/{pid}/annotations")
    async def create_annotation(pid: str, request: Request, doc: str | None = None) -> dict:
        store = registry.store(pid)
        payload = await json_body(request)
        if "doc" not in payload:
            payload["doc"] = doc or "main"
        registry.doc(pid, str(payload.get("doc") or "main"))  # 文档须存在
        try:
            note, created = store.create_idempotent(
                **{k: payload.get(k) for k in ("doc", "para_id", "lang", "category", "quote", "text", "zh_sha", "en_sha",
                                               "client_request_id", "tags", "para_ids") if k in payload})
            return {**note, "deduplicated": not created}
        except StoreError as exc:
            raise store_error(exc) from None
    @app.patch("/api/papers/{pid}/annotations/{aid}")
    async def update_annotation(pid: str, aid: int, request: Request) -> dict:
        store = registry.store(pid)
        payload = await json_body(request)
        try:
            return store.update(aid, **payload)
        except StoreError as exc:
            raise store_error(exc) from None

    @app.delete("/api/papers/{pid}/annotations/{aid}")
    def delete_annotation(pid: str, aid: int) -> dict:
        store = registry.store(pid)
        try:
            store.delete(aid)
        except StoreError as exc:
            raise store_error(exc) from None
        return {"deleted": aid}

    @app.post("/api/papers/{pid}/annotations/{aid}/accept")
    def accept_annotation(pid: str, aid: int) -> dict:
        try:
            return {"thread": registry.store(pid).accept(aid)}
        except StoreError as exc:
            raise store_error(exc) from None

    @app.post("/api/papers/{pid}/annotations/{aid}/followup")
    async def followup_annotation(pid: str, aid: int, request: Request) -> dict:
        store = registry.store(pid)
        payload = await json_body(request)
        rid = payload.get("client_request_id")
        try:
            note = store.followup(aid, payload.get("text"), str(rid) if rid else None)
            return {"followup": note, "thread": store.thread(aid)}
        except StoreError as exc:
            raise store_error(exc) from None

    @app.get("/api/papers/{pid}/para-diff")
    def para_diff(pid: str, para: str, base: str, doc: str | None = None) -> dict:
        """某段相对某个提交/同步点的行内对比（批注“改前与改后”）。base 不会触发整页返回，只回这一段。"""
        if len(base) > 200 or base.startswith("-") or len(para) > 200:
            raise HTTPException(400, "参数不合法")
        state = registry.state(pid, doc)
        if gitinfo.resolve(cfg.repo, base) is None:
            raise HTTPException(404, f"无法解析 {base}")
        built = get_built(state, base, False, False)
        for row in built.doc["rows"]:
            if (row.get("id") or row.get("key")) == para and not row.get("deleted"):
                return {"base": base, "para": para, "changed": row.get("changed"), "diff": row.get("diff"),
                        "base_note": built.doc["header"]["base"].get("note")}
        raise HTTPException(404, "没有这个段落")

    @app.get("/api/papers/{pid}/reads")
    def reads(pid: str, doc: str | None = None) -> dict:
        return {"reads": registry.store(pid).reads(registry.doc(pid, doc).id)}

    @app.put("/api/papers/{pid}/reads")
    async def set_read(pid: str, request: Request, doc: str | None = None) -> dict:
        store = registry.store(pid)
        did = registry.doc(pid, doc).id
        payload = await json_body(request)
        items = payload.get("items") if isinstance(payload.get("items"), list) else [payload]
        try:
            for item in items[:2000]:
                store.set_read(str(item.get("para_id", "")), bool(item.get("read", True)), item.get("zh_sha"),
                               item.get("en_sha"), doc=did)
        except StoreError as exc:
            raise store_error(exc) from None
        return {"reads": store.reads(did)}

    @app.get("/api/papers/{pid}/rounds")
    def rounds(pid: str) -> dict:
        return {"rounds": registry.store(pid).rounds()}

    @app.post("/api/papers/{pid}/rounds/submit")
    async def submit(pid: str, request: Request) -> dict:
        store = registry.store(pid)
        paper = registry.paper(pid)
        payload = await json_body(request)
        head = gitinfo.head(cfg.repo)
        tag = None
        state_file = paper.doc("main").root / "SYNC.json" if "main" in {d.id for d in paper.docs()[0]} \
            else paper.manuscript / "SYNC.json"
        if state_file.is_file():
            try:
                tag = json.loads(state_file.read_text(encoding="utf-8")).get("tag")
            except ValueError:
                tag = None
        # 记下此刻页面所渲染的稿件（工作区，含未提交改动），作为下一轮“和上一轮对比”的基准。
        number = store.current_round()["round"]
        snap = gitinfo.snapshot(cfg.repo, manuscript_prefix(paper, cfg.repo),
                                f"refs/paper-review/{paper.name}/round-{number}",
                                f"paper-review: {paper.name} 第 {number} 轮提交时的稿件快照")
        try:
            submitted = store.submit_round(commit=head.get("commit"), sync_tag=tag,
                                           note=str(payload.get("note") or "")[:2000] or None, snapshot=snap)
        except StoreError as exc:
            raise store_error(exc) from None
        write_event(registry.paper(pid), registry.state_root, submitted, store)
        return {"submitted": submitted, "current": store.current_round()}

    return app


def previous_pages(store: Store, doc: str = "main") -> dict | None:
    latest = store.latest_submitted()
    key = f"pages_r{latest}" if doc == "main" else f"pages_r{latest}:{doc}"
    raw = store.get_meta(key) if latest else None
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def write_event(paper: PaperConfig, state_root: Path | None, submitted: dict, store: Store) -> Path | None:
    """提交一轮后写事件文件（供统筹守望）：<state>/events/round-<轮>-<UTC>.json；顺带记下此刻页数。"""
    from datetime import datetime, timezone

    try:
        docs = paper.docs()[0]
        for doc in docs:
            pages = pagesmod.doc_pages(doc)
            key = f"pages_r{submitted['round']}" if doc.id == "main" else f"pages_r{submitted['round']}:{doc.id}"
            store.set_meta(key, json.dumps(pages))
        per_doc = {k: v.get("total", 0) for k, v in store.doc_counts().items()}
        round_counts: dict[str, int] = {}
        for note in store.list(round=submitted["round"]):
            round_counts[note["doc"]] = round_counts.get(note["doc"], 0) + 1
        out = paper.state_dir(state_root) / "events"
        out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc)
        event = {"event": "round_submitted", "paper": paper.id, "paper_dir": paper.name, "round": submitted["round"],
                 "count": submitted["count"], "docs": round_counts, "doc_totals": per_doc,
                 "submitted_at": submitted.get("submitted_at"),
                 "commit": submitted.get("commit_sha"), "sync_tag": submitted.get("sync_tag"),
                 "note": submitted.get("note"), "written_at": stamp.isoformat(timespec="seconds")}
        path = out / f"round-{submitted['round']}-{stamp.strftime('%Y%m%dT%H%M%SZ')}.json"
        path.write_text(json.dumps(event, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path
    except OSError:
        return None


async def json_body(request: Request) -> dict:
    if "application/json" not in request.headers.get("content-type", ""):
        raise HTTPException(415, "请求体必须是 JSON")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "JSON 无法解析") from None
    if not isinstance(payload, dict):
        raise HTTPException(400, "JSON 必须是对象")
    return payload


def summary(stats: dict) -> dict:
    return {
        "zh_blocks": stats["zh_blocks"],
        "en_blocks": stats["en_blocks"],
        "aligned": stats["aligned"],
        "zh_only": len(stats["zh_only"]),
        "en_only": len(stats["en_only"]),
        "unknown_macros": {lang: stats["render"][lang]["unknown_macros"] for lang in ("zh", "en")},
        "changed": stats["changed"],
    }


def check_host(host: str) -> str:
    if host not in LOOPBACK:
        raise ValueError(f"只允许监听本机回环地址（127.0.0.1 / localhost / ::1），拒绝：{host}")
    return host


def server_config(app: FastAPI, host: str, port: int):
    """构造 uvicorn 配置（单独成函数，便于测试校验监听地址）。"""
    import uvicorn

    return uvicorn.Config(app, host=check_host(host), port=port, log_level="info", access_log=False,
                          proxy_headers=False, server_header=False, timeout_graceful_shutdown=3)


def write_server_file(path: Path, host: str, port: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": os.getpid(), "host": host, "port": port}, ensure_ascii=False), encoding="utf-8")
