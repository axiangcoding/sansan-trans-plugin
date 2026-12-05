"""Generate the speech samples used by the dev self-test page and the tests.

The samples are synthetic speech produced with Piper TTS so that they can be
redistributed with the repository:

  en_US-ljspeech-medium  -> LJSpeech dataset, public domain
  ru_RU-dmitri-medium    -> OHF-Voice voice-datasets, CC0

Usage:
    python tools/make_samples.py [--out tools/samples] [--voices-dir <dir>]

Requires (dev-only):  pip install piper-tts soundfile
"""

from __future__ import annotations

import argparse
import io
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import soundfile as sf

VOICES = {
    "en": ("en_US-ljspeech-medium", "en_US"),
    "ru": ("ru_RU-dmitri-medium", "ru_RU"),
}

# Sentences are synthesised one by one and joined with pauses, which gives the
# streaming pipeline the same rhythm as a talk show: short phrases, short gaps.
TEXTS = {
    "en": [
        "Good evening, and welcome to the show.",
        "Tonight we are talking about how technology is changing the way people learn languages.",
        "Many of you have asked whether it is still worth studying a foreign language, "
        "when translation tools are getting better every year.",
        "My answer is yes, absolutely.",
        "Learning a language is not only about words.",
        "It is about understanding a different culture, and seeing the world from another point of view.",
        "We will hear from three guests who have taught themselves Russian, Chinese, and Arabic.",
        "Stay with us, because after the break we will open the phone lines, "
        "and you can call in with your questions.",
    ],
    "ru": [
        "Добрый вечер, дорогие друзья.",
        "Сегодня мы поговорим о том, как технологии меняют нашу жизнь.",
        "Многие спрашивают, стоит ли сейчас учить иностранные языки, "
        "если переводчики становятся всё лучше и лучше.",
        "Я думаю, что стоит.",
        "Язык — это не просто слова.",
        "Это ключ к культуре другого народа, к его истории и к его чувствам.",
        "В нашей студии сегодня три гостя, которые самостоятельно выучили китайский, "
        "английский и испанский языки.",
        "Не переключайтесь: после рекламы мы откроем телефонную линию, "
        "и вы сможете задать свои вопросы.",
    ],
}

PAUSES = [0.55, 0.75, 0.4, 0.7, 0.45, 0.8, 0.6, 0.0]  # silence after each sentence (s)


def ensure_voice(name: str, voices_dir: Path) -> Path:
    path = voices_dir / f"{name}.onnx"
    if not path.exists():
        subprocess.check_call(
            [sys.executable, "-m", "piper.download_voices", "--download-dir", str(voices_dir), name]
        )
    return path


def synth_sentences(model_path: Path, sentences: list[str]) -> tuple[list[np.ndarray], int]:
    try:
        from piper_tts import PiperVoice  # piper-tts >= 1.3
    except ImportError:  # pragma: no cover - older releases
        from piper import PiperVoice

    voice = PiperVoice.load(str(model_path))
    sample_rate = voice.config.sample_rate
    chunks: list[np.ndarray] = []
    for sentence in sentences:
        raw = io.BytesIO()
        with wave.open(raw, "wb") as wf:
            voice.synthesize_wav(sentence, wf)
        raw.seek(0)
        with wave.open(raw, "rb") as wf:
            data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
        chunks.append(data.astype(np.float32) / 32768.0)
    return chunks, sample_rate


def build(lang: str, out_dir: Path, voices_dir: Path) -> Path:
    voice_name, _ = VOICES[lang]
    model_path = ensure_voice(voice_name, voices_dir)
    chunks, sample_rate = synth_sentences(model_path, TEXTS[lang])
    parts: list[np.ndarray] = []
    for chunk, pause in zip(chunks, PAUSES):
        parts.append(chunk)
        if pause > 0:
            parts.append(np.zeros(int(pause * sample_rate), dtype=np.float32))
    audio = np.concatenate(parts)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"sample_{lang}.flac"
    sf.write(str(out_path), audio, sample_rate, format="FLAC", subtype="PCM_16")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(Path(__file__).parent / "samples"))
    parser.add_argument("--voices-dir", default=str(Path(__file__).parent / ".voices"))
    parser.add_argument("--lang", choices=sorted(TEXTS), default=None, help="only one language")
    args = parser.parse_args()

    out_dir = Path(args.out)
    voices_dir = Path(args.voices_dir)
    voices_dir.mkdir(parents=True, exist_ok=True)
    for lang in ([args.lang] if args.lang else sorted(TEXTS)):
        path = build(lang, out_dir, voices_dir)
        print(f"wrote {path} ({path.stat().st_size / 1024:.0f} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
