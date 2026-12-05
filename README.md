# Sansan 直播字幕

把 YouTube 直播和视频里的英语、俄语实时翻译成中文字幕。语音识别和翻译都在你自己的电脑上完成，音频和文字不会离开本机。

![自检页上的双语字幕](docs/images/player.png)

## 快速开始

1. **启动本地服务**：双击 `start.bat`（macOS / Linux 运行 `./start.sh`）。首次运行会准备 Python 环境并下载模型，窗口里能看到进度。
2. **加载扩展**：Chrome 打开 `chrome://extensions` → 右上角开启「开发者模式」→「加载已解压的扩展程序」→ 选择本仓库的 `extension` 文件夹。
3. **开始翻译**：打开一个 YouTube 直播或视频，点工具栏里的 Sansan 图标，按「开始翻译」（或按 `Alt+Shift+S`）。

几秒后，播放器下方就会出现中文字幕。

### 先用自检页试一下

不打开 YouTube 也能验证整条链路：浏览器访问 <http://127.0.0.1:18765/dev/>，播放内置的英语或俄语样音，再点图标开始翻译。

## 它怎么工作

```
YouTube 标签页 ──音频──▶ Chrome 扩展 ──PCM──▶ 本地服务 ──▶ 中文字幕
                                                ├─ 语音识别：Whisper
                                                └─ 翻译：Qwen3（显卡）/ NLLB（纯 CPU）
```

说话时先显示草稿字幕，句子说完后定稿。更多细节见 [架构说明](docs/architecture.md)。

## 功能

- 实时双语字幕：中文在上、原文在下，可切换为仅中文
- 源语言自动识别，也可固定为英语或俄语
- 字号、字幕底部距离可调
- 本地服务断线后自动重连
- 可接入第三方服务（Ollama、OpenAI 兼容接口等），见 [接入第三方服务](docs/providers.md)

## 模型

| 用途 | 有 NVIDIA 显卡 | 纯 CPU |
|---|---|---|
| 语音识别 | Whisper large-v3-turbo（约 1.6 GB） | Whisper small（约 0.5 GB） |
| 翻译 | Qwen3-4B-Instruct-2507 int8（约 4 GB） | NLLB-200-distilled-600M（约 0.6 GB） |

- 显卡空闲时自动使用显卡；被其他程序占用（玩游戏等）时自动改用 CPU。
- 首次下载：纯 CPU 约 1.1 GB，有显卡约 7.6 GB（含约 1.9 GB 的 CUDA 运行库）。
- 模型许可：Whisper 为 MIT，Qwen3 为 Apache-2.0，NLLB-200 为 CC-BY-NC-4.0（非商用）。本仓库只包含代码，不包含模型。

## 设置

- **弹窗**：源语言、仅中文 / 双语、字号。
- **选项页**（弹窗右下角「更多设置」）：服务地址、采集方式、识别模型、字幕底部距离。
- **服务端**：`server/config.json`（示例见 [`server/config.example.json`](server/config.example.json)），或环境变量 `SANSAN_*`。

## 目录

```
extension/   Chrome 扩展（Manifest V3，无需构建）
server/      本地服务 sansan-core（Python）
docs/        架构、协议、第三方服务、排查
tools/       样音生成、端到端测试
```

## 开发

```bash
# 服务端单元测试
cd server && python -m pytest

# 端到端测试：先启动本地服务，再运行（需要本机有 Chrome）
cd tools/e2e && npm install
node run.mjs --mode=auto
```

## 文档

- [架构说明](docs/architecture.md)
- [WebSocket 协议](docs/protocol.md)
- [接入第三方服务 / 新增模型](docs/providers.md)
- [排查](docs/troubleshooting.md)
- [贡献指南](CONTRIBUTING.md)

## 已知限制

- 只支持 YouTube 的观看页、直播页和嵌入播放器。
- 只支持英语、俄语译成简体中文。
- 字幕比语音晚 1–3 秒（取决于硬件）；翻译模型越快越准，纯 CPU 上翻译质量一般。
- 需要保持本地服务窗口开着。

## 许可

代码以 MIT 许可发布，见 [LICENSE](LICENSE)。模型各自适用其原始许可。
