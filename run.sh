#!/usr/bin/env bash
# kkbot 后台启停脚本
# - setsid 放入独立进程组，终端关闭后继续运行
# - stop 整组一起杀，不会留下 python 孤儿进程
# - 日志写到 ~/.kkbot/kkbot.log
set -u

PORT="${KKBOT_PORT:-8765}"
WORKDIR="/home/ubuntu/kkbot"
RUNDIR="$HOME/.kkbot"
PIDFILE="$RUNDIR/kkbot.pid"
LOGFILE="$RUNDIR/kkbot.log"

mkdir -p "$RUNDIR"

is_running() {
  [[ -f "$PIDFILE" ]] || return 1
  local pid; pid=$(cat "$PIDFILE" 2>/dev/null || true)
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

cmd_start() {
  if is_running; then
    echo "kkbot 已在运行 (pgid $(cat "$PIDFILE"))，如需重启请先 stop"
    return 0
  fi
  rm -f "$PIDFILE"
  cd "$WORKDIR"
  # setsid: 新会话/进程组，脱离终端；$! 即为进程组 leader 的 pid
  setsid uv run kkbot start --foreground --port "$PORT" >>"$LOGFILE" 2>&1 < /dev/null &
  local pid=$!
  echo "$pid" > "$PIDFILE"
  sleep 1.5
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "⚠️ 启动失败，查看日志: tail -50 $LOGFILE"
    rm -f "$PIDFILE"
    return 1
  fi
  # 等端口就绪（最多 ~5s）
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if ss -tln 2>/dev/null | grep -q ":$PORT "; then
      echo "✅ 已后台启动 (pgid $pid)，监听 $PORT"
      echo "   日志: $LOGFILE"
      echo "   查看: $0 status | $0 logs"
      return 0
    fi
    sleep 0.5
  done
  echo "⚠️ 进程在跑但 $PORT 还没监听，查看日志: tail -50 $LOGFILE"
}

cmd_stop() {
  if ! is_running; then
    echo "kkbot 未运行"
    rm -f "$PIDFILE"
    # 兜底：清掉占用端口的残留进程
    local stray
    stray=$(ss -tlnp 2>/dev/null | grep ":$PORT " | grep -oE 'pid=[0-9]+' | cut -d= -f2 | head -1 || true)
    if [[ -n "$stray" ]]; then
      echo "清理残留端口进程 pid $stray"
      kill "$stray" 2>/dev/null; sleep 1; kill -9 "$stray" 2>/dev/null
    fi
    return 0
  fi
  local pid; pid=$(cat "$PIDFILE")
  # 杀整个进程组（uv + python 子进程一起）
  kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null
  sleep 1
  if kill -0 "$pid" 2>/dev/null; then
    kill -9 -- "-$pid" 2>/dev/null || kill -9 "$pid" 2>/dev/null
    sleep 0.5
  fi
  rm -f "$PIDFILE"
  echo "✅ 已停止"
}

cmd_status() {
  if is_running; then
    local pid; pid=$(cat "$PIDFILE")
    echo "运行中 (pgid $pid)"
    if ss -tln 2>/dev/null | grep -q ":$PORT "; then
      echo "监听 $PORT 正常"
    else
      echo "⚠️ 进程在，但 $PORT 未监听（可能还在启动中或出错，看 logs）"
    fi
  else
    echo "未运行"
  fi
}

cmd_logs() {
  [[ -f "$LOGFILE" ]] || { echo "无日志文件: $LOGFILE"; exit 0; }
  tail -n 200 -f "$LOGFILE"
}

case "${1:-}" in
  start)   cmd_start ;;
  stop)    cmd_stop ;;
  restart) cmd_stop; cmd_start ;;
  status)  cmd_status ;;
  logs)    cmd_logs ;;
  *) echo "用法: $0 {start|stop|restart|status|logs}"
     echo "端口默认 $PORT，可用 KKBOT_PORT=9000 $0 start 覆盖"
     exit 1 ;;
esac
