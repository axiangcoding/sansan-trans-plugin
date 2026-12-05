"""Speech-to-text provider interface.

A provider turns a mono 16 kHz float32 numpy array into text. To add a new
backend (a cloud API, another local runtime), subclass :class:`ASRProvider`,
implement :meth:`load` and :meth:`transcribe`, and register it in
``asr/__init__.py``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class Word:
    text: str
    start: float  # seconds from the beginning of the transcribed audio
    end: float


@dataclass
class Transcript:
    text: str
    words: list[Word] = field(default_factory=list)
    language: str = "en"  # language the text was decoded as
    language_probs: dict[str, float] = field(default_factory=dict)
    detected_language: str = ""  # top language from detection, when it ran
    duration: float = 0.0


class ASRProvider(ABC):
    name: str = "asr"

    def load(self) -> None:
        """Prepare the model (download / warm up). Must be safe to call twice."""

    @abstractmethod
    def transcribe(self, audio: np.ndarray, language: str | None = None) -> Transcript:
        """Transcribe ``audio`` (mono float32, 16 kHz).

        ``language`` is a Whisper language code such as ``"en"``; ``None`` asks
        the provider to detect it and report the probabilities in the result.
        """

    def info(self) -> dict[str, Any]:
        return {"provider": self.name}

    def close(self) -> None:
        """Release resources (optional)."""
