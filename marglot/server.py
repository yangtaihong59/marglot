"""本机审阅服务（FastAPI）。

安全边界：
- 只监听回环地址（127.0.0.1 / localhost / ::1），远程查看用 SSH 端口转发；
- 校验 Host 头只能是回环名，防 DNS 重绑定；写操作要求自定义请求头 X-Paper-Review，防跨站请求；
- 论文只来自 config.toml 白名单；不接受任意文件路径；
- 稿件源文件、构建产物、Git 只读；核心只写批注库与 paper-session/review/；插件的写入范围见各自的 capabilities。

核心只挂核心路由（论文、文档、批注、已读、轮次、插件清单、界面遥控 /api/ui/…，见 remote.py）；其余路由、守卫、存储都由插件经钩子提供，
核心不按名字认插件。
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from . import branding, config, gitinfo, remote, tools
from . import rounds as roundsmod
from .config import LOOPBACK, Config, DocConfig, PaperConfig
from .document import PaperState, manuscript_prefix
from .plugins import PluginError, PluginHost, available_plugins
from .store import DOC_RE, Store, StoreError

# 前端资源：已安装时随包放在 marglot/static，从源码目录运行时在仓库根目录的 static/。
_PACKAGE_DIR = Path(__file__).resolve().parent
STATIC_DIR = next(d for d in (_PACKAGE_DIR / "static", _PACKAGE_DIR.parent / "static") if d.is_dir())


def index_html(plugins: PluginHost | None = None) -> str:
    """static/index.html（平铺窗口壳，设计见 static/DESIGN.md）里的 {{APP_TITLE}} 等占位符换成 branding 中的名字，
    插件占位符换成已启用插件的清单（壳据此开关应用与文档扩展）、样式与脚本：早期样式在 tokens.css 之前，
    其余样式在 shell.css 之前；早期脚本（第三方库）在壳的脚本之前，其余脚本在壳的脚本之后（可调用 Tiling.app / Tiling.docExt）。"""
    text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for key, value in branding.html_placeholders().items():
        text = text.replace("{{" + key + "}}", value)

    def links(items):
        return "\n".join(f'<link rel="stylesheet" href="{s}">' for s in items)

    def tags(items):
        return "\n".join(f'<script defer src="{s}"></script>' for s in items)

    host = plugins
    text = text.replace("{{PLUGIN_EARLY_STYLES}}", links(host.styles(early=True) if host else []))
    text = text.replace("{{PLUGIN_EARLY_SCRIPTS}}", tags(host.scripts(early=True) if host else []))
    text = text.replace("{{PLUGIN_STYLES}}", links(host.styles() if host else []))
    text = text.replace("{{PLUGIN_SCRIPTS}}", tags(host.scripts() if host else []))
    text = text.replace("{{PLUGIN_NAMES}}", " ".join(host.enabled) if host else "")
    return text


class Registry:
    """每篇论文、每个文档的渲染缓存与每篇论文的批注库（惰性创建）。论文与文档清单每次请求重新读取。"""

    def __init__(self, cfg: Config, state_root: Path | None, plugins: PluginHost | None = None):
        self.cfg = cfg
        self.plugins = plugins
        self.open_store = plugins.hook("store.open") if plugins else None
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
                state = self.states[key] = PaperState(paper, self.cfg.repo, paper.state_dir(self.state_root), did,
                                                      plugins=self.plugins)
            else:
                state.paper = paper
            return state

    def store(self, pid: str) -> Store:
        paper = self.paper(pid)
        with self.lock:
            if paper.id not in self.stores:
                path = paper.state_dir(self.state_root) / "annotations.sqlite"
                # 存储插件（钩子 store.open）；没有宿主时（直接构造 Registry）用 SQLite。
                self.stores[paper.id] = self.open_store(paper, path) if self.open_store else Store(path, paper.name)
            return self.stores[paper.id]

    def state_dir(self, pid: str) -> Path:
        return self.paper(pid).state_dir(self.state_root)


def create_app(cfg: Config, default_paper: str | None = None, state_root: Path | None = None, *,
               plugins=None, plugin_table: dict | None = None, **options) -> FastAPI:
    """plugins：可用插件（默认内置清单 marglot.builtin.BUILTIN；测试或第三方可显式传入）；
    plugin_table：覆盖 config.toml 的 [plugins]；其余关键字参数作为宿主运行参数（ctx.options）交给插件，
    如命令行 serve 上插件登记的参数。"""
    app = FastAPI(title=branding.APP_NAME, docs_url=None, redoc_url=None, openapi_url=None)
    table = plugin_table if plugin_table is not None else cfg.extra.get("plugins", {})
    if plugins is None:
        from .builtin import BUILTIN

        plugins = available_plugins(BUILTIN, table)
    host = PluginHost(plugins, table, {**options, "state_root": state_root})
    check_required(host)
    guards = host.hooks("http.guard")
    registry = Registry(cfg, state_root, host)
    app.state.registry = registry
    app.state.plugins = host

    @app.middleware("http")
    async def guard(request: Request, call_next):
        for check in guards:  # 第一个守卫来自 essential 插件（Host 白名单、CSRF 头），其后是追加的守卫
            denied = check(request)
            if denied is not None:
                return denied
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
        elif request.url.path.startswith("/static/"):
            # 前端脚本与样式直接按文件名引用、不带版本号：每次用 ETag/Last-Modified 重新验证，未改返回 304
            response.headers.setdefault("Cache-Control", "no-cache")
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
            item = {**doc.as_dict(paper.dir), "counts": counts.get(doc.id, {})}
            for extra in host.hooks("doc.status"):  # 插件给的附加字段（如构建状态）
                item.update(extra(paper, doc, state_dir, state.last if state else None))
            items.append(item)
        known = {d.id for d in docs}
        orphans = {k: v for k, v in counts.items() if k not in known}
        return {"paper": {"id": paper.id, "dir": paper.name}, "docs": items, "declared": info["declared"],
                "declaration": paper.name + "/" + config.DECLARATION, "errors": info["errors"],
                "orphans": orphans}

    host.mount(app, {"registry": registry, "get_built": get_built, "cfg": cfg})
    app.state.remote = remote.Remote()
    remote.mount(app, app.state.remote, json_body)

    @app.get("/")
    def index() -> Response:
        return Response(index_html(host), media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})

    @app.get("/api/plugins")
    def plugin_list() -> dict:
        return {"plugins": host.describe(), "enabled": host.enabled, "errors": host.errors[-20:],
                "tools": {"declared": tools.declared(), "recent": tools.recent(30)}}

    @app.get("/api/papers")
    def papers() -> dict:
        found = cfg.papers
        ids = {p.id for p in found}
        default = default_paper if default_paper in ids else (found[0].id if found else None)
        return {
            "default": default,
            "papers": [{"id": p.id, "dir": p.name, "name": p.display_name, "short": p.label, "source": p.source} for p in found],
        }

    @app.get("/api/papers/{pid}/docs")
    def docs(pid: str) -> dict:
        return doc_entries(registry.paper(pid))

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
        for extra in host.hooks("document.payload"):  # 插件给的附加字段
            payload.update(extra(registry.paper(pid), state.doc, store, payload))
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        return Response(body, media_type="application/json")

    @app.get("/api/papers/{pid}/version")
    def version(pid: str, base: str | None = None, supp: int = 0, doc: str | None = None) -> dict:
        state = registry.state(pid, doc)
        return {"signature": state.current_signature(base or None, bool(supp))}

    def need_compiler(compile_: int) -> None:
        if compile_ and host.hook("doc.compile") is None:
            raise HTTPException(404, "没有启用提供编译的插件（钩子 doc.compile）")

    def rebuild_one(pid: str, did: str, base: str | None, supp: bool, compile_: bool) -> dict:
        paper = registry.paper(pid)
        state = registry.state(pid, did)
        out: dict = {"paper": paper.id, "doc": state.doc_id}
        if compile_:
            out["compile"] = host.hook("doc.compile")(paper, state.doc, paper.state_dir(state_root))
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
        need_compiler(compile)
        if doc == "all":
            results = [rebuild_one(pid, d.id, base, False, bool(compile)) for d in paper.docs()[0]]
            return {"results": results, "ok": all(r["ok"] for r in results)}
        result = rebuild_one(pid, registry.doc(pid, doc).id, base, bool(supp), bool(compile))
        if not result["ok"]:
            raise HTTPException(422, result["error"])
        return result

    @app.post("/api/papers/{pid}/render-rules")
    async def render_rule(pid: str, request: Request) -> dict:
        """页面上点未识别标记选的处理方式：写入这篇论文 paper-review.toml 的 [render]，再重新解析它的全部文档。"""
        paper = registry.paper(pid)
        payload = await json_body(request)
        try:
            config.set_render_rule(paper, str(payload.get("name", "")), str(payload.get("kind", "")))
        except (config.ConfigError, ValueError) as exc:
            raise HTTPException(400, f"无法写入 {config.DECLARATION}：{exc}") from None
        results = [rebuild_one(pid, d.id, None, False, False) for d in paper.docs()[0]]
        return {"results": results, "ok": all(r["ok"] for r in results)}

    @app.post("/api/rebuild-all")
    def rebuild_all(compile: int = 0) -> dict:
        need_compiler(compile)
        results = []
        for paper in cfg.papers:
            for d in paper.docs()[0]:
                results.append(rebuild_one(paper.id, d.id, None, False, bool(compile)))
        return {"results": results, "ok": all(r["ok"] for r in results)}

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

    @app.get("/api/papers/{pid}/reads")
    def reads(pid: str, doc: str | None = None) -> dict:
        return {"reads": registry.store(pid).reads(registry.doc(pid, doc).id)}

    @app.put("/api/papers/{pid}/reads")
    async def set_read(pid: str, request: Request, doc: str | None = None) -> dict:
        store = registry.store(pid)
        did = registry.doc(pid, doc).id
        payload = await json_body(request)
        items = payload.get("items") if isinstance(payload.get("items"), list) else [payload]
        commit = None
        if any(bool(item.get("read", True)) for item in items[:2000]):
            # 记下读时的稿件版本（提交，或含未提交改动的工作区快照），“读后有改动”据此复原读时那一版。
            paper = registry.paper(pid)
            commit = gitinfo.read_snapshot(cfg.repo, manuscript_prefix(paper, cfg.repo),
                                           f"refs/paper-review/{paper.name}/reads")
        try:
            for item in items[:2000]:
                store.set_read(str(item.get("para_id", "")), bool(item.get("read", True)), item.get("zh_sha"),
                               item.get("en_sha"), doc=did, commit_sha=commit)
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
        try:
            return roundsmod.submit(cfg, paper, store, host, payload.get("note"), paper.state_dir(state_root))
        except StoreError as exc:
            raise store_error(exc) from None

    return app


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


def check_required(host: PluginHost) -> None:
    """核心要求：essential 插件都已启用；第一个访问守卫来自 essential 插件（别的守卫只能追加在它之后）；
    恰有一个存储插件（钩子 store.open）。"""
    essential = [p.name for p in host.available if p.essential]
    missing = [name for name in essential if name not in host.enabled]
    if missing:
        raise PluginError(f"插件 {'、'.join(missing)} 必须启用（访问控制；别的访问插件只能在它之后追加）")
    owners = host.hook_owners("http.guard")
    if not owners or owners[0] not in essential:
        raise PluginError(f"访问守卫的顺序不对：必需插件（{'、'.join(essential) or '无'}）的守卫必须排在最前，现在是 {owners}")
    if host.hook("store.open") is None:
        raise PluginError("没有启用存储插件（钩子 store.open），批注无处保存")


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
