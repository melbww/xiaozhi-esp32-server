#!/bin/sh
# 兼容代理 :8002 -> :8003（临时，等固件 OTA 地址改成 :8003 后即可停用）
#
#   my_explorations/standalone/ota-proxy.sh start|stop|status|logs
#
# 仅转发 /xiaozhi/ota/，其余路径 404。

set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PID_FILE="$HERE/.ota-proxy.pid"
LOG_FILE="$HERE/ota-proxy.log"
PORT="${OTA_PROXY_PORT:-8002}"

is_running() {
    [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null
}

case "${1:-start}" in
    start)
        if is_running; then echo "already running (pid $(cat "$PID_FILE"), port $PORT)"; exit 0; fi
        OTA_PROXY_PORT="$PORT" nohup python3 "$HERE/ota-proxy.py" >>"$LOG_FILE" 2>&1 &
        echo $! > "$PID_FILE"
        sleep 1
        if is_running; then echo "started (pid $(cat "$PID_FILE")): http://0.0.0.0:$PORT/xiaozhi/ota/ -> :8003"; else
            echo "failed to start; see $LOG_FILE" >&2; rm -f "$PID_FILE"; exit 1; fi
        ;;
    stop)
        if is_running; then kill "$(cat "$PID_FILE")"; rm -f "$PID_FILE"; echo "stopped"; else echo "not running"; fi
        ;;
    status)
        if is_running; then echo "running (pid $(cat "$PID_FILE"), port $PORT)"; else echo "not running"; fi
        ;;
    logs)
        tail -n 50 -f "$LOG_FILE"
        ;;
    *)
        echo "usage: $0 {start|stop|status|logs}" >&2; exit 2 ;;
esac
