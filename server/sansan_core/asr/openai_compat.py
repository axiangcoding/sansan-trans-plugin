"""Remote speech-to-text through an OpenAI-compatible ``/audio/transcriptions`` endpoint.

Works with OpenAI's Whisper API and with self-hosted servers that speak the
same protocol (faster-whisper-server, Speaches, LocalAI, ...).
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import wave
from typing import Any

import numpy as np

from ..audio import SAMPLE_RATE, float32_to_pcm16
from ..http import opener_for
from .base import ASRProvider, Transcript, Word
from .faster_whisper import SUPPORTED_LANGUAGES


def _encode_multipart(fields: dict[str, str], filename: str, payload: bytes) -> tuple[bytes, str]:
    boundary = "----sansan-boundary-7f3c9a"
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
        "Content-Type: audio/wav\r\n\r\n".encode()
    )
    parts.append(payload)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _wav_bytes(audio: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(float32_to_pcm16(audio))
    return buffer.getvalue()


class OpenAICompatASR(ASRProvider):
    name = "openai_compat"

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        model: str = "whisper-1",
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = "whisper-1" if model in ("", "auto") else model
        self.timeout = timeout

    def info(self) -> dict[str, Any]:
        return {"provider": self.name, "model": self.model, "base_url": self.base_url}

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> Transcript:
        duration = audio.size / SAMPLE_RATE
        fields = {"model": self.model, "response_format": "verbose_json"}
        if language:
            fields["language"] = language
        body, content_type = _encode_multipart(fields, "audio.wav", _wav_bytes(audio))
        headers = {"Content-Type": content_type}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/audio/transcriptions", data=body, headers=headers, method="POST"
        )
        try:
            with opener_for(request.full_url).open(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"ASR endpoint returned HTTP {exc.code}: {detail}") from exc

        text = (data.get("text") or "").strip()
        detected = data.get("language") or language or "en"
        lang = language or (detected if detected in SUPPORTED_LANGUAGES else "en")
        words = [
            Word(w.get("word", ""), float(w.get("start", 0.0)), float(w.get("end", 0.0)))
            for w in data.get("words") or []
        ]
        return Transcript(
            text=text,
            words=words,
            language=lang,
            language_probs={lang: 1.0},
            detected_language=detected,
            duration=duration,
        )
