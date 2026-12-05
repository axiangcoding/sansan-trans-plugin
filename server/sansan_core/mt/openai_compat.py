"""Translation through an OpenAI-compatible ``/chat/completions`` endpoint.

This single provider covers both local LLM servers (Ollama, LM Studio,
llama.cpp, vLLM) and cloud APIs (OpenAI, DeepSeek, Qwen, ...), which usually
translate live speech far more naturally than a small NMT model.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

from ..http import opener_for
from .base import LANGUAGE_NAMES, MTProvider

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_QUOTES = "\"'“”‘’「」"


class OpenAICompatTranslator(MTProvider):
    name = "openai_compat"
    supports_partial = False

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        model: str = "qwen3:8b",
        timeout: float = 20.0,
        prompt: str = "",
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.prompt = prompt
        self.extra_body = dict(extra_body or {})

    def info(self) -> dict[str, Any]:
        return {"provider": self.name, "model": self.model, "base_url": self.base_url}

    def translate(self, text: str, source_lang: str, target_lang: str = "zh") -> str:
        text = text.strip()
        if not text:
            return ""
        system = self.prompt.format(
            src_name=LANGUAGE_NAMES.get(source_lang, source_lang),
            tgt_name=LANGUAGE_NAMES.get(target_lang, target_lang),
        )
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": text},
            ],
            "temperature": 0.2,
            "max_tokens": max(96, len(text) * 4),
            "stream": False,
        }
        body.update(self.extra_body)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with opener_for(request.full_url).open(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"translation endpoint returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"translation endpoint {self.base_url} unreachable: {exc.reason}") from exc

        content = data["choices"][0]["message"]["content"] or ""
        content = _THINK_BLOCK.sub("", content).strip()
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        result = lines[0] if lines else ""
        if len(result) >= 2 and result[0] in _QUOTES and result[-1] in _QUOTES:
            result = result[1:-1].strip()
        return result
