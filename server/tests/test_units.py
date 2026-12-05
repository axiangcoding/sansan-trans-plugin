"""Configuration, audio helpers, VAD and translation helpers."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from sansan_core.audio import SAMPLE_RATE, float32_to_pcm16, load_audio, pcm16_to_float32, rms_level
from sansan_core.config import Config, MtConfig, load_config
from sansan_core.mt import resolve_mt
from sansan_core.mt.ct2_llm import Ct2LlmTranslator, clean_completion
from sansan_core.mt.nllb import normalize_chinese_punctuation
from sansan_core.vad import WINDOW, SpeechSegmenter, StreamingVad


# ------------------------------------------------------------------- config


def test_defaults_need_no_config_file(tmp_path) -> None:
    config = load_config(tmp_path / "missing.json")
    assert config.port == 18765
    assert config.asr.model == "auto"
    assert config.mt.provider == "auto"
    assert config.stream.max_segment == 8.0


def test_json_file_overrides_defaults(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"port": 19000, "asr": {"model": "base", "beam_size": 5}, "stream": {"max_segment": 5}}),
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.port == 19000
    assert config.asr.model == "base"
    assert config.asr.beam_size == 5
    assert config.stream.max_segment == 5


def test_environment_overrides_json(tmp_path, monkeypatch) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"port": 19000, "asr": {"model": "base"}}), encoding="utf-8")
    monkeypatch.setenv("SANSAN_PORT", "20000")
    monkeypatch.setenv("SANSAN_ASR_MODEL", "medium")
    monkeypatch.setenv("SANSAN_MT_API_KEY", "secret")
    monkeypatch.setenv("SANSAN_ALLOW_CLIENT_OVERRIDE", "false")
    config = load_config(path)
    assert config.port == 20000
    assert config.asr.model == "medium"
    assert config.mt.api_key == "secret"
    assert config.allow_client_override is False


def test_unknown_keys_are_rejected(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"asr": {"nope": 1}}), encoding="utf-8")
    with pytest.raises(ValueError, match="nope"):
        load_config(path)
    path.write_text(json.dumps({"nope": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="nope"):
        load_config(path)


def test_resolve_mt_auto_depends_on_gpu() -> None:
    assert resolve_mt(MtConfig(), has_cuda=True) == ("ct2-llm", "qwen3-4b-instruct-2507-ct2-int8")
    assert resolve_mt(MtConfig(), has_cuda=False) == ("nllb", "nllb-200-distilled-600M")
    assert resolve_mt(MtConfig(provider="nllb", model="auto"), has_cuda=True) == ("nllb", "nllb-200-distilled-600M")
    assert resolve_mt(MtConfig(provider="openai_compat", model="qwen3:8b"), has_cuda=True) == (
        "openai_compat",
        "qwen3:8b",
    )


# -------------------------------------------------------------------- audio


def test_pcm_roundtrip() -> None:
    audio = np.array([0.0, 0.5, -0.5, 1.0, -1.0], dtype=np.float32)
    restored = pcm16_to_float32(float32_to_pcm16(audio))
    assert restored.dtype == np.float32
    assert np.allclose(restored, audio, atol=1e-4)


def test_pcm_ignores_a_trailing_odd_byte() -> None:
    assert pcm16_to_float32(b"\x00\x00\x01").size == 1


def test_rms_level() -> None:
    assert rms_level(np.zeros(10, dtype=np.float32)) == 0.0
    assert rms_level(np.ones(4, dtype=np.float32)) == pytest.approx(1.0)


def test_load_audio_resamples_to_16k_mono(tmp_path) -> None:
    from conftest import SAMPLES

    path = SAMPLES / "sample_en.flac"
    if not path.is_file():
        pytest.skip("run tools/make_samples.py first")
    audio = load_audio(path)
    assert audio.dtype == np.float32
    assert 30.0 < audio.size / SAMPLE_RATE < 60.0
    # Resampling can overshoot the original range slightly.
    assert 0.5 < np.abs(audio).max() <= 1.1


# ---------------------------------------------------------------------- VAD


def test_streaming_vad_matches_one_shot(sample_en: np.ndarray) -> None:
    audio = sample_en[: SAMPLE_RATE * 12]
    one_shot, _ = StreamingVad().process(audio)

    vad = StreamingVad()
    chunked: list[np.ndarray] = []
    sizes = (700, 1234, 5000, 333, 8192, 17)
    offset = 0
    index = 0
    while offset < audio.size:
        size = sizes[index % len(sizes)]
        probs, _ = vad.process(audio[offset : offset + size])
        chunked.append(probs)
        offset += size
        index += 1
    assert np.allclose(np.concatenate(chunked), one_shot, atol=1e-3)


def test_segmenter_emits_start_and_end() -> None:
    segmenter = SpeechSegmenter(threshold=0.5, min_silence=0.1, min_speech=0.064)
    probs = np.array([0.1] * 5 + [0.9] * 10 + [0.1] * 10 + [0.9] * 10 + [0.1] * 10, dtype=np.float32)

    events = segmenter.update(probs, 0)

    assert [kind for kind, _ in events] == ["start", "end", "start", "end"]
    assert events[0][1] == 5 * WINDOW
    assert events[1][1] == 15 * WINDOW
    assert events[2][1] == 25 * WINDOW
    assert events[3][1] == 35 * WINDOW


def test_segmenter_ignores_short_bursts() -> None:
    segmenter = SpeechSegmenter(threshold=0.5, min_silence=0.1, min_speech=0.5)
    probs = np.array([0.9] * 4 + [0.1] * 10, dtype=np.float32)
    assert segmenter.update(probs, 0) == []


# ------------------------------------------------------------- translation


def test_normalize_chinese_punctuation() -> None:
    assert normalize_chinese_punctuation("晚上好,欢迎来到节目.") == "晚上好，欢迎来到节目。"
    assert normalize_chinese_punctuation("增长了3.5%!") == "增长了3.5%！"
    assert normalize_chinese_punctuation("真的,真的...") == "真的，真的……"
    assert normalize_chinese_punctuation("Mr.Smith said: hi") == "Mr.Smith said： hi"


def test_clean_completion() -> None:
    assert clean_completion("<think>hmm</think>\n你好。") == "你好。"
    assert clean_completion('"你好"') == "你好"
    assert clean_completion("第一行\n第二行") == "第一行"
    assert clean_completion("   ") == ""


class _StubResult:
    def __init__(self, ids: list[int]) -> None:
        self.sequences_ids = [ids]


class _StubGenerator:
    def generate_batch(self, batches, **kwargs):
        return [_StubResult([1, 2]) for _ in batches]


class _StubTokenizer:
    def encode(self, text, add_special_tokens=False):
        return SimpleNamespace(ids=[7, 8])

    def id_to_token(self, index):
        return f"t{index}"

    def decode(self, ids, skip_special_tokens=True):
        return "译文"


def test_llm_translates_drafts_only_when_fast(tmp_path) -> None:
    translator = Ct2LlmTranslator(models_dir=tmp_path)
    translator._generator = _StubGenerator()
    translator._tokenizer = _StubTokenizer()
    assert translator.supports_partial is False  # nothing measured yet

    assert translator.translate_batch(["Hello"], "en") == ["译文"]
    assert translator.supports_partial is True  # the stub answers instantly

    translator.PARTIAL_BUDGET_SECONDS = 0.0  # any real model is slower than this
    assert translator.supports_partial is False


def test_config_to_dict_is_json_serializable() -> None:
    assert json.loads(json.dumps(Config().to_dict()))["port"] == 18765
