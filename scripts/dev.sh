#!/usr/bin/env bash
# dev.sh —— 开发实例按端口精确启停，避免多 Agent 并行时互相误杀。
#
# 用法：
#   ./scripts/dev.sh status            # 看端口归属与健康状态
#   ./scripts/dev.sh start             # 起实例（已在跑则跳过）
#   ./scripts/dev.sh stop              # 只停属于本端口的 uvicorn
#   ./scripts/dev.sh restart           # 停 + 起，用于加载新代码/新迁移
#   PORT=3003 ./scripts/dev.sh start   # 换端口
#   DATABASE_DIR=C:/tmp/x ./scripts/dev.sh start   # 换隔离库
#
# 安全规则（这条最重要）：
#   只在「该 PID 的命令行确实是 uvicorn 且端口匹配」时才动手，
#   端口被别的进程占用时直接报错退出，绝不按进程名批量杀。
set -uo pipefail

PORT="${PORT:-3002}"
HOST="${HOST:-0.0.0.0}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN_DIR="$ROOT/.run"
PID_FILE="$RUN_DIR/dev-$PORT.pid"
LOG_FILE="$RUN_DIR/dev-$PORT.log"
PY="$ROOT/.venv/Scripts/python.exe"
mkdir -p "$RUN_DIR"

info() { printf '  %s\n' "$*"; }
die()  { printf '  ✗ %s\n' "$*" >&2; exit 1; }

# 占着该端口的 PID（只取 LISTENING）
port_pid() {
  netstat -ano 2>/dev/null \
    | grep -E "[:.]${PORT}[[:space:]]+.*LISTENING" \
    | awk '{print $NF}' | head -1
}

# 该 PID 的命令行
pid_cmd() {
  powershell -NoProfile -Command \
    "(Get-CimInstance Win32_Process -Filter \"ProcessId=$1\").CommandLine" \
    2>/dev/null | tr -d '\r'
}

# PID 是否确实是我们这条 uvicorn
owns() {
  local pid="$1" cmd
  [ -n "$pid" ] || return 1
  cmd="$(pid_cmd "$pid")"
  case "$cmd" in
    *uvicorn*"--port $PORT"*|*uvicorn*"--port=$PORT"*) return 0 ;;
    *) return 1 ;;
  esac
}

healthy() {
  curl -s -m 2 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/health" 2>/dev/null
}

cmd_status() {
  local pid; pid="$(port_pid)"
  if [ -z "$pid" ]; then
    info "端口 $PORT：空闲"
    return 1
  fi
  if owns "$pid"; then
    info "端口 $PORT：由 PID $pid 占用（uvicorn），健康码 $(healthy)"
    return 0
  fi
  info "端口 $PORT：被 PID $pid 占用，但**不是**本项目的 uvicorn"
  info "命令行：$(pid_cmd "$pid" | cut -c1-120)"
  info "拒绝操作。请人工确认该进程用途。"
  return 2
}

cmd_stop() {
  local pid; pid="$(port_pid)"
  if [ -z "$pid" ]; then
    info "端口 $PORT 已空闲，无需停止"
    rm -f "$PID_FILE"
    return 0
  fi
  if ! owns "$pid"; then
    info "拒绝停止：PID $pid 不是本项目的 uvicorn（端口被其他进程占用）"
    info "命令行：$(pid_cmd "$pid" | cut -c1-120)"
    return 2
  fi
  taskkill //PID "$pid" //F >/dev/null 2>&1
  sleep 1
  if [ -n "$(port_pid)" ]; then
    die "停止失败，端口 $PORT 仍被占用"
  fi
  rm -f "$PID_FILE"
  info "已停止 PID $pid（端口 $PORT）"
}

cmd_start() {
  local pid; pid="$(port_pid)"
  if [ -n "$pid" ]; then
    if owns "$pid"; then
      info "已在运行：PID $pid，健康码 $(healthy)"
      echo "$pid" > "$PID_FILE"
      return 0
    fi
    die "端口 $PORT 被 PID $pid 占用且不是本项目的 uvicorn，拒绝启动"
  fi
  [ -x "$PY" ] || die "找不到 $PY，检查 .venv 是否完整"

  cd "$ROOT" || die "无法进入 $ROOT"
  # 注意：Git Bash 的 nohup 对 Windows 原生进程不可靠，父会话结束时子进程可能被回收。
  # 因此本脚本适用于「会话内启停 + 端口归属校验」，长期常驻请用 scripts/dev.bat。
  nohup "$PY" -m uvicorn app.main:app --host "$HOST" --port "$PORT" \
    >"$LOG_FILE" 2>&1 &
  local newpid=$!
  echo "$newpid" > "$PID_FILE"

  local i code real
  for i in $(seq 1 15); do
    code="$(healthy)"
    if [ "$code" = "200" ]; then
      # Windows 下 $! 拿到的是启动器 PID，真正监听的是它的子进程。
      # 用 netstat 反查真实 PID 覆盖，保证 stop 时能精确命中。
      real="$(port_pid)"
      [ -n "$real" ] && echo "$real" > "$PID_FILE" && newpid="$real"
      info "已启动：PID $newpid（端口 $PORT），日志 $LOG_FILE"
      return 0
    fi
    sleep 1
  done
  info "启动超时，最近日志："
  tail -15 "$LOG_FILE" 2>/dev/null | sed 's/^/    /'
  die "PID $newpid 未在 15 秒内就绪"
}

case "${1:-status}" in
  start)   cmd_start ;;
  stop)    cmd_stop ;;
  restart) cmd_stop && cmd_start ;;
  status)  cmd_status ;;
  *)       die "用法：$0 {start|stop|restart|status}" ;;
esac
