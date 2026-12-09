#!/bin/bash
# 后台启动自动钓鱼（caffeinate 防止系统/显示器睡眠）
cd "$(dirname "$0")"
rm -f stop
if pgrep -f "python.*fish.py" >/dev/null; then echo "已经在跑了"; exit 0; fi
PY=./venv/bin/python; [ -x "$PY" ] || PY=python3
nohup caffeinate -dims "$PY" fish.py >> run.out 2>&1 &
echo $! > fish.pid
echo "已启动 pid=$(cat fish.pid)  日志: fish.log  停止: ./stop.sh"
