"""Built-in self-test page (``/dev/``).

It plays the bundled English / Russian speech samples through a player whose
markup mirrors YouTube's (``#movie_player`` + ``video.html5-main-video``), so
the whole chain extension -> local service -> subtitles can be checked without
opening YouTube.
"""

from __future__ import annotations

from pathlib import Path

from aiohttp import web

from .config import REPO_ROOT

SAMPLES_DIR = REPO_ROOT / "tools" / "samples"
SAMPLES = {"en": "sample_en.flac", "ru": "sample_ru.flac"}

PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>33号翻译机 自检页</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #0f1113; color: #e9e6df;
         font: 15px/1.65 "Segoe UI", "PingFang SC", "Microsoft YaHei UI", sans-serif; }
  main { max-width: 920px; margin: 0 auto; padding: 36px 24px 72px; }
  h1 { margin: 0 0 6px; font-size: 22px; letter-spacing: .02em; }
  p { margin: 0 0 20px; color: #a9a59b; max-width: 62ch; }
  #movie_player { position: relative; aspect-ratio: 16 / 9; background: #000; overflow: hidden;
                  border: 1px solid #2a2d31; }
  video { width: 100%; height: 100%; display: block; background: #000; }
  .row { display: flex; gap: 10px; margin: 16px 0 28px; flex-wrap: wrap; }
  button { font: inherit; color: #0f1113; background: #f2c94c; border: 0; padding: 8px 16px;
           cursor: pointer; font-weight: 600; }
  button.ghost { background: transparent; color: #e9e6df; border: 1px solid #3a3e44; font-weight: 400; }
  button:hover { filter: brightness(1.08); }
  button:focus-visible { outline: 2px solid #f2c94c; outline-offset: 2px; }
  ol { margin: 0; padding-left: 20px; color: #c9c5bb; }
  code { background: #1b1e22; padding: 1px 6px; color: #f2c94c; }
  #log { margin-top: 20px; font: 13px/1.5 ui-monospace, Consolas, monospace; color: #8f8b82; white-space: pre-wrap; }
</style>
</head>
<body>
<main>
  <h1>33号翻译机 自检页</h1>
  <p>播放一段内置的英语或俄语样音，用来确认「扩展 → 本地服务 → 字幕」整条链路是通的，不需要打开 YouTube。</p>
  <div id="movie_player" class="html5-video-player">
    <video class="html5-main-video" controls loop playsinline></video>
  </div>
  <div class="row">
    <button data-src="/dev/sample/en">播放英语样音</button>
    <button data-src="/dev/sample/ru">播放俄语样音</button>
    <button class="ghost" id="stop">停止</button>
  </div>
  <ol>
    <li>确认 Chrome 已加载 33号翻译机 扩展，并且本地服务在运行。</li>
    <li>点击样音按钮开始播放，再点击工具栏里的「33号翻译机」图标，按「开始翻译」。</li>
    <li>几秒后播放器下方应出现中文字幕。</li>
  </ol>
  <div id="log"></div>
</main>
<script>
  const video = document.querySelector('video');
  const log = document.getElementById('log');
  const say = (msg) => { log.textContent = msg + '\\n' + log.textContent; };
  for (const btn of document.querySelectorAll('button[data-src]')) {
    btn.addEventListener('click', async () => {
      video.src = btn.dataset.src;
      try { await video.play(); say('playing ' + btn.dataset.src); }
      catch (err) { say('play failed: ' + err.message); }
    });
  }
  document.getElementById('stop').addEventListener('click', () => { video.pause(); say('stopped'); });
  video.addEventListener('error', () => say('sample missing: run "python tools/make_samples.py"'));
</script>
</body>
</html>
"""


async def index(_request: web.Request) -> web.Response:
    return web.Response(text=PAGE, content_type="text/html")


async def sample(request: web.Request) -> web.StreamResponse:
    name = request.match_info["name"]
    if name not in SAMPLES:
        raise web.HTTPNotFound(text="unknown sample")
    path: Path = SAMPLES_DIR / SAMPLES[name]
    if not path.is_file():
        raise web.HTTPNotFound(text="sample file missing; run: python tools/make_samples.py")
    return web.FileResponse(path, headers={"Cache-Control": "no-cache"})
