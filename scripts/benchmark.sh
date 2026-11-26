#!/usr/bin/env bash
# Hardware benchmarking helper script for CAM-3576Q38 streaming pipeline

set -euo pipefail

DURATION_SEC="${1:-30}"
OUT_FILE="benchmark_$(date +%Y%m%d_%H%M%S).log"

echo "=== CAM-3576Q38 Benchmark Profiler ===" | tee "$OUT_FILE"
echo "Profiling for $DURATION_SEC seconds..." | tee -a "$OUT_FILE"

# Find active FFmpeg and python streamer PIDs
PIDS=$(pgrep -d',' -f "(ffmpeg|app.py)" || true)

if [ -z "$PIDS" ]; then
    echo "No active ffmpeg or app.py process found. Start app.py first." | tee -a "$OUT_FILE"
    exit 1
fi

echo "Monitoring PIDs: $PIDS" | tee -a "$OUT_FILE"
echo "Timestamp, PID, %CPU, %MEM, Command" | tee -a "$OUT_FILE"

END_TIME=$((SECONDS + DURATION_SEC))
while [ $SECONDS -lt $END_TIME ]; do
    ps -p "$PIDS" -o pid,%cpu,%mem,comm --no-headers | while read -r pid cpu mem comm; do
        echo "$(date +%H:%M:%S), $pid, $cpu%, $mem%, $comm" | tee -a "$OUT_FILE"
    done
    sleep 2
done

echo "Profiling finished. Output saved to $OUT_FILE" | tee -a "$OUT_FILE"
