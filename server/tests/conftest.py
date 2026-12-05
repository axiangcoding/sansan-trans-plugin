"""Shared test fixtures: fake providers and sample audio."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import pytest

from sansan_core.asr.base import ASRProvider, Transcript, Word
from sansan_core.audio import SAMPLE_RATE, float32_to_pcm16, load_audio
from sansan_core.mt.base import MTProvider

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLES = REPO_ROOT / "tools" / "samples"


def speech_only(audio: np.ndarray) -> np.ndarray:
    """Drop the pauses so the result is one long continuous speech run."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    chunks = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=0))
    if not chunks:
        return audio
    return np.concatenate([audio[chunk["start"] : chunk["end"]] for chunk in chunks])


class FakeASR(ASRProvider):
    """Returns scripted transcripts; the last script entry repeats."""

    name = "fake-asr"

    def __init__(self, script: list[Transcript | Callable[[float], Transcript]]) -> None:
        self.script = script
        self.calls: list[int] = []

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> Transcript:
        self.calls.append(audio.size)
        item = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if callable(item):
            return item(audio.size / SAMPLE_RATE)
        return item


class FakeMT(MTProvider):
    name = "fake-mt"
    supports_partial = True

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def translate(self, text: str, source_lang: str, target_lang: str = "zh") -> str:
        self.calls.append((text, source_lang))
        return f"译:{text}"

    def translate_batch(self, texts: list[str], source_lang: str, target_lang: str = "zh") -> list[str]:
        return [self.translate(text, source_lang, target_lang) for text in texts]


def words_from(text: str, duration: float) -> list[Word]:
    """Spread the words of ``text`` evenly over ``duration`` seconds."""
    tokens = text.split()
    if not tokens:
        return []
    step = duration / len(tokens)
    return [Word(token if i == 0 else f" {token}", i * step, (i + 1) * step) for i, token in enumerate(tokens)]


@pytest.fixture(scope="session")
def sample_en() -> np.ndarray:
    path = SAMPLES / "sample_en.flac"
    if not path.is_file():
        pytest.skip("run tools/make_samples.py first")
    return load_audio(path)


@pytest.fixture(scope="session")
def continuous_speech(sample_en: np.ndarray) -> np.ndarray:
    return speech_only(sample_en)


@pytest.fixture(scope="session")
def speech_pcm(sample_en: np.ndarray) -> bytes:
    """The first sentence of the English sample, without the start of the second one."""
    return float32_to_pcm16(sample_en[: int(2.6 * SAMPLE_RATE)])


@pytest.fixture
async def aiohttp_client():
    """Minimal stand-in for the pytest-aiohttp fixture."""
    from aiohttp.test_utils import TestClient, TestServer

    clients: list[TestClient] = []

    async def factory(app):
        client = TestClient(TestServer(app))
        await client.start_server()
        clients.append(client)
        return client

    yield factory
    for client in clients:
        await client.close()
