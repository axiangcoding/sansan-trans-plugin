"""Translation providers.

``provider = "auto"`` (the default) picks a local LLM when a CUDA GPU is
available and the small NLLB model otherwise.
"""

from __future__ import annotations

from pathlib import Path

from ..config import MtConfig
from .base import MTProvider

__all__ = ["MTProvider", "create_mt"]

NLLB_DEFAULT = "nllb-200-distilled-600M"
# Free VRAM needed to run the LLM next to speech-to-text on the GPU. Measured
# on an RTX 5080: Whisper large-v3-turbo (2.2 GiB) plus Qwen3-4B int8 and the
# CUDA context take about 7.2 GiB together.
LLM_MIN_FREE_MIB = 7500


def resolve_mt(cfg: MtConfig, has_cuda: bool) -> tuple[str, str]:
    """Resolve ``provider``/``model`` ("auto" included) to concrete values."""
    provider = cfg.provider
    if provider == "auto":
        provider = "ct2-llm" if has_cuda else "nllb"
    if provider == "ct2-llm":
        from .ct2_llm import DEFAULT_MODEL

        return provider, DEFAULT_MODEL if cfg.model == "auto" else cfg.model
    if provider == "nllb":
        return provider, NLLB_DEFAULT if cfg.model == "auto" else cfg.model
    return provider, cfg.model


def create_mt(cfg: MtConfig, models_dir: Path) -> MTProvider:
    from ..cuda import usable

    provider, model = resolve_mt(cfg, usable(min_free_mib=LLM_MIN_FREE_MIB))

    if provider == "ct2-llm":
        from .ct2_llm import Ct2LlmTranslator

        return Ct2LlmTranslator(
            models_dir=models_dir,
            model=model,
            device="cuda" if cfg.device == "auto" else cfg.device,
            compute_type=cfg.compute_type,
            cpu_threads=cfg.cpu_threads,
            prompt=cfg.prompt,
        )
    if provider == "nllb":
        from .nllb import NllbTranslator

        return NllbTranslator(
            models_dir=models_dir,
            model=model,
            device="cpu" if cfg.device == "auto" else cfg.device,
            beam_size=cfg.beam_size,
            cpu_threads=cfg.cpu_threads,
        )
    if provider == "openai_compat":
        from .openai_compat import OpenAICompatTranslator

        return OpenAICompatTranslator(
            base_url=cfg.base_url,
            api_key=cfg.api_key,
            model=cfg.model,
            timeout=cfg.timeout,
            prompt=cfg.prompt,
            extra_body=cfg.extra_body,
        )
    raise ValueError(f"Unknown MT provider '{cfg.provider}'")
