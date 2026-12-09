#!/bin/bash
cd "$(dirname "$0")"
touch stop
sleep 1
pkill -f "python.*fish.py" 2>/dev/null
echo "已停止"
