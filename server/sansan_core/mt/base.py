"""Translation provider interface.

A provider translates one utterance from ``source_lang`` to ``target_lang``
(both Whisper-style codes: ``en``, ``ru``, ``zh``). To add a backend, subclass
:class:`MTProvider`, implement :meth:`load` and :meth:`translate`, and register
it in ``mt/__init__.py``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

LANGUAGE_NAMES = {"en": "英语", "ru": "俄语", "zh": "中文"}


class MTProvider(ABC):
    name: str = "mt"

    @property
    def supports_partial(self) -> bool:
        """Whether the provider is fast enough to translate unfinished (partial) text.

        Subclasses may override this with a constant (``supports_partial = True``)
        or with a property that depends on the measured speed.
        """
        return False

    def load(self) -> None:
        """Prepare the model (download / warm up). Must be safe to call twice."""

    @abstractmethod
    def translate(self, text: str, source_lang: str, target_lang: str = "zh") -> str:
        """Return the translation, or ``""`` for empty input."""

    def translate_batch(self, texts: list[str], source_lang: str, target_lang: str = "zh") -> list[str]:
        """Translate several sentences; override when the backend has a real batch API."""
        return [self.translate(text, source_lang, target_lang) for text in texts]

    def info(self) -> dict[str, Any]:
        return {"provider": self.name}

    def close(self) -> None:
        """Release resources (optional)."""
