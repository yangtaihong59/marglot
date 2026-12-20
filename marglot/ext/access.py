"""内置插件 access-loopback（必须启用）与 store-sqlite（默认存储后端）。

access-loopback：经钩子 ``http.guard`` 给每个请求把关——
- Host 头只能是回环名（127.0.0.1 / localhost / [::1]，可带端口），或环境变量 ``MARGLOT_ALLOWED_HOSTS``
  （旧名 ``PAPER_REVIEW_ALLOWED_HOSTS``）列出的私网名，防 DNS 重绑定；
- 写操作（POST/PUT/PATCH/DELETE）必须带请求头 ``X-Paper-Review: 1``，防跨站请求。
它声明 essential：关闭时服务拒绝启动（核心要求至少这一层访问控制）；别的访问插件只能在它之后追加守卫，不能替换它。
安全响应头（CSP、nosniff、no-referrer、DENY）由核心中间件统一加，不属于任何插件。

store-sqlite：经钩子 ``store.open`` 提供批注库 ``<state>/annotations.sqlite``（``marglot.store.Store``，
schema ``paper_review.annotations.v3``）。换存储后端的插件须实现 ``store.AnnotationStore`` 协议，
并读写同一 schema（或自带迁移）。
"""

from __future__ import annotations

import re

from fastapi.responses import JSONResponse

from .. import branding
from ..plugins import Plugin, PluginContext

CSRF_HEADER = "x-paper-review"
HOST_RE = re.compile(r"^(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?$", re.I)


def extra_hosts() -> set[str]:
    return {h.strip().lower() for h in (branding.env("ALLOWED_HOSTS") or "").split(",") if h.strip()}


EXTRA_HOSTS = extra_hosts()


def host_allowed(host: str) -> bool:
    if HOST_RE.match(host):
        return True
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return name.lower() in EXTRA_HOSTS


def guard(request):
    host = request.headers.get("host", "")
    if not host_allowed(host):
        return JSONResponse({"detail": "只接受本机回环地址的请求（请通过 SSH 端口转发访问）"}, status_code=403)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.headers.get(CSRF_HEADER) != "1":
        return JSONResponse({"detail": "缺少请求头 X-Paper-Review: 1"}, status_code=403)
    return None


def _setup_access(ctx: PluginContext) -> None:
    ctx.add_hook("http.guard", guard)


def _setup_store(ctx: PluginContext) -> None:
    from ..store import Store, paper_langs

    from ..notes import document_action

    ctx.add_note_source("doc", actions=("create", "edit", "followup", "close", "reopen"),
                        scan=Store.scan_notes, dispatch=document_action, decisions=Store.waiting_notes)
    ctx.add_hook("store.lookup", Store.lookup)
    ctx.add_hook("store.open", lambda paper, path: Store(path, paper.name, langs=lambda: paper_langs(paper)))


ACCESS_LOOPBACK = Plugin(
    name="access-loopback", display_name="访问控制", category="存储与访问", version="1",
    summary="访问控制：只接受回环/白名单 Host，写操作要求 X-Paper-Review 头（必须启用）",
    setup=_setup_access, essential=True,
)
STORE_SQLITE = Plugin(
    name="store-sqlite", display_name="批注存储", category="存储与访问", version="1",
    summary="批注库：SQLite（paper-session/review/annotations.sqlite，schema paper_review.annotations.v3）",
    setup=_setup_store, capabilities=("write:<论文>/paper-session/review/annotations.sqlite",),
)
