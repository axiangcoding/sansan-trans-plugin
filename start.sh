#!/usr/bin/env bash
# One-step launcher for the local service on macOS and Linux.
# First run: creates a Python environment, installs dependencies, downloads models.
set -euo pipefail
cd "$(dirname "$0")"

VENV_DIR="$PWD/server/.venv"
VENV_PY="$VENV_DIR/bin/python"

if [ ! -x "$VENV_PY" ]; then
  echo "[1/3] 首次运行：准备 Python 环境"
  if command -v uv >/dev/null 2>&1; then
    uv venv "$VENV_DIR" --python 3.12
  elif command -v python3 >/dev/null 2>&1 &&
    python3 -c 'import sys; raise SystemExit(0 if (3, 10) <= sys.version_info < (3, 14) else 1)'; then
    python3 -m venv "$VENV_DIR"
  else
    echo "没有找到 Python 3.10 - 3.13，请先安装 Python 3.12：https://www.python.org/downloads/" >&2
    exit 1
  fi
fi

echo "[2/3] 检查依赖"
if command -v uv >/dev/null 2>&1; then
  uv pip install --python "$VENV_PY" -r server/requirements.txt ||
    uv pip install --python "$VENV_PY" -r server/requirements.txt --index-url https://pypi.tuna.tsinghua.edu.cn/simple
else
  "$VENV_PY" -m pip install --disable-pip-version-check -r server/requirements.txt ||
    "$VENV_PY" -m pip install --disable-pip-version-check -r server/requirements.txt \
      -i https://pypi.tuna.tsinghua.edu.cn/simple
fi

# The server reads SANSAN_ASR_DEVICE / SANSAN_MT_DEVICE; skip the CUDA
# libraries when either one forces the CPU.
if command -v nvidia-smi >/dev/null 2>&1 &&
  [ "${SANSAN_ASR_DEVICE:-}" != "cpu" ] && [ "${SANSAN_MT_DEVICE:-}" != "cpu" ]; then
  echo "检测到 NVIDIA 显卡，安装 CUDA 运行库（首次约 2 GB）..."
  "$VENV_PY" -m pip install --disable-pip-version-check nvidia-cublas-cu12 nvidia-cudnn-cu12 ||
    echo "CUDA 运行库安装失败，服务将改用 CPU。" >&2
fi

echo "[3/3] 启动本地服务"
cd server
exec "$VENV_PY" -m sansan_core serve "$@"
