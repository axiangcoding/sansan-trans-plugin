# 架构

## 组成

| 部分 | 位置 | 作用 |
|---|---|---|
| Chrome 扩展 | `extension/` | 采集标签页音频，把字幕画在播放器上 |
| 本地服务 | `server/` | 语音识别和翻译，通过 WebSocket 与扩展通信 |
| 工具 | `tools/` | 生成样音、端到端测试 |

## 数据流

```
视频页面（YouTube / Twitch）             本地服务
┌────────────────────────────┐         ┌─────────────────────────────┐
│ content script             │         │ sansan-core                 │
│  ├ 字幕叠加层               │         │  ├ VAD（Silero）             │
│  └ 视频元素采集（备用）      │         │  ├ 语音识别（faster-whisper）│
│                            │         │  └ 翻译（Qwen3 / NLLB）      │
│ service worker ◀───────────┼──事件───│                             │
│  └ 转发                    │         │                             │
│ offscreen document         │         │                             │
│  ├ tabCapture 采集          │         │                             │
│  └ WebSocket ──────────────┼──PCM───▶│                             │
└────────────────────────────┘         └─────────────────────────────┘
```

## 扩展内部

- **service worker**（`background.js`）：启动和停止、选择采集方式、在离屏文档和页面之间转发消息。
- **offscreen document**（`offscreen/`）：唯一与本地服务通信的地方。
- **content script**（`content/`、`lib/content-main.js`）：字幕叠加层；备用的视频元素采集。
- **popup / options**：状态与设置。

### 两个设计决定

1. **WebSocket 放在 offscreen 文档里。** YouTube 的内容安全策略（CSP）禁止内容脚本连接 `ws://127.0.0.1`，而 offscreen 文档属于扩展页面，不受页面 CSP 限制。两种采集方式因此共用一条连接。
2. **消息经 service worker 转发。** offscreen 文档发出的 `runtime.sendMessage` 到不了内容脚本（Chrome 158 实测），由 service worker 收到后用 `tabs.sendMessage` 转发。

### 两种采集方式

| | tab（默认） | element（备用） |
|---|---|---|
| API | `chrome.tabCapture` + `getUserMedia` | `video.captureStream()` |
| 位置 | offscreen 文档 | 内容脚本 |
| 优点 | 与页面结构无关 | 不需要用户手势，不会静音标签页 |
| 限制 | 必须由用户手势触发（点图标或快捷键） | 依赖页面的视频元素 |

「自动」模式下，tab 方式失败会改用 element 方式。tab 方式会把标签页音频交给扩展播放，所以离屏文档里同时建了两个 `AudioContext`：一个按设备采样率播放，一个重采样到 16 kHz 送去识别。

### 支持的站点

| 站点 | 页面 | 播放器容器 |
|---|---|---|
| YouTube | `/watch`、`/live/`、`/embed/` | `#movie_player` |
| Twitch | 频道页（直播）、`/videos/<id>`（录像） | `[data-a-target="video-player"]` |
| 自检页 | `http://127.0.0.1:18765/dev/` | `#movie_player` |

Twitch 的路径不固定（`/<频道>` 就是直播），所以 service worker 先向内容脚本确认页面上有播放器和视频，没有就提示「当前页面没有正在播放的视频」。字幕层挂在播放器容器里，全屏和影院模式都会跟随。

## 本地服务内部

`StreamingSession`（`pipeline.py`）是核心：

1. 收到 PCM 后用 Silero VAD 找出人声，每段连续人声进入队列。
2. 说话期间每隔 `partial_interval` 秒识别一次，发布 partial 字幕；翻译够快时同时给出草稿译文。
3. 停顿超过 `min_silence` 秒后整段识别，按句翻译，逐句发布 final。
4. 一段超过 `max_segment` 秒时，在句号或词边界处切开。

模型调用在线程里执行（`asyncio.to_thread`），事件循环只负责收发。

模型和依赖按 `默认值 ← config.json ← 环境变量 ← 命令行` 的顺序合并，见 `config.py`。

## 目录

```
extension/
  manifest.json
  background.js            service worker
  offscreen/               离屏文档：采集 + WebSocket
  content/                 内容脚本入口与样式
  lib/                     共享模块：消息、设置、协议客户端、字幕层、PCM
  popup/  options/         界面
  _locales/                中英文文案
server/
  sansan_core/
    config.py              配置
    models.py              模型清单与下载（含镜像回退）
    cuda.py                显卡检测
    audio.py  vad.py       音频与语音活动检测
    asr/                   语音识别 provider
    mt/                    翻译 provider
    pipeline.py            流式会话
    server.py              HTTP + WebSocket
    dev.py                 自检页
    __main__.py            命令行
  tests/                   pytest
```
