"""Local LLM translation with a Qwen chat model running on CTranslate2.

Small NMT models translate live speech literally; a 4B-class instruct model
keeps the tone and the slang, which is what subtitles need. The model is the
Apache-2.0 Qwen3-4B-Instruct-2507 in an int8 CTranslate2 conversion, so it
shares the runtime (and the CUDA libraries) with faster-whisper.

If the model cannot be loaded on the GPU, the provider falls back to NLLB on
the CPU rather than failing the session.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from .base import LANGUAGE_NAMES, MTProvider

log = logging.getLogger(__name__)

DEFAULT_MODEL = "qwen3-4b-instruct-2507-ct2-int8"
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_QUOTES = "\"'“”‘’「」"

# ChatML, the template used by the Qwen2.5 and Qwen3 instruct models.
_PROMPT = "<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n<|im_start|>assistant\n"


def clean_completion(text: str) -> str:
    """Keep the translation only: drop thinking blocks, extra lines and quotes."""
    text = _THINK_BLOCK.sub("", text).strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    result = lines[0] if lines else ""
    if len(result) >= 2 and result[0] in _QUOTES and result[-1] in _QUOTES:
        result = result[1:-1].strip()
    return result


class Ct2LlmTranslator(MTProvider):
    name = "ct2-llm"
    # Drafts are translated only while a translation stays below this, so a
    # slow GPU never delays the final subtitles.
    PARTIAL_BUDGET_SECONDS = 0.6

    def __init__(
        self,
        models_dir: Path,
        model: str = DEFAULT_MODEL,
        device: str = "cuda",
        compute_type: str = "auto",
        cpu_threads: int = 0,
        prompt: str = "",
        max_new_tokens: int = 160,
    ) -> None:
        self.models_dir = Path(models_dir)
        self.model = model
        self.device = device
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads
        self.prompt = prompt
        self.max_new_tokens = max_new_tokens
        self._generator: Any = None
        self._tokenizer: Any = None
        self._fallback: MTProvider | None = None
        self._lock = threading.Lock()
        self._resolved: dict[str, str] = {}
        self._last_seconds: float | None = None

    @property
    def supports_partial(self) -> bool:
        """True once a translation proved fast enough to keep up with speech."""
        if self._fallback is not None:
            return self._fallback.supports_partial
        return self._last_seconds is not None and self._last_seconds < self.PARTIAL_BUDGET_SECONDS

    def load(self) -> None:
        with self._lock:
            if self._generator is not None or self._fallback is not None:
                return
            try:
                self._load_llm()
            except Exception as exc:  # noqa: BLE001 - a missing GPU must not break translation
                log.warning("LLM translation unavailable (%s); falling back to NLLB on CPU.", exc)
                from .nllb import NllbTranslator

                self._fallback = NllbTranslator(self.models_dir)
                self._fallback.load()

    def _load_llm(self) -> None:
        import ctranslate2
        import tokenizers

        from .. import models
        from ..asr.faster_whisper import default_cpu_threads

        path = models.ensure_mt_model(self.models_dir, self.model)
        compute = self.compute_type if self.compute_type != "auto" else "int8"
        self._generator = ctranslate2.Generator(
            str(path),
            device=self.device,
            compute_type=compute,
            intra_threads=self.cpu_threads or default_cpu_threads(),
        )
        self._tokenizer = tokenizers.Tokenizer.from_file(str(path / "tokenizer.json"))
        self._resolved = {"model": self.model, "device": self.device, "compute_type": compute}
        log.info("MT ready: LLM %s on %s (%s)", self.model, self.device, compute)

    def info(self) -> dict[str, Any]:
        if self._fallback is not None:
            return {**self._fallback.info(), "fallback_from": self.name}
        return {"provider": self.name, **self._resolved}

    def translate(self, text: str, source_lang: str, target_lang: str = "zh") -> str:
        return self.translate_batch([text], source_lang, target_lang)[0]

    def translate_batch(self, texts: list[str], source_lang: str, target_lang: str = "zh") -> list[str]:
        self.load()
        if self._fallback is not None:
            return self._fallback.translate_batch(texts, source_lang, target_lang)
        system = self.prompt.format(
            src_name=LANGUAGE_NAMES.get(source_lang, source_lang),
            tgt_name=LANGUAGE_NAMES.get(target_lang, target_lang),
        )
        prompts = [_PROMPT.format(system=system, user=text.strip()) for text in texts]
        with self._lock:
            # The generator takes tokens as strings and looks them up in its vocabulary.
            batches = [
                [self._tokenizer.id_to_token(i) for i in self._tokenizer.encode(p, add_special_tokens=False).ids]
                for p in prompts
            ]
            longest = max(len(batch) for batch in batches)
            started = time.perf_counter()
            results = self._generator.generate_batch(
                batches,
                max_length=longest + self.max_new_tokens,
                sampling_topk=1,
                sampling_temperature=1.0,
                repetition_penalty=1.05,
                include_prompt_in_result=False,
            )
            self._last_seconds = time.perf_counter() - started
            return [clean_completion(self._tokenizer.decode(r.sequences_ids[0], skip_special_tokens=True)) for r in results]
