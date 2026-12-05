# AGENTS.md

给在这个仓库里工作的 AI 编码代理看的说明。人类贡献者请看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 项目是什么

Chrome 扩展加本地 Python 服务：把 YouTube、Twitch 直播和视频里的英语、俄语实时翻译成中文字幕。语音识别和翻译默认都在本机运行，同时保留接入第三方服务的能力。

项目的中文正式名称是「33号翻译机」，英文名和代码标识是 Sansan（`sansan-core`）。

## 目录

| 路径 | 内容 |
|---|---|
| `extension/` | Manifest V3 扩展，原生 ES module，无需构建 |
| `server/` | 本地服务 `sansan-core`（Python，aiohttp + CTranslate2） |
| `tools/` | 样音与图标生成、端到端测试 |
| `docs/` | 架构、协议、第三方服务、排查 |

## 常用命令

```bash
# 服务端（Windows 用 .venv\Scripts\python.exe，macOS / Linux 用 .venv/bin/python）
cd server
python -m pytest                 # 单元测试，不需要模型
python -m sansan_core doctor     # 检查环境和模型
python -m sansan_core serve      # 启动本地服务（127.0.0.1:18765）

# 端到端（需要本地服务在运行；首次先 npm install）
cd tools/e2e
node run.mjs --mode=auto         # 自检页，不访问外网
node run.mjs --mode=tab-sim      # 离屏采集链路
node site.mjs --url=<YouTube 或 Twitch 页面> --quiet   # 真实站点
```

## 动手前要知道的

- **两种采集方式**：`tab`（`chrome.tabCapture`，默认，必须由用户手势触发）和 `element`（`video.captureStream()`，备用）。「自动」模式下前者失败会退回后者。
- **WebSocket 只在 offscreen 文档里**：内容脚本受页面 CSP 限制连不了本机服务；offscreen 文档也发不了消息给内容脚本，所以事件经 service worker 转发。
- **配置合并顺序**：默认值 ← `server/config.json` ← 环境变量 `SANSAN_*` ← 命令行。
- **字幕事件格式**见 [docs/protocol.md](docs/protocol.md)，不要随意改字段。

## 常见任务改哪里

| 任务 | 位置 |
|---|---|
| 支持一个新站点 | `extension/manifest.json`（matches、host_permissions、web_accessible_resources）、`background.js` 的 `isSupportedUrl`、`lib/content-main.js` 的 `findPlayer` |
| 新增语音识别或翻译后端 | `server/sansan_core/asr/`、`mt/`：实现基类，在各自的 `__init__.py` 注册；同步更新 `docs/providers.md` |
| 新增或更换模型 | `server/sansan_core/models.py` |
| 字幕样式与显示 | `extension/content/content.css`、`extension/lib/overlay.js` |
| 界面文案 | `extension/_locales/zh_CN/`、`extension/_locales/en/` |
| 断句、草稿字幕、翻译时机 | `server/sansan_core/pipeline.py` |

## 硬性约束

- **不要提交**模型、虚拟环境、本地配置、依赖目录和截图：`server/models/`、`server/.venv/`、`server/config.json`、`node_modules/`、`tools/e2e/shots/` 已在 `.gitignore`。
- **API key 只放服务端**，不要进入扩展。本地服务只监听 `127.0.0.1`，并拒绝来自网页的 WebSocket 连接。
- **不在真实视频站点上截图**，会有内容安全问题。`site.mjs` 因此不截图；`run.mjs` 的截图必须显式加 `--shots`。
- **只访问用户要求的站点**。跑 `site.mjs` 前确认目标页面是公开、普通的直播或视频，并用 `--quiet` 避免把直播内容打印出来。
- **Git**：提交信息用 Conventional Commits，一次提交只做一件事；不改 git config，不 force push，不跳过 hooks。

## 改完怎么验证

1. `cd server && python -m pytest`
2. 启动本地服务，跑 `node run.mjs --mode=auto`，涉及离屏采集时再跑 `--mode=tab-sim`
3. 改了站点支持或采集方式：用 `node site.mjs` 在对应站点跑一次
4. 改了文档：确认 README 和 `docs/` 里的链接与命令仍然正确
