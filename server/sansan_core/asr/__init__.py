"""Speech-to-text providers."""

from __future__ import annotations

from pathlib import Path

from ..config import AsrConfig
from .base import ASRProvider, Transcript, Word

__all__ = ["ASRProvider", "Transcript", "Word", "create_asr"]


def create_asr(cfg: AsrConfig, models_dir: Path) -> ASRProvider:
    if cfg.provider == "faster-whisper":
        from .faster_whisper import FasterWhisperASR

        return FasterWhisperASR(
            models_dir=models_dir,
            model=cfg.model,
            device=cfg.device,
            compute_type=cfg.compute_type,
            beam_size=cfg.beam_size,
            cpu_threads=cfg.cpu_threads,
            initial_prompt=cfg.initial_prompt,
        )
    if cfg.provider == "openai_compat":
        from .openai_compat import OpenAICompatASR

        return OpenAICompatASR(
            base_url=cfg.base_url,
            api_key=cfg.api_key,
            model=cfg.model,
            timeout=cfg.timeout,
        )
    raise ValueError(f"Unknown ASR provider '{cfg.provider}'")
