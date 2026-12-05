"""Model registry and download (Hugging Face Hub, with a mirror fallback).

Models live under ``server/models`` so that everything the server needs is in
one place and can be pre-downloaded with ``python -m sansan_core download``.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

# name -> Hugging Face repository (CTranslate2 conversions of Whisper)
ASR_REPOS: dict[str, str] = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "large-v3": "Systran/faster-whisper-large-v3",
}

# name -> (repository, files to fetch)
MT_REPOS: dict[str, tuple[str, list[str]]] = {
    # Local LLM (Apache-2.0). Default when a CUDA GPU is available.
    "qwen3-4b-instruct-2507-ct2-int8": (
        "jncraton/Qwen3-4B-Instruct-2507-ct2-int8",
        ["model.bin", "config.json", "tokenizer.json", "vocabulary.json"],
    ),
    # Small NMT model (CC-BY-NC-4.0). Default on CPU.
    "nllb-200-distilled-600M": (
        "JustFrederik/nllb-200-distilled-600M-ct2-int8",
        ["model.bin", "config.json", "sentencepiece.bpe.model", "shared_vocabulary.txt"],
    ),
}

# Tried in order when HF_ENDPOINT is not set. The mirror keeps the tool usable
# where huggingface.co is unreachable.
HUB_ENDPOINTS = ("https://huggingface.co", "https://hf-mirror.com")

_MARKER = "model.bin"


def is_downloaded(dest: Path) -> bool:
    return (dest / _MARKER).is_file()


def _endpoints() -> list[str]:
    configured = os.environ.get("HF_ENDPOINT", "").strip().rstrip("/")
    if configured:
        return [configured]
    return list(HUB_ENDPOINTS)


def ensure_model(repo_id: str, dest: Path, allow_patterns: list[str] | None = None) -> Path:
    """Return a local directory with the model, downloading it if necessary."""
    if is_downloaded(dest):
        return dest

    from huggingface_hub import snapshot_download

    dest.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for endpoint in _endpoints():
        try:
            log.info("Downloading %s from %s ...", repo_id, endpoint)
            snapshot_download(
                repo_id,
                local_dir=str(dest),
                allow_patterns=allow_patterns,
                ignore_patterns=["*.md", ".gitattributes"],
                endpoint=endpoint,
            )
            if is_downloaded(dest):
                return dest
            errors.append(f"{endpoint}: download finished but {_MARKER} is missing")
        except Exception as exc:  # noqa: BLE001 - try the next endpoint
            log.warning("Download from %s failed: %s", endpoint, exc)
            errors.append(f"{endpoint}: {exc}")
    raise RuntimeError(
        f"Could not download {repo_id}.\n  " + "\n  ".join(errors) + "\n"
        "Set HF_ENDPOINT to a reachable mirror if huggingface.co is blocked."
    )


def resolve_asr_name(requested: str, device: str) -> str:
    """'auto' picks the most accurate model the device can run in real time."""
    requested = (requested or "auto").strip()
    if requested != "auto":
        return requested
    return "large-v3-turbo" if device == "cuda" else "small"


def asr_model_dir(models_dir: Path, name: str) -> Path:
    if name not in ASR_REPOS:
        raise ValueError(f"Unknown ASR model '{name}'. Known: {', '.join(ASR_REPOS)}")
    return models_dir / "asr" / f"faster-whisper-{name}"


def mt_model_dir(models_dir: Path, name: str) -> Path:
    if name not in MT_REPOS:
        raise ValueError(f"Unknown MT model '{name}'. Known: {', '.join(MT_REPOS)}")
    return models_dir / "mt" / name


def ensure_asr_model(models_dir: Path, name: str) -> Path:
    return ensure_model(ASR_REPOS[name], asr_model_dir(models_dir, name))


def ensure_mt_model(models_dir: Path, name: str) -> Path:
    repo_id, files = MT_REPOS[name]
    return ensure_model(repo_id, mt_model_dir(models_dir, name), allow_patterns=files)
