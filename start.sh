#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=============================================================="
echo "  抖音表情包转微信助手 · 纯本地开源版 (macOS / Linux)"
echo "=============================================================="

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "[错误] 未找到 python3，请先安装 Python 3.10+"
  exit 1
fi

"$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "[错误] 需要 Python 3.10 或更高版本"
  exit 1
}

if ! command -v ffmpeg >/dev/null 2>&1 && [ ! -x "$SCRIPT_DIR/bin/ffmpeg" ]; then
  echo "[提示] 尚未检测到 ffmpeg（动图转码必需）。"
  echo "       macOS: brew install ffmpeg"
  echo "       Ubuntu/Debian: sudo apt-get install -y ffmpeg"
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/2] 创建虚拟环境 .venv ..."
  "$PYTHON_BIN" -m venv ".venv"
fi

if ! ".venv/bin/python" -c "import fastapi, uvicorn, PIL, httpx, segno, dotenv" >/dev/null 2>&1; then
  echo "[2/2] 安装依赖 ..."
  ".venv/bin/python" -m pip install -r "requirements.txt"
fi

exec ".venv/bin/python" -m backend.main
