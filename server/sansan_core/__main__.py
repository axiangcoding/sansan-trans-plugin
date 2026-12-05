"""Command line: ``python -m sansan_core [serve|doctor|download|transcribe]``."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import platform
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .config import Config, load_config

log = logging.getLogger("sansan_core")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sansan-core", description="Sansan local subtitle service")
    parser.add_argument("--version", action="version", version=f"sansan-core {__version__}")
    parser.add_argument("--config", help="path to config.json (default: server/config.json)")
    parser.add_argument("--log-level", default=os.environ.get("SANSAN_LOG_LEVEL", "INFO"))
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="run the local service (default)")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.add_argument("--asr-model", help="tiny|base|small|medium|large-v3-turbo|large-v3|auto")
    serve.add_argument("--device", choices=["auto", "cpu", "cuda"], help="device for speech-to-text")
    serve.add_argument("--mt-provider", choices=["auto", "ct2-llm", "nllb", "openai_compat"])
    serve.add_argument("--mt-model")
    serve.add_argument("--no-preload", action="store_true", help="load models on the first session")

    sub.add_parser("doctor", help="check the environment and report what is ready")

    download = sub.add_parser("download", help="download the models without starting the service")
    download.add_argument("--asr-model")
    download.add_argument("--mt-model")

    transcribe = sub.add_parser("transcribe", help="run the live pipeline on an audio file")
    transcribe.add_argument("file", type=Path)
    transcribe.add_argument("--lang", choices=["auto", "en", "ru"], default="auto")
    transcribe.add_argument("--realtime", action="store_true", help="feed the audio at real-time speed")
    transcribe.add_argument("--json", action="store_true", help="print raw events as JSON lines")
    return parser


def _apply_overrides(config: Config, args: argparse.Namespace) -> None:
    for name in ("host", "port", "asr_model", "device", "mt_provider", "mt_model"):
        value = getattr(args, name, None)
        if value is None:
            continue
        if name in ("host", "port"):
            setattr(config, name, value)
        elif name == "asr_model":
            config.asr.model = value
        elif name == "device":
            config.asr.device = value
        elif name == "mt_provider":
            config.mt.provider = value
        elif name == "mt_model":
            config.mt.model = value


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s  %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    logging.getLogger("huggingface_hub").setLevel(logging.WARNING)


# --------------------------------------------------------------------- serve


async def _serve(config: Config, preload: bool) -> int:
    from aiohttp import web

    from .engine import Engine
    from .server import create_app

    engine = Engine(config)
    runner = web.AppRunner(create_app(config, engine, preload=preload), access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, config.host, config.port).start()
    except OSError as exc:
        print(f"无法监听 {config.host}:{config.port} — {exc}", file=sys.stderr)
        print("请换一个端口：python -m sansan_core serve --port 18766", file=sys.stderr)
        return 1

    base = f"http://{config.host}:{config.port}"
    print(f"33号翻译机 本地服务 v{__version__} 已启动")
    print(f"  WebSocket : ws://{config.host}:{config.port}/v1/stream")
    print(f"  自检页    : {base}/dev/")
    print(f"  健康检查  : {base}/health")
    if preload:
        print("模型加载中（首次运行需要下载，窗口会显示进度）…")
    print("按 Ctrl+C 停止。\n", flush=True)
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await runner.cleanup()
    return 0


# -------------------------------------------------------------------- doctor


def _doctor(config: Config) -> int:
    from . import cuda, models

    ok = True
    print(f"Sansan doctor (sansan-core {__version__})")
    print(f"  Python          {platform.python_version()} ({sys.executable})")
    print(f"  Platform        {platform.platform()}")

    for package in ("faster_whisper", "ctranslate2", "onnxruntime", "sentencepiece", "aiohttp", "numpy"):
        try:
            module = __import__(package)
            print(f"  {package:<15} {getattr(module, '__version__', 'installed')}")
        except ImportError:
            print(f"  {package:<15} MISSING")
            ok = False

    devices = cuda.cuda_device_count()
    if config.asr.device == "cpu":
        print("  CUDA            disabled by config (device=cpu)")
    elif devices > 0:
        load = cuda.gpu_load()
        busy = "" if load is None else f", {load[0]:.0f}% used, {load[1]} MiB free"
        print(f"  CUDA            available ({devices} device(s){busy})")
    else:
        print("  CUDA            not available — speech-to-text will run on CPU")

    if config.asr.provider == "faster-whisper":
        device = cuda.resolve_device(config.asr.device)
        name = models.resolve_asr_name(config.asr.model, device)
        path = models.asr_model_dir(config.models_dir, name)
        present = models.is_downloaded(path)
        print(f"  ASR model       {name} on {device} — {'downloaded' if present else 'not downloaded'}")
        ok = ok and present
    else:
        print(f"  ASR provider    {config.asr.provider} ({config.asr.base_url}, model {config.asr.model})")

    from .mt import LLM_MIN_FREE_MIB, resolve_mt

    provider, model = resolve_mt(config.mt, cuda.usable(min_free_mib=LLM_MIN_FREE_MIB))
    if provider in ("ct2-llm", "nllb"):
        path = models.mt_model_dir(config.models_dir, model)
        present = models.is_downloaded(path)
        kind = "LLM" if provider == "ct2-llm" else "NMT"
        print(f"  MT model        {model} ({kind}) — {'downloaded' if present else 'not downloaded'}")
        ok = ok and present
    else:
        print(f"  MT provider     {provider} ({config.mt.base_url}, model {model})")

    from .dev import SAMPLES, SAMPLES_DIR

    for lang, filename in SAMPLES.items():
        present = (SAMPLES_DIR / filename).is_file()
        print(f"  Sample {lang}       {'ok' if present else 'missing (run: python tools/make_samples.py)'}")
    if not ok:
        print("\n有项目未就绪。运行 `python -m sansan_core download` 下载模型。")
    else:
        print("\n一切就绪。")
    return 0 if ok else 1


# ------------------------------------------------------------------ download


def _download(config: Config, args: argparse.Namespace) -> int:
    from . import cuda, models
    from .mt import LLM_MIN_FREE_MIB, resolve_mt

    if config.asr.provider == "faster-whisper":
        device = cuda.resolve_device(config.asr.device)
        name = models.resolve_asr_name(args.asr_model or config.asr.model, device)
        print(f"ASR model: {name}")
        models.ensure_asr_model(config.models_dir, name)
    provider, model = resolve_mt(config.mt, cuda.usable(min_free_mib=LLM_MIN_FREE_MIB))
    if provider in ("ct2-llm", "nllb"):
        name = args.mt_model or model
        print(f"MT model: {name}")
        models.ensure_mt_model(config.models_dir, name)
    print("模型已就绪。")
    return 0


# ---------------------------------------------------------------- transcribe


async def _transcribe(config: Config, args: argparse.Namespace) -> int:
    from .audio import SAMPLE_RATE, float32_to_pcm16, load_audio
    from .engine import Engine
    from .pipeline import StreamingSession

    audio = load_audio(args.file)
    if audio.size == 0:
        print(f"没有解码到音频：{args.file}", file=sys.stderr)
        return 1
    print(f"{args.file}  {audio.size / SAMPLE_RATE:.1f}s  源语言={args.lang}", flush=True)

    engine = Engine(config)
    await engine.ensure_loaded()

    def emit(event: dict[str, Any]) -> None:
        if args.json:
            print(json.dumps(event, ensure_ascii=False), flush=True)
        elif event["type"] == "subtitle":
            latency = event.get("latency_ms", {})
            shown = event.get("translation") or event["text"]
            print(
                f"[{event['start']:6.1f}s] {event['status']:<7} {shown}\n"
                f"          {event['source_lang']}: {event['text']}   "
                f"(asr {latency.get('asr', 0)} ms, mt {latency.get('mt', 0)} ms)",
                flush=True,
            )
        elif event["type"] == "error":
            print(f"ERROR {event.get('code')}: {event.get('message')}", flush=True)

    session = StreamingSession(engine.asr, engine.mt, config.stream, source_lang=args.lang, emit=emit)
    session.start()
    chunk = SAMPLE_RATE // 10
    try:
        for offset in range(0, audio.size, chunk):
            session.feed(float32_to_pcm16(audio[offset : offset + chunk]))
            await asyncio.sleep(chunk / SAMPLE_RATE if args.realtime else 0)
        await asyncio.sleep(0)  # let the worker observe the last chunk
        session.flush()
        await session.wait_idle(timeout=60.0)
    finally:
        await session.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    _setup_logging(args.log_level)
    config = load_config(args.config)
    _apply_overrides(config, args)

    command = args.command or "serve"
    if command == "serve":
        try:
            return asyncio.run(_serve(config, preload=not getattr(args, "no_preload", False)))
        except KeyboardInterrupt:
            return 0
    if command == "doctor":
        return _doctor(config)
    if command == "download":
        return _download(config, args)
    if command == "transcribe":
        return asyncio.run(_transcribe(config, args))
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
