# 33号翻译机

把 YouTube 和 Twitch 直播、视频里的英语、俄语实时翻译成中文字幕。语音识别和翻译都在你自己的电脑上完成，音频和文字不会离开本机。

A Chrome extension that turns English and Russian YouTube and Twitch streams into Chinese subtitles in real time, with speech-to-text and translation running on your own machine.

> 英文名和代码里的名字是 Sansan（`sansan-core`、`sansan-trans-plugin`）。

![自检页上的双语字幕](docs/images/player.png)

## 快速开始

1. **启动本地服务**：双击 `start.bat`（macOS / Linux 运行 `./start.sh`）。首次运行会准备 Python 环境并下载模型，窗口里能看到进度。
2. **加载扩展**：Chrome 打开 `chrome://extensions` → 右上角开启「开发者模式」→「加载已解压的扩展程序」→ 选择本仓库的 `extension` 文件夹。
3. **开始翻译**：打开一个 YouTube 或 Twitch 的直播或视频，点工具栏里的「33号翻译机」图标，按「开始翻译」（或按 `Alt+Shift+S`）。

几秒后，播放器下方就会出现中文字幕。

### 先用自检页试一下

不打开 YouTube 或 Twitch 也能验证整条链路：浏览器访问 <http://127.0.0.1:18765/dev/>，播放内置的英语或俄语样音，再点图标开始翻译。

## 它怎么工作

```
视频页面 ──音频──▶ Chrome 扩展 ──PCM──▶ 本地服务 ──▶ 中文字幕
                                          ├─ 语音识别：Whisper
                                          └─ 翻译：Qwen3（显卡）/ NLLB（纯 CPU）
```

说话时先显示草稿字幕，句子说完后定稿。更多细节见 [架构说明](docs/architecture.md)。

## 功能

- 实时双语字幕：中文为主、原文在上，可切换为仅中文
- 源语言自动识别，也可固定为英语或俄语
- 字号、字幕底部距离可调
- 本地服务断线后自动重连
- 可接入第三方服务（Ollama、OpenAI 兼容接口等），见 [接入第三方服务](docs/providers.md)

## 模型

服务启动时按机器自动选择，共三档。下表的占用是在一台 RTX 5080 上实测的。

| 机器配置 | 语音识别 | 翻译 | 占用 | 体验 |
|---|---|---|---|---|
| NVIDIA 显卡，空闲显存约 7.5 GB 以上 | Whisper large-v3-turbo（显卡） | Qwen3-4B-Instruct-2507 int8（显卡） | 显存约 7 GB | 最好：字幕比语音晚约 1 秒，译文自然 |
| NVIDIA 显卡，空闲显存 2.5–7.5 GB | Whisper large-v3-turbo（显卡） | NLLB-200-distilled-600M（CPU） | 显存约 2 GB，内存约 1 GB | 识别快，译文较生硬 |
| 没有显卡，或显卡被占用（玩游戏等） | Whisper small（CPU） | NLLB-200-distilled-600M（CPU） | 内存约 1 GB | 可用：晚 1–3 秒，译文一般 |

- 显卡模式下进程还会预留约 8 GB 的系统提交内存（物理内存占用很小）。内存或页面文件很小的机器请用后两档。
- 机器更弱时，在弹窗的「更多设置」里把识别模型改成 base 或 tiny：内存约 0.9 GB，识别错误会变多。
- 想要更好的译文又不想占显存，可以让翻译走本机的小模型服务（例如 Ollama），见 [接入第三方服务](docs/providers.md)。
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
node run.mjs --mode=auto                          # 自检页
node site.mjs --url=https://www.twitch.tv/<频道> --quiet   # 真实站点，不截图
```

## 二次开发

项目以 MIT 许可发布，欢迎 fork 后按自己的需要扩展。常见的两个方向：

- **接入更多平台**：在 `extension/manifest.json` 加域名，在 `background.js` 放行地址，在 `lib/content-main.js` 给出播放器容器，三处改完就能用。
- **接入更多模型或服务**：在 `server/sansan_core/asr/` 或 `mt/` 里实现一个 provider 并注册，接口和示例见 [接入第三方服务](docs/providers.md)。

改动前先看 [AGENTS.md](AGENTS.md)，它汇总了目录、命令和约束。

## 文档

- [架构说明](docs/architecture.md)
- [WebSocket 协议](docs/protocol.md)
- [接入第三方服务 / 新增模型](docs/providers.md)
- [排查](docs/troubleshooting.md)
- [贡献指南](CONTRIBUTING.md)
- [AI 代理说明](AGENTS.md)

## 已知限制

- 只支持 YouTube 的观看页、直播页和嵌入播放器，以及 Twitch 的频道页（直播）和录像页。
- 只支持英语、俄语译成简体中文。
- 字幕比语音晚 1–3 秒（取决于硬件）；翻译模型越快越准，纯 CPU 上翻译质量一般。
- 需要保持本地服务窗口开着。

## 许可

代码以 MIT 许可发布，见 [LICENSE](LICENSE)。开发者：axiangcoding。模型各自适用其原始许可。
