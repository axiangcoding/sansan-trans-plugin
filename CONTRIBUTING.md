# 贡献指南

AI 编码代理请先看 [agents.md](agents.md)。

## 开发环境

- Python 3.10–3.13，Node.js 18+（仅端到端测试需要），Chrome 116+
- 服务端：`cd server && python -m venv .venv && .venv/Scripts/pip install -r requirements.txt && .venv/Scripts/pip install pytest pytest-asyncio`
- 扩展无需构建，直接在 `chrome://extensions` 加载 `extension` 文件夹

## 测试

```bash
cd server && python -m pytest                      # 单元测试
cd tools/e2e && npm install && node run.mjs        # 端到端（先启动本地服务）
node run.mjs --mode=tab-sim                        # 离屏采集链路
node site.mjs --url=https://www.twitch.tv/<频道> --quiet   # 真实站点（YouTube / Twitch），不截图
```

`tools/make_samples.py` 重新生成样音（需要 `piper-tts`、`soundfile`），`tools/make_icons.py` 重新生成图标（需要 `pillow`）。

## 提交

- 一个提交只做一件事，提交信息用 [Conventional Commits](https://www.conventionalcommits.org/)：`feat: ...`、`fix: ...`、`docs: ...`。
- 改动服务端逻辑时补上或更新测试。
- 改动扩展后跑一遍端到端测试。

## 约定

- 代码注释和标识符用英文，用户界面文案放在 `extension/_locales/`，文档用中文。
- 新增模型或第三方服务见 [docs/providers.md](docs/providers.md)。
