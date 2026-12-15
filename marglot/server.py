"""本机审阅服务（FastAPI）。

安全边界：
- 只监听回环地址（127.0.0.1 / localhost / ::1），远程查看用 SSH 端口转发；
- 校验 Host 头只能是回环名，防 DNS 重绑定；写操作要求自定义请求头 X-Paper-Review，防跨站请求；
- 论文只来自 config.toml 白名单；不接受任意文件路径；
- 插件开关单独写入用户配置目录，要求回环 Host 与同源 Origin。插件的写入范围见各自的 capabilities。

核心只挂核心路由（论文、文档、批注、已读、轮次、插件清单、界面遥控 /api/ui/…，见 remote.py）；其余路由、守卫、存储都由插件经钩子提供，
核心不按名字认插件。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import branding, config, gitinfo, plugin_settings, remote, tools, update_check, upgrade
from . import rounds as roundsmod
from .briefs import (
    BRIEF_STATES,
    BRIEFS_PAPER_ID,
    STATE_LABELS,
    BriefError,
    BriefsPaper,
    BriefsStore,
    brief_note_counts,
    brief_signature,
    briefs_dir,
)
from .briefs_md import parse_markdown_rows, render_brief_document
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
        self.briefs = BriefsStore(briefs_dir(cfg))
        self._briefs_paper = BriefsPaper(root=self.briefs.root)
        self.lock = threading.Lock()

    def paper(self, pid: str) -> PaperConfig:
        if pid == BRIEFS_PAPER_ID:
            return self._briefs_paper  # type: ignore[return-value]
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
        except (KeyError, BriefError) as exc:
            status = exc.status if isinstance(exc, BriefError) else 404
            raise HTTPException(status, exc.args[0] if exc.args else str(exc)) from None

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


class LiveApp:
    """每个请求只使用一个完整的 FastAPI 实例。切换时保留 SSE 连接，旧请求由原实例完成。"""

    def __init__(self, cfg, default_paper, state_root, plugins, plugin_table, overrides, options):
        self.cfg, self.default_paper, self.state_root = cfg, default_paper, state_root
        self.plugins, self.options = plugins, options
        self.base = cfg.extra.get("plugins", {}) if plugin_table is None else plugin_table
        self.path = plugin_settings.settings_path(cfg)
        self.stamp = self.file_stamp()
        self.values = plugin_settings.read(self.path) if overrides is None else overrides
        self.remote = remote.Remote()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.boot_id = secrets.token_hex(8)
        self.update_checker = update_check.BackgroundChecker(on_result=self._push_update)
        self.upgrader = upgrade.UpgradeManager(on_event=self._push_upgrade_event)
        self.current = self.build(self.values)
        self.revision = secrets.token_hex(12)
        self.briefs_stamp = self.state.registry.briefs.files_stamp()
        self.briefs_notes_stamp = self.state.registry.briefs.notes_stamp()

    def _broadcast(self, payload: dict) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        def send():
            for client in list(self.remote.clients.values()):
                client.queue.put_nowait(payload)

        try:
            loop.call_soon_threadsafe(send)
        except RuntimeError:
            pass

    def _push_update(self, state: dict) -> None:
        self._broadcast({"event": "update", "status": state, "boot_id": self.boot_id})

    def _push_upgrade_event(self, payload: dict) -> None:
        self._broadcast({**payload, "boot_id": self.boot_id})

    def close_sse_clients(self) -> None:
        """通知所有 SSE 流有序结束，避免服务关闭等待心跳超时。"""
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        def stop():
            for client in list(self.remote.clients.values()):
                client.queue.put_nowait(None)

        try:
            loop.call_soon_threadsafe(stop)
        except RuntimeError:
            pass

    @property
    def state(self):
        return self.current.state

    def build(self, values):
        table = plugin_settings.overlay(self.base, values)
        plugins = self.plugins
        if plugins is None:
            from .builtin import BUILTIN

            plugins = available_plugins(BUILTIN, table)
        return _build_app(self, plugins, table)

    def activate(self, app, values):
        self.current, self.values = app, values
        self.revision = secrets.token_hex(12)
        for client in self.remote.clients.values():
            client.queue.put_nowait({"event": "plugins", "enabled": self.state.plugins.enabled})

    def file_stamp(self):
        try:
            stat = self.path.stat()
            return stat.st_ino, stat.st_mtime_ns, stat.st_size
        except FileNotFoundError:
            return None

    def check_file(self):
        # CLI 或同配置的另一个实例也可能写入。只在文件有变化时读入并尝试重建。
        try:
            stamp = self.file_stamp()
            if stamp != self.stamp:
                self.stamp = stamp
                values = plugin_settings.read(self.path)
                if values != self.values:
                    self.activate(self.build(values), values)
        except Exception:
            logging.getLogger(__name__).exception("无法应用插件设置，保留当前实例")

    def check_briefs(self):
        # 简报文件或简报批注库有变化时，经现有 SSE 连接推给打开着的页面，实现自动刷新。
        try:
            briefs = self.state.registry.briefs
            files = briefs.files_stamp()
            if files != self.briefs_stamp:
                old = self.briefs_stamp
                self.briefs_stamp = files
                changed = sorted(
                    (old.keys() ^ files.keys())
                    | {k for k in (old.keys() & files.keys()) if old[k] != files[k]}
                )
                for client in self.remote.clients.values():
                    client.queue.put_nowait({"event": "briefs", "changed": changed})
            notes = briefs.notes_stamp()
            if notes != self.briefs_notes_stamp:
                self.briefs_notes_stamp = notes
                for client in self.remote.clients.values():
                    client.queue.put_nowait({"event": "briefs-notes"})
        except Exception:
            logging.getLogger(__name__).exception("检查简报变化失败")

    async def watch(self):
        # 页面空闲时可能只有 SSE 长连接。让 CLI 改动也能及时通知页面。
        while True:
            await asyncio.sleep(0.5)
            if self.remote.clients:
                self.check_file()
                self.check_briefs()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            self._loop = asyncio.get_running_loop()
            watcher = asyncio.create_task(self.watch())
            self.update_checker.start()
            try:
                await self.current(scope, receive, send)
            finally:
                self.update_checker.stop()
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
            return
        if scope["type"] == "http" and not scope["path"].startswith("/static/"):
            self.check_file()
        await self.current(scope, receive, send)

    def update(self, body):
        host = self.state.plugins
        if not body:
            from .plugins import CATEGORIES

            return {"revision": self.revision, "categories": list(CATEGORIES), "plugins": plugin_settings.catalog(host)}
        if body.get("revision") != self.revision:
            raise HTTPException(409, "插件设置已变化，请重新加载后再试")
        if body.keys() - {"revision", "changes", "name", "enabled", "preview", "confirmation"}:
            raise PluginError("只支持切换已安装的插件")
        if "changes" in body:
            if "name" in body or "enabled" in body:
                raise PluginError("changes 不能与 name/enabled 同时提供")
            requested = body["changes"]
        elif "name" in body or "enabled" in body:
            requested = {body.get("name"): body.get("enabled")}
        else:
            raise PluginError("请指定要更改的插件")
        change = plugin_settings.plan_batch(host, requested)
        if body.get("preview"):
            return {
                "revision": self.revision,
                "changes": change["changes"],
                "linked": change["linked"],
                "confirmation": change["message"] if change["confirm"] else "",
            }
        if change["confirm"] and body.get("confirmation") != change["message"]:
            return {"confirmation": change["message"], "changes": change["changes"], "linked": change["linked"]}
        if change["changes"]:
            candidate = self.build({**self.values, **change["changes"]})
            values = plugin_settings.save(self.path, self.values, change["changes"])
            self.activate(candidate, values)
        return {"enabled": self.state.plugins.enabled, "revision": self.revision}


def create_app(cfg: Config, default_paper: str | None = None, state_root: Path | None = None, *,
               plugins=None, plugin_table: dict | None = None, plugin_overrides: dict | None = None, **options) -> LiveApp:
    """构建可热切换的 ASGI 服务。plugin_table 可替换主配置，CLI 传 plugin_overrides 预检尚未落盘的选择。"""
    return LiveApp(cfg, default_paper, state_root, plugins, plugin_table, plugin_overrides, options)


def _build_app(live: LiveApp, plugins, table) -> FastAPI:
    cfg, default_paper, state_root = live.cfg, live.default_paper, live.state_root
    app = FastAPI(title=branding.APP_NAME, docs_url=None, redoc_url=None, openapi_url=None)
    host = PluginHost(plugins, table, {**live.options, "state_root": state_root})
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

    @app.post("/api/plugins/settings")
    async def settings(request: Request) -> dict:
        # 管理入口比一般写操作更严格。即使 ALLOWED_HOSTS 放行了反向代理也不开放。
        require_local_same_origin(request, "只能从本机同源页面管理插件")
        body = await json_body(request)
        if app is not live.current:
            raise HTTPException(409, "插件设置已变化，请刷新页面")
        try:
            return live.update(body)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(422, f"插件设置未更新：{exc}") from None

    host.mount(app, {"registry": registry, "get_built": get_built, "cfg": cfg})
    app.state.remote = live.remote
    remote.mount(app, app.state.remote, json_body)

    @app.get("/")
    def index() -> Response:
        return Response(index_html(host), media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})

    @app.get("/api/plugins")
    def plugin_list() -> dict:
        return {"plugins": host.describe(), "enabled": host.enabled, "errors": host.errors[-20:],
                "tools": {"declared": tools.declared(), "recent": tools.recent(30)}}

    @app.get("/api/update")
    def update_status(request: Request) -> dict:
        return {
            **update_check.status(),
            "can_upgrade": is_local_same_origin(request, require_origin=False),
            "upgrade": live.upgrader.snapshot(),
            "boot_id": live.boot_id,
        }

    @app.get("/api/update/upgrade")
    def upgrade_status(request: Request) -> dict:
        return {
            **live.upgrader.snapshot(),
            "can_upgrade": is_local_same_origin(request, require_origin=False),
            "boot_id": live.boot_id,
        }

    @app.post("/api/update/upgrade")
    def start_upgrade(request: Request) -> dict:
        require_local_same_origin(request, "只能在运行服务的电脑上升级")
        cur = update_check.status()
        try:
            snap = live.upgrader.start(
                from_version=str((cur.get("current") or {}).get("label") or ""),
                target_version=str((cur.get("latest") or {}).get("label") or ""),
            )
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        return {**snap, "boot_id": live.boot_id}

    @app.post("/api/update/settings")
    async def update_settings_route(request: Request) -> dict:
        body = await json_body(request)
        try:
            result = update_check.update_settings(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if body.get("auto_update_check") is True:
            live.update_checker.wake()
        live._push_update(result)
        return result

    @app.get("/api/papers")
    def papers() -> dict:
        found = cfg.papers
        ids = {p.id for p in found}
        default = default_paper if default_paper in ids else (found[0].id if found else None)
        return {
            "default": default,
            "papers": [{"id": p.id, "dir": p.name, "name": p.display_name, "short": p.label, "source": p.source} for p in found],
        }

    @app.get("/api/briefs")
    def list_briefs(session: str | None = None, state: str | None = None) -> dict:
        try:
            all_items = registry.briefs.list()
            items = registry.briefs.list(session=session or None, state=state or None)
        except BriefError as exc:
            raise store_error(exc) from None
        counts = brief_note_counts(registry.store(BRIEFS_PAPER_ID))
        sessions = sorted({b["session"] for b in all_items if b.get("session")})
        rows = []
        for b in items:
            c = counts.get(b["id"], {})
            entry = {k: b[k] for k in ("id", "session", "area", "title", "state", "summary", "next", "eta",
                                       "paths", "updated", "order", "version") if k in b}
            entry["open_notes"] = c.get("open", 0)
            entry["replied_notes"] = c.get("replied", 0)
            entry["total_notes"] = c.get("total", 0)
            rows.append(entry)
        return {"briefs": rows, "sessions": sessions, "states": list(BRIEF_STATES), "state_labels": dict(STATE_LABELS)}

    @app.get("/api/briefs/assets/{filename}")
    def brief_asset(filename: str) -> FileResponse:
        try:
            path, media = registry.briefs.resolve_asset(filename)
        except BriefError as exc:
            raise store_error(exc) from None
        return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=3600"})

    @app.get("/api/papers/{pid}/docs")
    def docs(pid: str) -> dict:
        if pid == BRIEFS_PAPER_ID:
            brief_docs, info = registry.paper(pid).docs()
            counts = registry.store(pid).doc_counts()
            items = [{**d.as_dict(), "counts": counts.get(d.id, {})} for d in brief_docs]
            return {"paper": {"id": BRIEFS_PAPER_ID, "dir": BRIEFS_PAPER_ID}, "docs": items,
                    "declared": True, "declaration": "", "errors": info["errors"], "orphans": {}}
        return doc_entries(registry.paper(pid))

    def brief_link_resolver():
        """构造单次简报渲染用的站内链接校验器（带文档行与简报块局部缓存，任何缺失只返回失效原因不报错）。"""
        doc_paras: dict[tuple[str, str], set[str] | None] = {}
        brief_paras: dict[str, set[str]] = {}

        def find_para(paras: set[str], wanted: str) -> str | None:
            if wanted in paras:
                return wanted
            if wanted.startswith("p-") and wanted[2:] in paras:
                return wanted[2:]
            return None

        def resolve(link: dict) -> dict:
            kind = link["kind"]
            if kind == "paper":
                pid = link["paper"]
                if pid == BRIEFS_PAPER_ID:
                    return {"ok": False, "reason": "简报链接请使用 marglot:brief/<id>"}
                try:
                    paper = registry.paper(pid)
                    d = registry.doc(paper.id, link["doc"])
                except HTTPException as exc:
                    return {"ok": False, "reason": str(exc.detail)}
                para = link.get("para")
                if para is not None:
                    key = (paper.id, d.id)
                    if key not in doc_paras:
                        try:
                            built = registry.state(paper.id, d.id).get()
                            doc_paras[key] = {
                                pid_val for r in built.doc["rows"] if not r.get("deleted")
                                for pid_val in (r.get("id"), r.get("key")) if pid_val
                            }
                        except Exception:  # noqa: BLE001 - 文档解析失败时不让整份简报报错
                            doc_paras[key] = None
                    paras = doc_paras[key]
                    if paras is None:
                        return {"ok": False, "reason": f"文档 {paper.id}/{d.id} 暂时无法解析"}
                    matched = find_para(paras, para)
                    if matched is None:
                        return {"ok": False, "reason": f"文档 {paper.id}/{d.id} 中没有段落 {para}"}
                    para = matched
                return {"ok": True, "paper": paper.id, "doc": d.id, "para": para}

            if kind == "note":
                try:
                    paper = registry.paper(link["paper"])
                except HTTPException as exc:
                    return {"ok": False, "reason": str(exc.detail)}
                try:
                    note = registry.store(paper.id).get(link["note"])
                except StoreError:
                    return {"ok": False, "reason": f"{paper.id} 中没有批注 #{link['note']}"}
                return {"ok": True, "paper": paper.id, "doc": note.get("doc") or "main",
                        "note": note.get("parent_id") or note["id"]}

            if kind == "round":
                if link["paper"] == BRIEFS_PAPER_ID:
                    return {"ok": False, "reason": "简报不按轮次查看"}
                try:
                    paper = registry.paper(link["paper"])
                except HTTPException as exc:
                    return {"ok": False, "reason": str(exc.detail)}
                rounds_set = {r["round"] for r in registry.store(paper.id).rounds()}
                if link["round"] not in rounds_set:
                    return {"ok": False, "reason": f"论文 {paper.id} 中没有第 {link['round']} 轮批注"}
                return {"ok": True, "paper": paper.id, "round": link["round"]}

            if kind == "brief":
                bid = link["brief"]
                try:
                    target_brief = registry.briefs.get(bid)
                except BriefError:
                    return {"ok": False, "reason": f"简报不存在：{bid}"}
                para = link.get("para")
                if para is not None:
                    if bid not in brief_paras:
                        brief_paras[bid] = {r["id"] for r in parse_markdown_rows(target_brief.get("detail") or "") if r.get("id")}
                    matched = find_para(brief_paras[bid], para)
                    if matched is None:
                        return {"ok": False, "reason": f"简报 {bid} 中没有段落 {para}"}
                    para = matched
                return {"ok": True, "brief": target_brief["id"], "para": para}

            return {"ok": False, "reason": "不支持的站内链接格式"}

        return resolve

    @app.get("/api/papers/{pid}/document")
    def document(pid: str, base: str | None = None, supp: int = 0, refresh: int = 0, doc: str | None = None) -> Response:
        if pid == BRIEFS_PAPER_ID:
            if not doc:
                raise HTTPException(400, "缺少简报 id（doc 参数）")
            try:
                brief = registry.briefs.get(doc)
            except BriefError as exc:
                raise store_error(exc) from None
            store = registry.store(pid)
            payload = render_brief_document(brief, store.current_round(), resolver=brief_link_resolver())
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            return Response(body, media_type="application/json")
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
        if pid == BRIEFS_PAPER_ID:
            if not doc:
                raise HTTPException(400, "缺少简报 id（doc 参数）")
            try:
                brief = registry.briefs.get(doc)
            except BriefError as exc:
                raise store_error(exc) from None
            return {"signature": brief_signature(brief)}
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
        items = payload.get("items", [payload])
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise HTTPException(400, "items 必须是段落记录列表")
        commit = None
        if pid != BRIEFS_PAPER_ID and any(item.get("read", True) and "restore" not in item for item in items):
            # 记下读时的稿件版本（提交，或含未提交改动的工作区快照），“读后有改动”据此复原读时那一版。
            paper = registry.paper(pid)
            commit = gitinfo.read_snapshot(cfg.repo, manuscript_prefix(paper, cfg.repo),
                                           f"refs/paper-review/{paper.name}/reads")
        try:
            previous = store.set_reads(items, doc=did, commit_sha=commit)
        except StoreError as exc:
            raise store_error(exc) from None
        return {"reads": store.reads(did), "previous": previous}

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


def is_local_same_origin(request: Request, *, require_origin: bool = True) -> bool:
    """本机同源校验：仅允许回环 Host 与同源页面，即使 ALLOWED_HOSTS 放行反向代理也不开放。"""
    if request.url.hostname not in LOOPBACK:
        return False
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        return False
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.headers.get('host')}"
    if require_origin:
        return origin == expected
    return origin is None or origin == expected


def require_local_same_origin(request: Request, detail: str) -> None:
    """本机同源管理操作守卫（插件设置与网页一键升级共用）。"""
    if not is_local_same_origin(request, require_origin=True):
        raise HTTPException(403, detail)


def check_host(host: str) -> str:
    if host not in LOOPBACK:
        raise ValueError(f"只允许监听本机回环地址（127.0.0.1 / localhost / ::1），拒绝：{host}")
    return host


def server_config(app: LiveApp, host: str, port: int):
    """构造 uvicorn 配置（单独成函数，便于测试校验监听地址）。"""
    import uvicorn

    return uvicorn.Config(app, host=check_host(host), port=port, log_level="info", access_log=False,
                          proxy_headers=False, server_header=False, timeout_graceful_shutdown=3)


def write_server_file(path: Path, host: str, port: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": os.getpid(), "host": host, "port": port}, ensure_ascii=False), encoding="utf-8")
