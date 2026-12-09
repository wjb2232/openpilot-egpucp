#!/bin/bash
# orin 硬件/openpilot 监控面板 — 启动/停止/重启
#   start_orin_monitor.sh [start|stop|restart|status]   (默认 start)
# 面板: http://<box-ip>:5000   日志: /applog/op_logs/orin_monitor.log
# 警戒线: 环境变量 MON_ALARM_C (默认 100) 或编辑下面的 ALARM
ALARM="${MON_ALARM_C:-100}"
PORT=5000
P=/userdata/openpilot/tools
LOG=/applog/op_logs/orin_monitor.log
cmd="${1:-start}"
pid() { pgrep -f "[o]rin_monitor.py --host" ; }
case "$cmd" in
  start)
    if [ -n "$(pid)" ]; then echo "已在运行 pid=$(pid | paste -sd,)"; exit 0; fi
    mkdir -p "$(dirname "$LOG")"
    cd "$P" && setsid nohup /usr/bin/python3 "$P/orin_monitor.py" --host 0.0.0.0 --port "$PORT" --alarm "$ALARM" > "$LOG" 2>&1 < /dev/null &
    sleep 2
    if [ -n "$(pid)" ]; then echo "已启动 pid=$(pid | paste -sd,)  http://$(hostname -I 2>/dev/null | awk '{print $1}'):$PORT"; else echo "启动失败:"; tail -5 "$LOG"; exit 1; fi
    ;;
  stop)
    if [ -z "$(pid)" ]; then echo "未运行"; exit 0; fi
    kill $(pid) && sleep 1 && echo "已停止"
    ;;
  restart)
    "$0" stop; sleep 1; "$0" start
    ;;
  status)
    if [ -n "$(pid)" ]; then echo "运行中 pid=$(pid | paste -sd,) 监听: $(ss -ltn 2>/dev/null | grep -c ":$PORT ")"; else echo "未运行"; fi
    ;;
  *) echo "用法: $0 [start|stop|restart|status]"; exit 2
    ;;
esac
