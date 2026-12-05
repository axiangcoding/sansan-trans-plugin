"""Configuration: built-in defaults <- config.json <- environment variables <- CLI flags.

Every value has a working default, so the server runs with no configuration at
all. See ``config.example.json`` and ``docs/providers.md`` for the full list.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, get_type_hints

SERVER_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = SERVER_DIR.parent
DEFAULT_CONFIG_PATH = SERVER_DIR / "config.json"
DEFAULT_MODELS_DIR = SERVER_DIR / "models"

DEFAULT_LLM_PROMPT = (
    "你是专业的直播字幕译员。把用户给出的{src_name}口语句子翻译成简体中文。\n"
    "要求：只输出译文本身；口语化、自然、简洁；保留人名、专有名词和数字；"
    "不要添加解释、原文或引号。"
)


@dataclass
class AsrConfig:
    provider: str = "faster-whisper"  # faster-whisper | openai_compat
    # auto -> large-v3-turbo on CUDA, small on CPU
    model: str = "auto"
    device: str = "auto"  # auto | cpu | cuda
    compute_type: str = "auto"  # auto | int8 | int8_float16 | float16 | float32
    beam_size: int = 1
    cpu_threads: int = 0  # 0 = auto
    initial_prompt: str = ""  # optional glossary / topic hint for Whisper
    # openai_compat only
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    timeout: float = 30.0


@dataclass
class MtConfig:
    provider: str = "auto"  # auto | ct2-llm | nllb | openai_compat
    # auto, or a key in models.MT_REPOS, or the model id of a remote endpoint
    model: str = "auto"
    device: str = "auto"  # ct2-llm / nllb: auto | cpu | cuda
    compute_type: str = "auto"
    beam_size: int = 2  # nllb only
    cpu_threads: int = 0
    # openai_compat only (Ollama, LM Studio, llama.cpp, vLLM, OpenAI, DeepSeek, ...)
    base_url: str = "http://127.0.0.1:11434/v1"
    api_key: str = ""
    timeout: float = 20.0
    prompt: str = DEFAULT_LLM_PROMPT
    extra_body: dict[str, Any] = field(default_factory=dict)


@dataclass
class StreamConfig:
    partial_interval: float = 1.5  # min seconds between two partial transcriptions
    partial_translate_interval: float = 1.2  # min seconds between partial translations
    max_segment: float = 8.0  # a speech run longer than this is split at a sentence/word boundary
    min_silence: float = 0.55  # silence (s) that closes a segment
    min_speech: float = 0.2  # ignore speech bursts shorter than this (s)
    speech_pad: float = 0.25  # audio kept before/after detected speech (s)
    vad_threshold: float = 0.5
    translate_partials: str = "auto"  # auto | always | never


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 18765
    models_dir: Path = DEFAULT_MODELS_DIR
    allow_client_override: bool = True
    asr: AsrConfig = field(default_factory=AsrConfig)
    mt: MtConfig = field(default_factory=MtConfig)
    stream: StreamConfig = field(default_factory=StreamConfig)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["models_dir"] = str(self.models_dir)
        return data


# SANSAN_<SECTION>_<FIELD>, e.g. SANSAN_ASR_MODEL, SANSAN_MT_API_KEY
_ENV_SECTIONS = {"asr": AsrConfig, "mt": MtConfig, "stream": StreamConfig}
_ENV_SCALARS = {"host": str, "port": int, "models_dir": Path, "allow_client_override": bool}


def _coerce(value: Any, target_type: Any) -> Any:
    if target_type is bool:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if target_type is Path:
        return Path(value).expanduser()
    if target_type is int:
        return int(value)
    if target_type is float:
        return float(value)
    if target_type is dict:
        return value if isinstance(value, dict) else json.loads(value)
    return str(value)


def _field_type(section_type: type, name: str) -> Any:
    """Resolve a dataclass field annotation to a plain type (str/int/float/bool/Path/dict)."""
    hint = get_type_hints(section_type)[name]
    return getattr(hint, "__origin__", hint)


def _apply(section: Any, values: dict[str, Any]) -> None:
    known = {f.name for f in fields(section)}
    for name, value in values.items():
        if name not in known:
            raise ValueError(f"Unknown config key '{name}' for {type(section).__name__}")
        setattr(section, name, _coerce(value, _field_type(type(section), name)))


def load_config(path: Path | str | None = None) -> Config:
    """Build a Config from defaults, ``config.json`` and ``SANSAN_*`` env vars."""
    config = Config()
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    if config_path.is_file():
        with open(config_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        for key, value in raw.items():
            if key in _ENV_SCALARS:
                setattr(config, key, _coerce(value, _ENV_SCALARS[key]))
            elif key in _ENV_SECTIONS:
                _apply(getattr(config, key), value)
            else:
                raise ValueError(f"Unknown config section '{key}' in {config_path}")

    for key, caster in _ENV_SCALARS.items():
        env_value = os.environ.get(f"SANSAN_{key.upper()}")
        if env_value is not None:
            setattr(config, key, _coerce(env_value, caster))
    for section_name, section_type in _ENV_SECTIONS.items():
        section = getattr(config, section_name)
        for f in fields(section_type):
            env_value = os.environ.get(f"SANSAN_{section_name.upper()}_{f.name.upper()}")
            if env_value is not None:
                setattr(section, f.name, _coerce(env_value, _field_type(section_type, f.name)))
    return config


def describe_dataclass(instance: Any) -> dict[str, Any]:
    """Dataclass -> plain dict, for logs and the /v1/status endpoint."""
    assert is_dataclass(instance)
    return asdict(instance)
