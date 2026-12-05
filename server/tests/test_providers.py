"""Third-party providers: the OpenAI-compatible speech and translation endpoints.

The endpoints are replaced by a local test server, so the request format and
the response handling are checked without any network access.
"""

from __future__ import annotations

import asyncio

import numpy as np
import pytest
from aiohttp import web

from sansan_core.asr import create_asr
from sansan_core.asr.openai_compat import OpenAICompatASR
from sansan_core.config import AsrConfig, MtConfig
from sansan_core.mt import create_mt
from sansan_core.mt.openai_compat import OpenAICompatTranslator


def chat_app(reply: str, status: int = 200) -> tuple[web.Application, list[dict]]:
    requests: list[dict] = []

    async def completions(request: web.Request) -> web.Response:
        requests.append(await request.json())
        if status != 200:
            return web.json_response({"error": {"message": "boom"}}, status=status)
        return web.json_response({"choices": [{"message": {"role": "assistant", "content": reply}}]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)
    return app, requests


def transcription_app(payload: dict) -> tuple[web.Application, list[dict]]:
    requests: list[dict] = []

    async def transcriptions(request: web.Request) -> web.Response:
        form = await request.post()
        requests.append(
            {"model": form["model"], "language": form.get("language"), "audio": form["file"].file.read()}
        )
        return web.json_response(payload)

    app = web.Application()
    app.router.add_post("/v1/audio/transcriptions", transcriptions)
    return app, requests


async def test_openai_compat_translation(aiohttp_client) -> None:
    app, requests = chat_app('<think>hmm</think>\n"晚上好。"')
    client = await aiohttp_client(app)
    translator = OpenAICompatTranslator(
        base_url=str(client.make_url("/v1")),
        model="test-model",
        prompt="把{src_name}翻译成{tgt_name}",
    )

    # urllib blocks, so the call runs in a thread like it does in the pipeline.
    result = await asyncio.to_thread(translator.translate, "Good evening.", "en")

    assert result == "晚上好。"
    body = requests[0]
    assert body["model"] == "test-model"
    assert body["messages"] == [
        {"role": "system", "content": "把英语翻译成中文"},
        {"role": "user", "content": "Good evening."},
    ]


async def test_openai_compat_translation_of_empty_text_makes_no_request(aiohttp_client) -> None:
    app, requests = chat_app("译文")
    client = await aiohttp_client(app)
    translator = OpenAICompatTranslator(base_url=str(client.make_url("/v1")))

    assert await asyncio.to_thread(translator.translate, "   ", "en") == ""
    assert requests == []


async def test_openai_compat_translation_reports_http_errors(aiohttp_client) -> None:
    app, _ = chat_app("", status=500)
    client = await aiohttp_client(app)
    translator = OpenAICompatTranslator(base_url=str(client.make_url("/v1")))

    with pytest.raises(RuntimeError, match="HTTP 500"):
        await asyncio.to_thread(translator.translate, "Hello", "en")


async def test_openai_compat_transcription(aiohttp_client) -> None:
    payload = {
        "text": "Good evening.",
        "language": "en",
        "words": [
            {"word": "Good", "start": 0.0, "end": 0.4},
            {"word": " evening.", "start": 0.4, "end": 1.1},
        ],
    }
    app, requests = transcription_app(payload)
    client = await aiohttp_client(app)
    asr = OpenAICompatASR(base_url=str(client.make_url("/v1")), model="whisper-1")

    result = await asyncio.to_thread(asr.transcribe, np.zeros(16000, dtype=np.float32), "en")

    assert result.text == "Good evening."
    assert result.language == "en"
    assert [(word.text, word.start, word.end) for word in result.words] == [
        ("Good", 0.0, 0.4),
        (" evening.", 0.4, 1.1),
    ]
    assert requests[0]["model"] == "whisper-1"
    assert requests[0]["language"] == "en"
    assert requests[0]["audio"][:4] == b"RIFF"  # PCM is uploaded as a WAV container


async def test_openai_compat_transcription_maps_other_languages_to_english(aiohttp_client) -> None:
    app, _ = transcription_app({"text": "Bonjour.", "language": "fr"})
    client = await aiohttp_client(app)
    asr = OpenAICompatASR(base_url=str(client.make_url("/v1")))

    result = await asyncio.to_thread(asr.transcribe, np.zeros(8000, dtype=np.float32))

    assert result.language == "en"
    assert result.detected_language == "fr"


def test_factories_build_the_openai_compatible_providers(tmp_path) -> None:
    asr = create_asr(AsrConfig(provider="openai_compat", base_url="http://x/v1", model="whisper-1"), tmp_path)
    mt = create_mt(MtConfig(provider="openai_compat", base_url="http://x/v1", model="m"), tmp_path)

    assert asr.name == "openai_compat"
    assert asr.info()["model"] == "whisper-1"
    assert mt.name == "openai_compat"
    assert mt.info()["model"] == "m"


def test_factories_reject_unknown_providers(tmp_path) -> None:
    with pytest.raises(ValueError, match="Unknown ASR provider"):
        create_asr(AsrConfig(provider="nope"), tmp_path)
    with pytest.raises(ValueError, match="Unknown MT provider"):
        create_mt(MtConfig(provider="nope"), tmp_path)
