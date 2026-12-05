"""Streaming voice activity detection.

Uses the Silero VAD ONNX model bundled with faster-whisper. Audio is fed in
arbitrary chunk sizes; the detector keeps its recurrent state between calls so
the result is identical to running the model over one long buffer.
"""

from __future__ import annotations

import numpy as np

from .audio import SAMPLE_RATE

WINDOW = 512  # samples per VAD window (32 ms at 16 kHz)
CONTEXT = 64  # samples of preceding audio prepended to every window


class StreamingVad:
    """Per-window speech probabilities for a continuous audio stream."""

    def __init__(self) -> None:
        from faster_whisper.vad import get_vad_model

        self._session = get_vad_model().session
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._tail = np.zeros(CONTEXT, dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)
        self._consumed = 0

    def process(self, audio: np.ndarray) -> tuple[np.ndarray, int]:
        """Feed audio and return ``(probabilities, first_window_sample_index)``.

        ``probabilities`` has one entry per complete 512-sample window contained
        in this chunk (possibly none); ``first_window_sample_index`` is the
        stream position of the first of those windows.
        """
        buf = np.concatenate([self._pending, audio]) if self._pending.size else audio
        n_windows = buf.size // WINDOW
        if n_windows == 0:
            self._pending = buf
            return np.empty(0, dtype=np.float32), self._consumed

        windows = buf[: n_windows * WINDOW].reshape(n_windows, WINDOW)
        context = np.empty((n_windows, CONTEXT), dtype=np.float32)
        context[0] = self._tail
        if n_windows > 1:
            context[1:] = windows[:-1, -CONTEXT:]
        batch = np.concatenate([context, windows], axis=1)

        output, self._h, self._c = self._session.run(
            None, {"input": batch, "h": self._h, "c": self._c}
        )
        self._tail = windows[-1, -CONTEXT:].copy()
        self._pending = buf[n_windows * WINDOW :].copy()
        first = self._consumed
        self._consumed += n_windows * WINDOW
        return np.asarray(output, dtype=np.float32).reshape(-1), first


class SpeechSegmenter:
    """Turns speech probabilities into ``("start" | "end", sample_index)`` events.

    Hysteresis: a window starts speech above ``threshold`` and keeps it until
    the probability drops below ``threshold - 0.15`` for ``min_silence`` seconds.
    Bursts shorter than ``min_speech`` never open a segment.
    """

    def __init__(
        self,
        threshold: float = 0.5,
        min_silence: float = 0.55,
        min_speech: float = 0.2,
    ) -> None:
        self.threshold = threshold
        self.neg_threshold = max(threshold - 0.15, 0.01)
        self.min_silence_samples = int(min_silence * SAMPLE_RATE)
        self.min_speech_samples = int(min_speech * SAMPLE_RATE)
        self.triggered = False
        self.start = 0
        self.last_speech = 0
        self._candidate: int | None = None
        self._silence_start: int | None = None

    def update(self, probs: np.ndarray, first_sample: int) -> list[tuple[str, int]]:
        events: list[tuple[str, int]] = []
        for i, prob in enumerate(probs):
            pos = first_sample + i * WINDOW
            end = pos + WINDOW
            if self.triggered:
                if prob >= self.neg_threshold:
                    self.last_speech = end
                    self._silence_start = None
                    continue
                if self._silence_start is None:
                    self._silence_start = pos
                if pos - self._silence_start >= self.min_silence_samples:
                    events.append(("end", self.last_speech))
                    self.triggered = False
                    self._candidate = None
                    self._silence_start = None
            else:
                if prob >= self.threshold:
                    if self._candidate is None:
                        self._candidate = pos
                    if end - self._candidate >= self.min_speech_samples:
                        self.triggered = True
                        self.start = self._candidate
                        self.last_speech = end
                        self._silence_start = None
                        events.append(("start", self.start))
                else:
                    self._candidate = None
        return events
