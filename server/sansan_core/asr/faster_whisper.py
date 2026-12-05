"""Local speech-to-text with faster-whisper (CTranslate2).

The stock ``WhisperModel.transcribe`` runs the 30-second encoder once per
30-second window and once more for the zero padding that follows short clips,
which doubles the cost of the short segments a live stream produces. This
provider drives the same building blocks directly so that every segment costs
exactly one encoder pass, shared by language detection, decoding and word
alignment. If those internals ever change, it falls back to ``transcribe``.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

import numpy as np

from ..audio import SAMPLE_RATE
from .base import ASRProvider, Transcript, Word

log = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = ("en", "ru")
_PREPEND_PUNCT = "\"'“¿([{-"
_APPEND_PUNCT = "\"'.'。,，!！?？:：”)]}、"


def default_cpu_threads() -> int:
    """Physical-core estimate: logical processors halved, capped at 8."""
    logical = os.cpu_count() or 4
    return max(1, min(8, logical // 2))


class FasterWhisperASR(ASRProvider):
    name = "faster-whisper"

    def __init__(
        self,
        models_dir: Path,
        model: str = "auto",
        device: str = "auto",
        compute_type: str = "auto",
        beam_size: int = 1,
        cpu_threads: int = 0,
        initial_prompt: str = "",
    ) -> None:
        self.models_dir = Path(models_dir)
        self.model = model
        self.device = device
        self.compute_type = compute_type
        self.beam_size = beam_size
        self.cpu_threads = cpu_threads or default_cpu_threads()
        self.initial_prompt = initial_prompt
        self._model: Any = None
        self._lock = threading.Lock()
        self._resolved: dict[str, str] = {}
        self._fast_path_ok = True

    # ------------------------------------------------------------------ load

    def load(self) -> None:
        with self._lock:
            if self._model is None:
                self._load_locked()

    def _load_locked(self) -> None:
        from faster_whisper import WhisperModel

        from .. import cuda, models

        device = cuda.resolve_device(self.device)
        name = models.resolve_asr_name(self.model, device)
        compute = self.compute_type if self.compute_type != "auto" else cuda.default_compute_type(device)
        try:
            model = self._create(WhisperModel, models, name, device, compute)
        except Exception as exc:  # noqa: BLE001
            if device != "cuda":
                raise
            log.warning("CUDA is not usable (%s); falling back to CPU.", exc)
            device = "cpu"
            name = models.resolve_asr_name(self.model, device)
            compute = "int8" if self.compute_type == "auto" else self.compute_type
            model = self._create(WhisperModel, models, name, device, compute)
        self._model = model
        self._resolved = {"model": name, "device": device, "compute_type": compute}
        log.info("ASR ready: faster-whisper %s on %s (%s)", name, device, compute)

    def _create(self, cls: Any, models: Any, name: str, device: str, compute: str) -> Any:
        path = models.ensure_asr_model(self.models_dir, name)
        return cls(str(path), device=device, compute_type=compute, cpu_threads=self.cpu_threads)

    def info(self) -> dict[str, Any]:
        return {"provider": self.name, **self._resolved}

    # ------------------------------------------------------------ transcribe

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> Transcript:
        self.load()
        with self._lock:
            return self._transcribe_locked(audio, language)

    def _empty(self, language: str | None, duration: float) -> Transcript:
        return Transcript(text="", language=language or "en", duration=duration)

    def _transcribe_locked(self, audio: np.ndarray, language: str | None) -> Transcript:
        duration = audio.size / SAMPLE_RATE
        if duration < 0.1:
            return self._empty(language, duration)
        if self._fast_path_ok:
            try:
                return self._transcribe_fast(audio, language, duration)
            except (AttributeError, TypeError, KeyError, IndexError) as exc:
                self._fast_path_ok = False
                log.warning("fast transcription path unavailable (%s); using transcribe()", exc)
        return self._transcribe_stock(audio, language, duration)

    def _resolve_language(self, model: Any, encoder_output: Any, language: str | None) -> tuple[str, dict[str, float], str]:
        if language:
            return language, {language: 1.0}, language
        results = model.model.detect_language(encoder_output)[0]
        probs = {token[2:-2]: float(prob) for token, prob in results}
        candidates = {code: probs.get(code, 0.0) for code in SUPPORTED_LANGUAGES}
        best = max(candidates, key=candidates.__getitem__)
        return best, candidates, next(iter(probs), best)

    def _transcribe_fast(self, audio: np.ndarray, language: str | None, duration: float) -> Transcript:
        from faster_whisper.tokenizer import Tokenizer
        from faster_whisper.transcribe import TranscriptionOptions, get_suppressed_tokens

        model = self._model
        features = model.feature_extractor(audio)
        num_frames = min(
            model.feature_extractor.nb_max_frames,
            max(1, int(round(duration * model.frames_per_second))),
        )
        encoder_output = model.encode(features)

        lang, probs, detected = self._resolve_language(model, encoder_output, language)
        tokenizer = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe", language=lang)
        options = TranscriptionOptions(
            beam_size=self.beam_size,
            best_of=1,
            temperatures=[0.0],
            condition_on_previous_text=False,
            initial_prompt=self.initial_prompt or None,
            suppress_tokens=get_suppressed_tokens(tokenizer, [-1]),
            without_timestamps=False,
            max_initial_timestamp=1.0,
            word_timestamps=True,
            prepend_punctuations=_PREPEND_PUNCT,
            append_punctuations=_APPEND_PUNCT,
            clip_timestamps=[0.0, duration],
        )
        previous_tokens = tokenizer.encode(" " + self.initial_prompt.strip()) if self.initial_prompt else []
        prompt = model.get_prompt(tokenizer, previous_tokens, without_timestamps=False, prefix=None, hotwords=None)
        result, avg_logprob, _temperature, compression_ratio = model.generate_with_fallback(
            encoder_output, prompt, tokenizer, options
        )
        tokens = result.sequences_ids[0]

        silent = result.no_speech_prob > options.no_speech_threshold and avg_logprob < options.log_prob_threshold
        text_tokens = [token for token in tokens if token < tokenizer.eot]
        if silent or not text_tokens or compression_ratio > options.compression_ratio_threshold:
            return Transcript(text="", language=lang, language_probs=probs, detected_language=detected, duration=duration)

        segment = {"seek": 0, "start": 0.0, "end": duration, "tokens": tokens}
        model.add_word_timestamps(
            [[segment]],
            tokenizer,
            encoder_output,
            num_frames,
            options.prepend_punctuations,
            options.append_punctuations,
            last_speech_timestamp=0.0,
        )
        words = [Word(w["word"], float(w["start"]), float(w["end"])) for w in segment.get("words", [])]
        text = "".join(w.text for w in words).strip() if words else tokenizer.decode(text_tokens).strip()
        return Transcript(
            text=text,
            words=words,
            language=lang,
            language_probs=probs,
            detected_language=detected,
            duration=duration,
        )

    def _transcribe_stock(self, audio: np.ndarray, language: str | None, duration: float) -> Transcript:
        segments, info = self._model.transcribe(
            audio,
            language=language,
            beam_size=self.beam_size,
            temperature=0.0,
            word_timestamps=True,
            condition_on_previous_text=False,
            initial_prompt=self.initial_prompt or None,
            clip_timestamps=[0.0, duration],
        )
        words: list[Word] = []
        texts: list[str] = []
        for segment in segments:
            texts.append(segment.text)
            for word in segment.words or []:
                words.append(Word(word.word, float(word.start), float(word.end)))
        probs = {code: float(p) for code, p in (info.all_language_probs or []) if code in SUPPORTED_LANGUAGES}
        return Transcript(
            text="".join(texts).strip(),
            words=words,
            language=info.language,
            language_probs=probs or {info.language: float(info.language_probability)},
            detected_language=info.language,
            duration=duration,
        )
