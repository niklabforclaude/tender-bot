#!/bin/bash
cd "$(dirname "$0")"
# Kill ALL instances, not just one
pgrep -f "main.py" | xargs kill -9 2>/dev/null
sleep 3
source venv/bin/activate
nohup python main.py > bot.log 2>&1 &
echo $! > bot.pid
sleep 3
tail -3 bot.log
