"""界面遥控：服务端到已打开页面的下行通道与白名单指令（设计见 static/DESIGN.md §10）。

- 下行用 SSE：页面（static/shell/remote.js）打开 ``GET /api/ui/events?client=<编号>&mode=<形态>``，连接存在即“已连接”；
  页面在键盘、鼠标、可见性变化与切工作区时 ``POST /api/ui/clients/<编号>`` 报告最近活跃、当前工作区与形态。
- 指令：命令行 ``marglot ui …`` ``POST /api/ui/command {client, action, args}``；服务端把指令推给页面并等它
  ``POST /api/ui/ack {id, ok, result | error}``，超时（默认 5 秒）报 504。不指定页面时发给最近活跃的页面；没有页面连接时报 404。
- 指令只能是 ``ACTIONS`` 里的几种；页面也只按同一张表执行，不执行任意代码。

所有状态只在内存里（服务重启后页面自动重连）；路由与别的写接口一样受访问守卫约束（回环 Host、X-Paper-Review 头）。
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from dataclasses import dataclass, field

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

ACTIONS = ("layout", "open", "goto", "workspace", "focus", "close", "close-workspace", "view", "briefs")
TIMEOUT = 5.0     # 秒：等页面应答
HEARTBEAT = 15.0  # 秒：SSE 空闲时发注释行，断开的连接借此及时发现


class RemoteError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class Client:
    id: str
    mode: str
    connected_at: float
    active_at: float
    workspace: int | None = None
    paper: str | None = None
    visible: bool = True
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)

    def describe(self) -> dict:
        return {"id": self.id, "mode": self.mode, "workspace": self.workspace, "paper": self.paper,
                "visible": self.visible, "active_at": self.active_at, "connected_at": self.connected_at}


class Remote:
    """已连接的页面与等待应答的指令。"""

    def __init__(self):
        self.clients: dict[str, Client] = {}
        self.pending: dict[str, asyncio.Future] = {}

    def connect(self, cid: str, mode: str) -> Client:
        old = self.clients.get(cid)
        if old is not None:
            old.queue.put_nowait(None)  # 立刻唤醒并结束被顶替的旧 SSE 协程，释放连接槽位
        now = time.time()
        client = self.clients[cid] = Client(cid, mode, now, now)  # 同一页面重连时顶替旧连接
        return client

    def disconnect(self, client: Client) -> None:
        if self.clients.get(client.id) is client:
            del self.clients[client.id]

    def report(self, cid: str, info: dict) -> None:
        if info.get("disconnect"):
            client = self.clients.get(cid)
            if client is not None:
                client.queue.put_nowait(None)
                self.disconnect(client)
            return
        client = self.clients.get(cid)
        if client is None:
            raise RemoteError(404, f"页面 {cid} 没有连接")
        client.mode = str(info.get("mode") or client.mode)
        client.workspace = info.get("workspace")
        client.paper = info.get("paper")
        client.visible = bool(info.get("visible", True))
        if info.get("active"):
            client.active_at = time.time()

    def listing(self) -> list[dict]:
        """按最近活跃排序（最近的在前）。"""
        return [c.describe() for c in sorted(self.clients.values(), key=lambda c: c.active_at, reverse=True)]

    def pick(self, cid: str | None) -> Client:
        if not self.clients:
            raise RemoteError(404, "没有已连接的页面：先在浏览器里打开审阅页面")
        if cid is None:
            return max(self.clients.values(), key=lambda c: c.active_at)
        if cid not in self.clients:
            raise RemoteError(404, f"没有页面 {cid}；已连接：{', '.join(self.clients)}")
        return self.clients[cid]

    async def send(self, cid: str | None, action: str, args: dict, timeout: float = TIMEOUT) -> dict:
        """把指令推给页面并等它应答，返回 {client, result}。"""
        if action not in ACTIONS:
            raise RemoteError(400, f"不支持的指令 {action}（只能是 {'、'.join(ACTIONS)}）")
        client = self.pick(cid)
        cmd = {"id": secrets.token_hex(6), "action": action, "args": args}
        future = asyncio.get_running_loop().create_future()
        self.pending[cmd["id"]] = future
        client.queue.put_nowait(cmd)
        try:
            reply = await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError:
            raise RemoteError(504, f"页面 {client.id} 没有在 {timeout:g} 秒内应答（指令 {action}）") from None
        finally:
            self.pending.pop(cmd["id"], None)
        if not reply.get("ok"):
            raise RemoteError(422, str(reply.get("error") or "页面执行失败"))
        return {"client": client.id, "result": reply.get("result")}

    def ack(self, reply: dict) -> None:
        """页面的应答；超时之后才到的应答丢弃。"""
        future = self.pending.get(str(reply.get("id")))
        if future is not None and not future.done():
            future.set_result(reply)

    async def stream(self, client: Client):
        """SSE：每条指令一个 data 事件；空闲时发心跳注释。队列收到 None 时主动结束流，连接断开时登记随之撤销。"""
        try:
            yield ": connected\n\n"
            while True:
                try:
                    cmd = await asyncio.wait_for(client.queue.get(), HEARTBEAT)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if cmd is None:
                    break
                yield "data: " + json.dumps(cmd, ensure_ascii=False) + "\n\n"
        finally:
            self.disconnect(client)


def mount(app: FastAPI, remote: Remote, read_json) -> None:
    """挂遥控路由。read_json：读取并校验 JSON 请求体（server.json_body）。"""

    def fail(exc: RemoteError) -> HTTPException:
        return HTTPException(exc.status, str(exc))

    @app.get("/api/ui/events")
    async def events(client: str, mode: str = "desk") -> StreamingResponse:
        if not client or len(client) > 40:
            raise HTTPException(400, "client 不合法")
        page = remote.connect(client, mode)
        return StreamingResponse(remote.stream(page), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/ui/clients")
    def clients() -> dict:
        return {"clients": remote.listing()}

    @app.post("/api/ui/clients/{cid}")
    async def report(cid: str, request: Request) -> dict:
        try:
            remote.report(cid, await read_json(request))
        except RemoteError as exc:
            raise fail(exc) from None
        return {"ok": True}

    @app.post("/api/ui/command")
    async def command(request: Request) -> dict:
        payload = await read_json(request)
        args = payload.get("args") or {}
        if not isinstance(args, dict):
            raise HTTPException(400, "args 必须是对象")
        try:
            return await remote.send(payload.get("client"), str(payload.get("action")), args,
                                     float(payload.get("timeout") or TIMEOUT))
        except RemoteError as exc:
            raise fail(exc) from None

    @app.post("/api/ui/ack")
    async def ack(request: Request) -> dict:
        remote.ack(await read_json(request))
        return {"ok": True}
