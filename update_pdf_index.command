#!/bin/zsh
set -u

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$ROOT_DIR/题库检索"
PYTHON_BIN="/Users/ningj/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
if [[ ! -x "$PYTHON_BIN" ]]; then PYTHON_BIN="$(command -v python3)"; fi

cd "$APP_DIR" || exit 1
"$PYTHON_BIN" build_index.py
status=$?
echo ""
if [[ $status -eq 0 ]]; then echo "更新完成。"; else echo "更新失败，请保留上方错误信息。"; fi
read -k 1 "?按任意键关闭…"
exit $status
