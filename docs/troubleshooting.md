# 排查

先看两个地方：本地服务窗口的日志，以及弹窗底部的「本地服务」状态。

| 现象 | 原因 | 处理 |
|---|---|---|
| 弹窗显示「本地服务 · 未运行」 | 服务没启动 | 运行 `start.bat`，保持窗口开着 |
| 启动时报「无法监听 127.0.0.1:18765」 | 端口被占用 | 关掉旧的窗口，或 `start.bat --port 18766`，并在选项页改服务地址 |
| 点「开始翻译」提示当前页面不是 YouTube 视频页 | 不在观看页 / 直播页 | 打开一个视频，或点提示里的「打开自检页」 |
| 快捷键 `Alt+Shift+S` 没反应 | 被其他扩展占用，或与 Windows 的输入法切换键冲突 | 直接点工具栏图标；或在 `chrome://extensions/shortcuts` 改成其他按键 |
| 播放器右上角一直是「正在连接本地服务…」 | 扩展连不上服务 | 确认服务窗口没有报错；选项页里点「测试连接」 |
| 连上了但没有字幕 | 标签页没有声音 | 检查播放器是否静音、标签页是否被静音 |
| 字幕一直停在草稿 | 说话没有停顿，且识别很慢 | 正常现象，句子说完或停顿后会定稿；也可能是显卡被占用，见下 |
| 字幕出现得很慢 | 模型在 CPU 上运行，或显卡被其他程序占用 | 看服务日志里的 `on cpu` / `GPU is busy`；关掉占显卡的程序后重启服务 |
| 标签页没有声音（tab 采集方式） | 离屏文档没能播放标签页音频 | 选项页把采集方式改成「视频元素」 |
| 模型下载失败 | 访问不了 huggingface.co | 服务会自动改用 `hf-mirror.com`；仍失败时设置 `HF_ENDPOINT` 为可访问的镜像 |
| 依赖安装失败 | PyPI 访问不了 | `start.bat` 会改用清华镜像重试；仍失败时设置 `PIP_INDEX_URL` |
| 改了 `config.json` 没有生效 | 服务还在用旧配置 | 重启本地服务 |

## 检查清单

```bash
# 1. 环境与模型是否就绪
cd server && .venv/Scripts/python -m sansan_core doctor   # Windows
cd server && .venv/bin/python -m sansan_core doctor       # macOS / Linux

# 2. 不经过浏览器，直接用样音跑一遍识别和翻译
python -m sansan_core transcribe ../tools/samples/sample_en.flac --lang en

# 3. 浏览器里访问
#    http://127.0.0.1:18765/health
```

## 仍然有问题

在 `chrome://extensions` 打开 Sansan 的「服务 worker」控制台和出错页面的控制台，把红色报错连同本地服务窗口的日志一起反馈。
