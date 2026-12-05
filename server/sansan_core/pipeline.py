"""Streaming session: live audio in, subtitle events out.

The session is a small state machine driven by the audio that arrives:

1. Silero VAD finds where speech starts and stops; every speech run becomes a
   "turn" in a queue, so nothing is lost while a model call is in flight.
2. While the current turn is open, the audio collected so far is transcribed
   every ``partial_interval`` seconds and published as a *partial* subtitle.
3. When the speaker pauses (``min_silence``) the turn is transcribed one last
   time, and every sentence in it is translated and published as a *final*
   subtitle.
4. A turn longer than ``max_segment`` is split at a sentence or word boundary
   so that no subtitle stays on screen for too long.

All state lives on the event loop thread; blocking model calls run in worker
threads via ``asyncio.to_thread``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from .asr.base import ASRProvider, Transcript, Word
from .audio import SAMPLE_RATE, pcm16_to_float32
from .config import StreamConfig
from .mt.base import MTProvider
from .vad import SpeechSegmenter, StreamingVad

log = logging.getLogger(__name__)

Event = dict[str, Any]
Emit = Callable[[Event], None]

# Whisper tends to invent these on music, noise or very short clips.
_HALLUCINATION_PHRASES = (
    "thank you",
    "thanks for watching",
    "thank you for watching",
    "you",
    "bye",
    "okay",
    "so",
    "music",
    "applause",
    "silence",
    "subtitles by the amara org community",
    "amara org",
    "субтитры",
    "субтитры делал",
    "спасибо за просмотр",
    "спасибо",
    "продолжение следует",
    "до свидания",
    "до новых встреч",
    "字幕by索兰娅",
    "字幕制作",
    "请不吝点赞订阅",
    "谢谢观看",
    "谢谢大家观看",
)
_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)
_HALLUCINATIONS = {_NON_WORD.sub("", phrase).lower() for phrase in _HALLUCINATION_PHRASES}
_SENTENCE_END = ".?!。？！…"
_ABBREVIATIONS = {
    "mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "vs.", "etc.", "e.g.", "i.e.", "u.s.", "u.k.",
    "г.", "т.д.", "т.е.", "т.п.", "др.", "им.",  # noqa: RUF001 - Cyrillic abbreviations
}
_TEXT_SENTENCE = re.compile(r"[^.?!。？！…]+[.?!。？！…]*")


def is_hallucination(text: str) -> bool:
    return _NON_WORD.sub("", text).lower() in _HALLUCINATIONS


@dataclass
class Sentence:
    text: str
    start: float  # seconds from the beginning of the turn
    end: float


def _ends_sentence(word_text: str) -> bool:
    stripped = word_text.strip()
    return bool(stripped) and stripped[-1] in _SENTENCE_END and stripped.lower() not in _ABBREVIATIONS


def split_sentences(words: list[Word]) -> list[Sentence]:
    """Group ASR words into sentences using the punctuation Whisper produced."""
    sentences: list[Sentence] = []
    current: list[str] = []
    start = 0.0
    for word in words:
        if not current:
            start = word.start
        current.append(word.text)
        if _ends_sentence(word.text):
            sentences.append(Sentence("".join(current).strip(), start, word.end))
            current = []
    if current:
        sentences.append(Sentence("".join(current).strip(), start, words[-1].end))
    return [s for s in sentences if s.text]


def split_text_sentences(text: str) -> list[str]:
    """Fallback for providers that return no word timestamps."""
    return [part.strip() for part in _TEXT_SENTENCE.findall(text) if part.strip()]


def join_translations(parts: list[str]) -> str:
    """Join per-sentence translations; no space after Chinese sentence marks."""
    joined = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if joined and joined[-1] not in "。？！…":
            joined += " "
        joined += part
    return joined


def choose_cut(words: list[Word], segment_seconds: float, min_tail: float = 1.5) -> float | None:
    """Where to split an over-long turn: a sentence end if possible, else a word start.

    Returns a time in seconds from the turn start, or ``None`` when the turn
    cannot be split safely.
    """
    if len(words) < 2:
        return None
    limit = segment_seconds - min_tail
    sentence_cut: float | None = None
    for word in words:
        stripped = word.text.rstrip()
        if word.end <= limit and word.end >= 0.35 * segment_seconds and stripped[-1:] in _SENTENCE_END:
            sentence_cut = word.end
    if sentence_cut is not None:
        return sentence_cut
    for word in reversed(words):
        if word.start <= limit and word.start >= 0.5 * segment_seconds:
            return word.start
    return None


class StreamingSession:
    def __init__(
        self,
        asr: ASRProvider,
        mt: MTProvider,
        stream: StreamConfig,
        source_lang: str = "auto",
        target_lang: str = "zh",
        emit: Emit | None = None,
    ) -> None:
        self.asr = asr
        self.mt = mt
        self.cfg = stream
        self.source_lang = source_lang if source_lang in ("en", "ru") else "auto"
        self.target_lang = target_lang
        self._emit = emit or (lambda _event: None)

        self._vad = StreamingVad()
        self._segmenter = SpeechSegmenter(
            threshold=stream.vad_threshold,
            min_silence=stream.min_silence,
            min_speech=stream.min_speech,
        )
        self._pad = int(stream.speech_pad * SAMPLE_RATE)
        self._max_segment = int(stream.max_segment * SAMPLE_RATE)
        self._min_partial = int(0.7 * SAMPLE_RATE)
        self._min_final = int(0.3 * SAMPLE_RATE)

        self._chunks: list[np.ndarray] = []
        self._buf_start = 0  # stream position of _chunks[0][0]
        self._total = 0  # samples received so far
        # Speech runs waiting to be processed; each is {"id", "start", "end"}.
        self._turns: deque[dict[str, int | None]] = deque()
        self._next_id = 1
        self._speech = False

        self._interval = stream.partial_interval
        self._last_asr_at = 0.0
        self._last_partial_text = ""
        self._last_partial_mt_at = 0.0
        self._warned_language = False

        self._wakeup = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._closed = False

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="sansan-session")

    async def stop(self) -> None:
        self._closed = True
        self._wakeup.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._task.cancel()

    def flush(self) -> None:
        """Close the current speech run at the end of the received audio (end of stream)."""
        if self._turns and self._turns[-1]["end"] is None:
            self._turns[-1]["end"] = self._total
        self._set_speech(False)
        self._wakeup.set()

    @property
    def idle(self) -> bool:
        """True when no speech is waiting to be processed."""
        return not self._turns

    async def wait_idle(self, timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while not self.idle and time.monotonic() < deadline:
            await asyncio.sleep(0.02)

    # ---------------------------------------------------------------- input

    def feed(self, pcm: bytes) -> None:
        """Add PCM16LE mono 16 kHz audio to the stream."""
        audio = pcm16_to_float32(pcm)
        if audio.size == 0 or self._closed:
            return
        self._chunks.append(audio)
        probs, first = self._vad.process(audio)
        for kind, pos in self._segmenter.update(probs, first):
            if kind == "start":
                self._turns.append(
                    {"id": self._next_id, "start": max(self._buf_start, pos - self._pad), "end": None}
                )
                self._next_id += 1
                self._set_speech(True)
            else:
                if self._turns and self._turns[-1]["end"] is None:
                    self._turns[-1]["end"] = pos + self._pad
                self._set_speech(False)
        self._total += audio.size
        self._wakeup.set()

    def _set_speech(self, speech: bool) -> None:
        if speech != self._speech:
            self._speech = speech
            self._emit({"type": "state", "speech": speech})

    # --------------------------------------------------------------- worker

    async def _run(self) -> None:
        while not self._closed:
            await self._wakeup.wait()
            self._wakeup.clear()
            try:
                while not self._closed and self._should_process():
                    await self._process_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the session alive
                log.exception("session processing failed")
                self._emit({"type": "error", "code": "pipeline", "message": str(exc)})
                self._turns.clear()
            finally:
                self._trim()

    def _should_process(self) -> bool:
        if not self._turns:
            return False
        if self._turns[0]["end"] is not None:
            return True
        if self._total - (self._turns[0]["start"] or 0) < self._min_partial:
            return False
        return time.monotonic() - self._last_asr_at >= self._interval

    async def _process_once(self) -> None:
        turn = self._turns[0]
        start = turn["start"] or 0
        final = turn["end"] is not None
        end = min(turn["end"], self._total) if final else self._total
        if end - start < self._min_final:
            if final:
                self._turns.popleft()
            return
        audio = self._slice(start, end)

        self._last_asr_at = time.monotonic()
        t0 = time.perf_counter()
        result = await asyncio.to_thread(self.asr.transcribe, audio, self._asr_language())
        asr_seconds = time.perf_counter() - t0
        # On slow devices, let the next partial wait for the model instead of queueing up.
        self._interval = max(self.cfg.partial_interval, 1.25 * asr_seconds)

        text = result.text.strip()
        if not text or is_hallucination(text):
            if final:
                self._turns.popleft()
            return

        if result.words:
            sentences = split_sentences(result.words)
        else:
            sentences = [Sentence(part, 0.0, (end - start) / SAMPLE_RATE) for part in split_text_sentences(text)]
        if not sentences:
            if final:
                self._turns.popleft()
            return

        if final:
            await self._emit_finals(turn, sentences, result, asr_seconds)
            self._turns.popleft()
            return

        segment_seconds = (end - start) / SAMPLE_RATE
        if end - start >= self._max_segment:
            await self._split_turn(turn, sentences, result, start, end, asr_seconds)
            return

        await self._emit_partial(turn["id"] or 0, text, sentences, result, start, end, asr_seconds)

    async def _split_turn(
        self,
        turn: dict[str, int | None],
        sentences: list[Sentence],
        result: Transcript,
        start: int,
        end: int,
        asr_seconds: float,
    ) -> None:
        """Commit the beginning of an over-long turn and keep the rest for the next one."""
        segment_seconds = (end - start) / SAMPLE_RATE
        if result.words:
            cut = choose_cut(result.words, segment_seconds)
        else:
            cut = sentences[-2].end if len(sentences) > 1 else None

        head: list[Sentence] = []
        if cut is not None:
            head = [s for s in sentences if s.end <= cut + 1e-3]
            if not head and result.words:
                fragment = "".join(w.text for w in result.words if w.end <= cut + 1e-3).strip()
                if fragment:
                    head = [Sentence(fragment, 0.0, cut)]
        if head:
            await self._emit_finals(turn, head, result, asr_seconds)
            turn["start"] = start + int(cut * SAMPLE_RATE)  # type: ignore[operator]
        else:
            await self._emit_finals(turn, sentences, result, asr_seconds)
            turn["start"] = end  # speech is ongoing: continue with a fresh turn here
        turn["id"] = self._next_id
        self._next_id += 1
        self._last_partial_text = ""

    # -------------------------------------------------------------- emitting

    def _asr_language(self) -> str | None:
        return None if self.source_lang == "auto" else self.source_lang

    def _source_language(self, result: Transcript) -> str:
        if result.language not in ("en", "ru"):
            return "en"
        if (
            self.source_lang == "auto"
            and not self._warned_language
            and result.detected_language
            and result.detected_language not in ("en", "ru")
        ):
            self._warned_language = True
            self._emit(
                {
                    "type": "info",
                    "code": "unsupported_language",
                    "message": f"Detected '{result.detected_language}' speech; only English and Russian are supported.",
                }
            )
        return result.language

    async def _translate(self, texts: list[str], lang: str) -> list[str]:
        try:
            return await asyncio.to_thread(self.mt.translate_batch, texts, lang, self.target_lang)
        except Exception as exc:  # noqa: BLE001 - show the source text instead of nothing
            log.warning("translation failed: %s", exc)
            self._emit({"type": "error", "code": "mt", "message": str(exc)})
            return ["" for _ in texts]

    async def _emit_finals(
        self,
        turn: dict[str, int | None],
        sentences: list[Sentence],
        result: Transcript,
        asr_seconds: float,
    ) -> None:
        """Translate and publish every sentence as its own final subtitle."""
        lang = self._source_language(result)
        t0 = time.perf_counter()
        translations = await self._translate([s.text for s in sentences], lang)
        mt_ms = int((time.perf_counter() - t0) * 1000)
        asr_ms = int(asr_seconds * 1000)
        base = turn["id"] or self._next_id
        offset = (turn["start"] or 0) / SAMPLE_RATE
        for index, (sentence, translation) in enumerate(zip(sentences, translations)):
            self._emit(
                {
                    "type": "subtitle",
                    "id": base + index,
                    "status": "final",
                    "text": sentence.text,
                    "translation": translation,
                    "source_lang": lang,
                    "start": round(offset + sentence.start, 3),
                    "end": round(offset + sentence.end, 3),
                    "latency_ms": {"asr": asr_ms, "mt": mt_ms},
                }
            )
        self._next_id = max(self._next_id, base + len(sentences))

    async def _emit_partial(
        self,
        seg_id: int,
        text: str,
        sentences: list[Sentence],
        result: Transcript,
        start: int,
        end: int,
        asr_seconds: float,
    ) -> None:
        lang = self._source_language(result)
        translation: str | None = None
        mt_ms = 0
        mode = self.cfg.translate_partials
        want = mode == "always" or (mode == "auto" and self.mt.supports_partial)
        now = time.monotonic()
        if (
            want
            and text != self._last_partial_text
            and now - self._last_partial_mt_at >= self.cfg.partial_translate_interval
        ):
            self._last_partial_mt_at = now
            # A one- or two-word fragment translates to noise; leave it out until it grows.
            fragments = [s.text for s in sentences]
            if len(fragments[-1].split()) < 3:
                fragments = fragments[:-1]
            if fragments:
                t0 = time.perf_counter()
                translation = join_translations(await self._translate(fragments, lang))
                mt_ms = int((time.perf_counter() - t0) * 1000)
        self._last_partial_text = text
        self._emit(
            {
                "type": "subtitle",
                "id": seg_id,
                "status": "partial",
                "text": text,
                "translation": translation,
                "source_lang": lang,
                "start": round(start / SAMPLE_RATE, 3),
                "end": round(end / SAMPLE_RATE, 3),
                "latency_ms": {"asr": int(asr_seconds * 1000), "mt": mt_ms},
            }
        )

    # --------------------------------------------------------------- buffer

    def _slice(self, start: int, end: int) -> np.ndarray:
        offset = start - self._buf_start
        length = end - start
        if length <= 0:
            return np.zeros(0, dtype=np.float32)
        if len(self._chunks) == 1:
            chunk = self._chunks[0]
            return chunk[offset : offset + length].copy()
        parts: list[np.ndarray] = []
        pos = 0
        for chunk in self._chunks:
            if pos + chunk.size <= offset:
                pos += chunk.size
                continue
            if pos >= offset + length:
                break
            lo = max(0, offset - pos)
            hi = min(chunk.size, offset + length - pos)
            parts.append(chunk[lo:hi])
            pos += chunk.size
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)

    def _trim(self) -> None:
        """Drop audio that can no longer be needed."""
        anchor = self._turns[0]["start"] if self._turns else self._total
        anchor = anchor or 0
        keep_from = max(self._buf_start, anchor - self._pad - int(0.3 * SAMPLE_RATE))
        target = keep_from - self._buf_start
        if target < SAMPLE_RATE:
            return
        dropped = 0
        while self._chunks and dropped + self._chunks[0].size <= target:
            dropped += self._chunks[0].size
            self._chunks.pop(0)
        self._buf_start += dropped
