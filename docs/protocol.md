# WebSocket 协议

扩展与本地服务之间的接口。端点：`ws://127.0.0.1:18765/v1/stream`。

- **文本帧**：JSON 控制消息和事件。
- **二进制帧**：音频，PCM16LE、单声道、16 kHz。
- **来源限制**：只接受 `Origin` 为 `chrome-extension://`、`http://127.0.0.1:*`、`http://localhost:*` 或不带 `Origin` 的连接，其他来源返回 403。

## 客户端 → 服务端

| type | 内容 |
|---|---|
| `start` | `{"type":"start","config":{"source_lang":"auto","asr_model":null}}` |
| 二进制帧 | 音频 |
| `stop` | `{"type":"stop"}`：把最后一段识别完再结束 |
| `ping` | `{"type":"ping","ts":1730000000000}` |

`config.source_lang` 取 `auto`、`en` 或 `ru`。`config.asr_model` 可选，取 `tiny`、`base`、`small`、`medium`、`large-v3-turbo`；服务端可以禁止覆盖（`allow_client_override`）。

## 服务端 → 客户端

| type | 内容 |
|---|---|
| `ready` | 会话就绪：`session_id`、`config`、`server`（版本、模型信息） |
| `subtitle` | 字幕，见下表 |
| `state` | `{"type":"state","speech":true}`：VAD 是否检测到人声 |
| `info` | `code`、`message`：提示，例如检测到不支持的语言 |
| `error` | `code`、`message` |
| `pong` | 原样返回 `ts` |

### subtitle

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | int | 字幕编号；同一段的 partial 和 final 编号相同 |
| `status` | string | `partial` 或 `final` |
| `text` | string | 原文 |
| `translation` | string 或 null | 译文；partial 为 null 表示这次没有更新译文 |
| `source_lang` | string | `en` 或 `ru` |
| `start`、`end` | float | 会话内的起止时间（秒） |
| `latency_ms` | object | `asr`、`mt` 的耗时（毫秒）；这次没有翻译时 `mt` 为 0 |

```json
{"type":"subtitle","id":3,"status":"final","text":"Good evening, and welcome to the show.",
 "translation":"晚上好，欢迎来到节目。","source_lang":"en","start":0.0,"end":2.4,
 "latency_ms":{"asr":260,"mt":310}}
```

`error.code` 取值：`bad_json`、`unknown_type`、`bad_config`、`models`（模型加载失败）、`pipeline`、`mt`。

## HTTP

| 路径 | 说明 |
|---|---|
| `GET /health` | `{"status":"ok"\|"loading"\|"error","ready":true,"asr":{...},"mt":{...},"error":null}` |
| `GET /v1/status` | 同 `/health` |
| `GET /dev/` | 自检页 |
| `GET /dev/sample/{en\|ru}` | 样音 |

## 最小客户端示例

```python
import asyncio, json, websockets

async def main():
    async with websockets.connect("ws://127.0.0.1:18765/v1/stream") as ws:
        await ws.send(json.dumps({"type": "start", "config": {"source_lang": "en"}}))
        print(await ws.recv())                 # ready
        await ws.send(pcm16_bytes)             # 16 kHz mono PCM
        async for message in ws:
            event = json.loads(message)
            if event["type"] == "subtitle":
                print(event["status"], event["translation"])

asyncio.run(main())
```
