"""Model ownership: one ASR and one MT provider per server, loaded on demand."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from . import __version__
from .asr import ASRProvider, create_asr
from .config import Config
from .mt import MTProvider, create_mt

log = logging.getLogger(__name__)


class Engine:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.asr: ASRProvider = create_asr(config.asr, config.models_dir)
        self.mt: MTProvider = create_mt(config.mt, config.models_dir)
        self.error: str | None = None
        self.loading = False
        self._loaded = False
        self._lock = asyncio.Lock()
        self._asr_variants: dict[str, ASRProvider] = {}

    @property
    def ready(self) -> bool:
        return self._loaded and self.error is None

    async def ensure_loaded(self) -> None:
        """Load both models (blocking work runs in a thread). Idempotent."""
        async with self._lock:
            if self._loaded:
                return
            self.loading = True
            try:
                await asyncio.to_thread(self._load_sync)
                self.error = None
            except Exception as exc:  # noqa: BLE001 - reported through /health
                self.error = str(exc)
                log.error("Model loading failed: %s", exc)
                raise
            finally:
                self.loading = False

    def _load_sync(self) -> None:
        self.asr.load()
        self.mt.load()
        self._loaded = True

    async def get_asr(self, model: str | None = None) -> ASRProvider:
        """Return the default ASR provider, or a variant for another model size."""
        if not model or model == self.config.asr.model:
            return self.asr
        if model not in self._asr_variants:
            cfg = self.config.asr.__class__(**{**self.config.asr.__dict__, "model": model})
            self._asr_variants[model] = create_asr(cfg, self.config.models_dir)
        provider = self._asr_variants[model]
        await asyncio.to_thread(provider.load)
        return provider

    def info(self) -> dict[str, Any]:
        return {
            "version": __version__,
            "ready": self.ready,
            "loading": self.loading,
            "error": self.error,
            "asr": self.asr.info(),
            "mt": self.mt.info(),
            "languages": ["en", "ru"],
            "target": "zh",
        }
