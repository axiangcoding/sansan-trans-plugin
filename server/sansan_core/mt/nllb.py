"""Local translation with NLLB-200 (CTranslate2 + SentencePiece).

The model translates directly from English or Russian into Simplified Chinese
and runs in real time on a CPU, so it is the default.
"""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Any

from .base import MTProvider

log = logging.getLogger(__name__)

# NLLB language codes (FLORES-200)
LANG_CODES = {"en": "eng_Latn", "ru": "rus_Cyrl", "zh": "zho_Hans"}

_ASCII_TO_ZH = {",": "，", ".": "。", "?": "？", "!": "！", ":": "：", ";": "；", "(": "（", ")": "）"}
_PROTECTED_DOT = re.compile(r"(?<=\d)\.(?=\d)|(?<=[A-Za-z])\.(?=[A-Za-z])")
_ELLIPSIS = re.compile(r"\.{3,}")


def normalize_chinese_punctuation(text: str) -> str:
    """NLLB emits ASCII punctuation; subtitles read better with full-width marks."""
    text = _PROTECTED_DOT.sub("\x00", text)
    text = _ELLIPSIS.sub("……", text)
    text = "".join(_ASCII_TO_ZH.get(ch, ch) for ch in text)
    return text.replace("\x00", ".").strip()


class NllbTranslator(MTProvider):
    name = "nllb"
    supports_partial = True

    def __init__(
        self,
        models_dir: Path,
        model: str = "nllb-200-distilled-600M",
        device: str = "cpu",
        beam_size: int = 2,
        cpu_threads: int = 0,
    ) -> None:
        self.models_dir = Path(models_dir)
        self.model = model
        self.device = device
        self.beam_size = beam_size
        self.cpu_threads = cpu_threads
        self._translator: Any = None
        self._sp: Any = None
        self._lock = threading.Lock()
        self._resolved: dict[str, str] = {}

    def load(self) -> None:
        with self._lock:
            if self._translator is not None:
                return
            import ctranslate2
            import sentencepiece as spm

            from .. import models
            from ..asr.faster_whisper import default_cpu_threads

            path = models.ensure_mt_model(self.models_dir, self.model)
            compute = "float16" if self.device == "cuda" else "int8"
            try:
                self._translator = ctranslate2.Translator(
                    str(path),
                    device=self.device,
                    compute_type=compute,
                    intra_threads=self.cpu_threads or default_cpu_threads(),
                )
            except Exception as exc:  # noqa: BLE001
                if self.device != "cuda":
                    raise
                log.warning("CUDA is not usable for translation (%s); falling back to CPU.", exc)
                self.device = "cpu"
                compute = "int8"
                self._translator = ctranslate2.Translator(
                    str(path), device="cpu", compute_type=compute,
                    intra_threads=self.cpu_threads or default_cpu_threads(),
                )
            self._sp = spm.SentencePieceProcessor(model_file=str(path / "sentencepiece.bpe.model"))
            self._resolved = {"model": self.model, "device": self.device, "compute_type": compute}
            log.info("MT ready: NLLB %s on %s (%s)", self.model, self.device, compute)

    def info(self) -> dict[str, Any]:
        return {"provider": self.name, **self._resolved}

    def translate(self, text: str, source_lang: str, target_lang: str = "zh") -> str:
        return self.translate_batch([text], source_lang, target_lang)[0]

    def translate_batch(self, texts: list[str], source_lang: str, target_lang: str = "zh") -> list[str]:
        if source_lang not in LANG_CODES or target_lang not in LANG_CODES:
            raise ValueError(f"Unsupported language pair {source_lang}->{target_lang}")
        texts = [text.strip() for text in texts]
        if not any(texts):
            return ["" for _ in texts]
        self.load()
        src, tgt = LANG_CODES[source_lang], LANG_CODES[target_lang]
        with self._lock:
            batch = [[src] + self._sp.encode(text, out_type=str) + ["</s>"] for text in texts if text]
            results = self._translator.translate_batch(
                batch,
                target_prefix=[[tgt] for _ in batch],
                beam_size=self.beam_size,
                repetition_penalty=1.1,
            )
            decoded = []
            for result in results:
                tokens = result.hypotheses[0]
                if tokens[:1] == [tgt]:
                    tokens = tokens[1:]
                decoded.append(normalize_chinese_punctuation(self._sp.decode(tokens)))
        # Map the results back onto the original list (empty inputs were skipped).
        merged: list[str] = []
        for text in texts:
            merged.append(decoded.pop(0) if text else "")
        return merged
