"""HTTP + WebSocket server.

Endpoints
---------
``GET  /health``       quick readiness probe used by the extension
``GET  /v1/status``    same payload as ``/health`` (alias kept for clarity)
``GET  /v1/stream``    WebSocket: live audio in, subtitle events out
``GET  /dev/``         self-test page with bundled speech samples

The WebSocket protocol is documented in ``docs/protocol.md``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any

from aiohttp import WSMsgType, web

from . import dev
from .config import Config
from .engine import Engine
from .pipeline import StreamingSession

log = logging.getLogger(__name__)

WS_HEARTBEAT = 20.0
ALLOWED_ORIGIN_PREFIXES = ("chrome-extension://", "http://127.0.0.1:", "http://localhost:")

CONFIG_KEY: web.AppKey[Config] = web.AppKey("config", Config)
ENGINE_KEY: web.AppKey[Engine] = web.AppKey("engine", Engine)


def _origin_allowed(request: web.Request) -> bool:
    """Only the extension and the local self-test page may open a stream.

    Any web page could otherwise use the user's GPU - or the API keys of a
    configured remote provider - through this server.
    """
    origin = request.headers.get("Origin", "")
    return not origin or origin.startswith(ALLOWED_ORIGIN_PREFIXES)


class _Stream:
    """One WebSocket connection = one streaming session."""

    def __init__(self, ws: web.WebSocketResponse, engine: Engine, config: Config) -> None:
        self.ws = ws
        self.engine = engine
        self.config = config
        self.session: StreamingSession | None = None
        self._outbox: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._sender: asyncio.Task[None] | None = None

    async def run(self) -> None:
        self._sender = asyncio.create_task(self._send_loop())
        try:
            async for msg in self.ws:
                if msg.type == WSMsgType.BINARY:
                    if self.session is not None:
                        self.session.feed(msg.data)
                elif msg.type == WSMsgType.TEXT:
                    await self._on_text(msg.data)
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                    break
        finally:
            if self.session is not None:
                await self.session.stop()
            self._outbox.put_nowait(None)
            if self._sender is not None:
                await self._sender

    async def _send_loop(self) -> None:
        while True:
            event = await self._outbox.get()
            if event is None or self.ws.closed:
                return
            try:
                await self.ws.send_str(json.dumps(event, ensure_ascii=False))
            except ConnectionResetError:
                return

    def emit(self, event: dict[str, Any]) -> None:
        self._outbox.put_nowait(event)

    async def _on_text(self, raw: str) -> None:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            self.emit({"type": "error", "code": "bad_json", "message": "Invalid JSON"})
            return
        kind = data.get("type")
        if kind == "start":
            await self._start(data.get("config") or {})
        elif kind == "stop":
            if self.session is not None:
                self.session.flush()
                await self.session.wait_idle(timeout=3.0)
                await self.session.stop()
                self.session = None
        elif kind == "ping":
            self.emit({"type": "pong", "ts": data.get("ts")})
        else:
            self.emit({"type": "error", "code": "unknown_type", "message": f"Unknown message type '{kind}'"})

    async def _start(self, requested: dict[str, Any]) -> None:
        if self.session is not None:
            return
        source_lang = str(requested.get("source_lang", "auto"))
        if source_lang not in ("auto", "en", "ru"):
            self.emit({"type": "error", "code": "bad_config", "message": "source_lang must be auto, en or ru"})
            return
        asr_model = requested.get("asr_model") if self.config.allow_client_override else None
        try:
            await self.engine.ensure_loaded()
            asr = await self.engine.get_asr(asr_model)
        except Exception as exc:  # noqa: BLE001 - tell the client, keep the socket open
            self.emit({"type": "error", "code": "models", "message": f"Model loading failed: {exc}"})
            return
        self.session = StreamingSession(
            asr=asr,
            mt=self.engine.mt,
            stream=self.config.stream,
            source_lang=source_lang,
            emit=self.emit,
        )
        self.session.start()
        log.info("session started (source_lang=%s)", source_lang)
        self.emit(
            {
                "type": "ready",
                "session_id": uuid.uuid4().hex[:8],
                "config": {
                    "source_lang": self.session.source_lang,
                    "target_lang": self.session.target_lang,
                    "asr_model": asr_model or self.config.asr.model,
                },
                "server": self.engine.info(),
            }
        )


async def _health(request: web.Request) -> web.Response:
    info = request.app[ENGINE_KEY].info()
    status = "error" if info["error"] else ("ok" if info["ready"] else "loading")
    return web.json_response({"status": status, **info}, status=503 if info["error"] else 200)


async def _stream(request: web.Request) -> web.WebSocketResponse:
    if not _origin_allowed(request):
        raise web.HTTPForbidden(text="origin not allowed")
    ws = web.WebSocketResponse(heartbeat=WS_HEARTBEAT, max_msg_size=0)
    await ws.prepare(request)
    await _Stream(ws, request.app[ENGINE_KEY], request.app[CONFIG_KEY]).run()
    return ws


def create_app(config: Config, engine: Engine, preload: bool = True) -> web.Application:
    app = web.Application()
    app[CONFIG_KEY] = config
    app[ENGINE_KEY] = engine
    app.router.add_get("/health", _health)
    app.router.add_get("/v1/status", _health)
    app.router.add_get("/v1/stream", _stream)
    app.router.add_get("/dev/", dev.index)
    app.router.add_get("/dev/sample/{name}", dev.sample)
    if preload:
        app.on_startup.append(_preload)
    return app


async def _preload(app: web.Application) -> None:
    async def _load() -> None:
        try:
            await app[ENGINE_KEY].ensure_loaded()
        except Exception:  # noqa: BLE001 - already logged; /health reports it
            pass

    asyncio.create_task(_load())
