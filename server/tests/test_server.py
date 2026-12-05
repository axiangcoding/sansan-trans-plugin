"""HTTP and WebSocket protocol (docs/protocol.md)."""

from __future__ import annotations

import asyncio

import pytest
from aiohttp import WSServerHandshakeError
from conftest import FakeASR, FakeMT, words_from

from sansan_core.asr.base import Transcript
from sansan_core.config import Config
from sansan_core.server import create_app


class FakeEngine:
    def __init__(self, asr: FakeASR, mt: FakeMT) -> None:
        self.asr = asr
        self.mt = mt

    async def ensure_loaded(self) -> None:
        return None

    async def get_asr(self, model: str | None = None) -> FakeASR:
        return self.asr

    def info(self) -> dict:
        return {
            "version": "test",
            "ready": True,
            "loading": False,
            "error": None,
            "asr": {"provider": "fake-asr"},
            "mt": {"provider": "fake-mt"},
        }


def transcript(duration: float) -> Transcript:
    text = "Good evening and welcome."
    return Transcript(text=text, words=words_from(text, duration), language="en", language_probs={"en": 1.0})


@pytest.fixture
def app():
    engine = FakeEngine(FakeASR([transcript]), FakeMT())
    return create_app(Config(), engine, preload=False)


async def test_health(aiohttp_client, app) -> None:
    response = await (await aiohttp_client(app)).get("/health")
    assert response.status == 200
    body = await response.json()
    assert body["status"] == "ok"
    assert body["ready"] is True


async def test_dev_page(aiohttp_client, app) -> None:
    client = await aiohttp_client(app)
    response = await client.get("/dev/")
    assert response.status == 200
    assert "movie_player" in await response.text()
    assert (await client.get("/dev/sample/nope")).status == 404


async def test_stream_session(aiohttp_client, app, speech_pcm: bytes) -> None:
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/v1/stream")

    await ws.send_json({"type": "start", "config": {"source_lang": "en"}})
    ready = await ws.receive_json()
    assert ready["type"] == "ready"
    assert ready["config"]["source_lang"] == "en"
    assert ready["server"]["asr"]["provider"] == "fake-asr"

    await ws.send_bytes(speech_pcm)
    # The speaker is still talking when the audio ends, so "stop" is what
    # closes the turn and produces the final subtitle.
    await ws.send_json({"type": "stop"})
    subtitle = None
    for _ in range(200):
        event = await asyncio.wait_for(ws.receive_json(), timeout=5)
        if event["type"] == "subtitle" and event["status"] == "final":
            subtitle = event
            break
    assert subtitle is not None
    assert subtitle["text"] == "Good evening and welcome."
    assert subtitle["translation"] == "译:Good evening and welcome."
    assert subtitle["source_lang"] == "en"

    await ws.send_json({"type": "ping", "ts": 42})
    while True:
        event = await asyncio.wait_for(ws.receive_json(), timeout=5)
        if event["type"] == "pong":
            assert event["ts"] == 42
            break

    await ws.close()


async def test_stream_rejects_unknown_source_language(aiohttp_client, app) -> None:
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/v1/stream")
    await ws.send_json({"type": "start", "config": {"source_lang": "fr"}})
    event = await ws.receive_json()
    assert event["type"] == "error"
    assert event["code"] == "bad_config"
    await ws.close()


async def test_stream_rejects_other_origins(aiohttp_client, app) -> None:
    client = await aiohttp_client(app)
    with pytest.raises(WSServerHandshakeError) as excinfo:
        await client.ws_connect("/v1/stream", headers={"Origin": "https://example.com"})
    assert excinfo.value.status == 403


async def test_stream_allows_the_extension_origin(aiohttp_client, app) -> None:
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/v1/stream", headers={"Origin": "chrome-extension://abcdef"})
    await ws.send_json({"type": "nonsense"})
    event = await ws.receive_json()
    assert event["code"] == "unknown_type"
    await ws.close()
