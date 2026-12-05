# 接入第三方服务与新增模型

## 配置方式

复制 `server/config.example.json` 为 `server/config.json` 后修改，或设置环境变量 `SANSAN_<段>_<字段>`（例如 `SANSAN_MT_API_KEY`）。命令行参数优先级最高。

API key 只存在于服务端，不会进入浏览器。

本机地址（`127.0.0.1`、`localhost`）直连，不走系统代理；云端地址遵循系统代理设置。

## 翻译

### 本地 LLM（默认，有显卡时）

```json
{ "mt": { "provider": "ct2-llm", "model": "qwen3-4b-instruct-2507-ct2-int8", "device": "cuda" } }
```

与语音识别共用 CTranslate2 运行时，两者同时在显卡上约需 7 GB 显存。空闲显存不足约 7.5 GB 时自动改用 NLLB，显卡上加载失败时也一样。

翻译一句耗时低于 0.6 秒时，说话期间的草稿字幕也会被翻译；更慢的显卡上草稿只显示原文，句子说完再出译文。

### 本地 NMT（默认，纯 CPU）

```json
{ "mt": { "provider": "nllb", "model": "nllb-200-distilled-600M" } }
```

约 1 GB 内存，CPU 上实时可跑，译文比 LLM 生硬。

## 手动指定

自动选择不合适时可以固定下来。各项配置见 `server/config.example.json`，识别模型也可以在扩展的「更多设置」里选。

| 想要的组合 | 配置 |
|---|---|
| 强制纯 CPU | `"asr": { "device": "cpu" }, "mt": { "provider": "nllb" }` |
| 识别用显卡，翻译用 CPU | `"mt": { "provider": "nllb" }` |
| 识别换小模型 | `"asr": { "model": "base" }`（或 `tiny`） |
| 翻译走本机 Ollama 小模型 | `"mt": { "provider": "openai_compat", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:1.7b" }` |

### Ollama / LM Studio / llama.cpp / vLLM

任何 OpenAI 兼容的 `/chat/completions` 接口都可以：

```json
{ "mt": { "provider": "openai_compat", "model": "qwen3:8b", "base_url": "http://127.0.0.1:11434/v1" } }
```

### 云端（OpenAI / DeepSeek / 通义千问等）

```json
{
  "mt": {
    "provider": "openai_compat",
    "model": "deepseek-chat",
    "base_url": "https://api.deepseek.com/v1",
    "api_key": "sk-..."
  }
}
```

使用云端翻译时，字幕原文会发送到该服务；语音识别仍在本机。

## 语音识别

### 本地（默认）

```json
{
  "asr": {
    "provider": "faster-whisper",
    "model": "large-v3-turbo",
    "device": "auto",
    "initial_prompt": "Glossary: Kubernetes, Anthropic, 直播间"
  }
}
```

`model` 取 `tiny`、`base`、`small`、`medium`、`large-v3-turbo`、`large-v3` 或 `auto`。`initial_prompt` 可填人名和术语，帮助识别。

### OpenAI 兼容的转写接口

```json
{
  "asr": {
    "provider": "openai_compat",
    "model": "whisper-1",
    "base_url": "https://api.openai.com/v1",
    "api_key": "sk-..."
  }
}
```

## 新增一个 provider

1. 继承 `ASRProvider`（`server/sansan_core/asr/base.py`）或 `MTProvider`（`server/sansan_core/mt/base.py`），实现 `load()` 和 `transcribe()` / `translate()`。
2. 在 `asr/__init__.py` 或 `mt/__init__.py` 的 `create_asr` / `create_mt` 里注册。
3. 模型文件放进 `server/models/`，或在 `models.py` 里登记下载仓库。

```python
from sansan_core.mt.base import MTProvider


class MyTranslator(MTProvider):
    name = "my-translator"
    supports_partial = False  # 够快的话设为 True，会翻译未定稿的草稿

    def load(self) -> None:
        ...  # 加载模型；可以重复调用

    def translate(self, text: str, source_lang: str, target_lang: str = "zh") -> str:
        ...
```

可选实现 `translate_batch()`，一次翻译多句。

## 安全

- 本地服务只监听 `127.0.0.1`，并拒绝来自网页的 WebSocket 连接，避免其他网站借用你的显卡或 API key。
- 不要把 `config.json` 提交到仓库（已在 `.gitignore` 中）。
