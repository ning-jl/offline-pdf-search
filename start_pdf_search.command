#!/bin/zsh
set -u

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$ROOT_DIR/题库检索"
BUNDLED_PY="/Users/ningj/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
BUNDLED_NODE="/Users/ningj/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
PYTHON_BIN="$BUNDLED_PY"
NODE_BIN="$BUNDLED_NODE"

if [[ ! -x "$PYTHON_BIN" ]]; then PYTHON_BIN="$(command -v python3)"; fi
if [[ ! -x "$NODE_BIN" ]]; then NODE_BIN="$(command -v node)"; fi

if [[ -z "${PYTHON_BIN:-}" || -z "${NODE_BIN:-}" ]]; then
  echo "缺少运行环境，请在 Codex 中重新运行本项目的安装流程。"
  read -k 1 "?按任意键退出…"
  exit 1
fi

cd "$APP_DIR" || exit 1
mkdir -p data/logs

echo "正在检查题库更新…"
"$PYTHON_BIN" build_index.py || {
  echo "索引更新失败，请保留本窗口中的提示。"
  read -k 1 "?按任意键退出…"
  exit 1
}

if /usr/bin/curl -fsS "http://127.0.0.1:8765/api/health" >/dev/null 2>&1 && /usr/bin/curl -fsS "http://127.0.0.1:3000/" >/dev/null 2>&1; then
  open "http://localhost:3000/"
  exit 0
fi

api_pid=""
web_pid=""
cleanup() {
  [[ -n "$web_pid" ]] && kill "$web_pid" >/dev/null 2>&1 || true
  [[ -n "$api_pid" ]] && kill "$api_pid" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM HUP

if ! /usr/bin/curl -fsS "http://127.0.0.1:8765/api/health" >/dev/null 2>&1; then
  "$PYTHON_BIN" server.py >>data/logs/api.log 2>&1 &
  api_pid=$!
fi

if ! /usr/bin/curl -fsS "http://127.0.0.1:3000/" >/dev/null 2>&1; then
  WRANGLER_LOG_PATH=.wrangler/wrangler.log "$NODE_BIN" node_modules/vinext/dist/cli.js start >>data/logs/web.log 2>&1 &
  web_pid=$!
fi

for attempt in {1..60}; do
  if /usr/bin/curl -fsS "http://127.0.0.1:8765/api/health" >/dev/null 2>&1 && /usr/bin/curl -fsS "http://127.0.0.1:3000/" >/dev/null 2>&1; then
    open "http://localhost:3000/"
    echo ""
    echo "题库检索已打开。请保留这个窗口；关闭窗口即可停止服务。"
    wait
    exit 0
  fi
  sleep 1
done

echo "启动超时，请查看 $APP_DIR/data/logs 中的日志。"
read -k 1 "?按任意键退出…"
exit 1
