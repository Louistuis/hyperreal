#!/bin/bash
# Run one SeedVR2 upscale under a watchdog that kills it before the Mac runs out of memory.
# Usage: ./test-upscale.sh <input.png> <output.png> [extra mflux flags...]
[ -f "$(dirname "$0")/local.env" ] && . "$(dirname "$0")/local.env"
D="${HYPERREAL_DATA:-$HOME/Hyperreal/data}"
IN="$1"; OUT="$2"; shift 2
LOG="${OUT%.png}.log"
export HF_HOME="$D/hf" PYTHONUNBUFFERED=1
rm -f "$OUT"; START=$(date +%s)
"$D/env/bin/mflux-upscale-seedvr2" --model seedvr2-3b --image-path "$IN" --seed 7 --softness 0 \
  --output "$OUT" --low-ram --mlx-cache-limit-gb 4 "$@" > "$LOG" 2>&1 &
PID=$!; PEAK=0; PSWAP=0; WHY=""
while kill -0 $PID 2>/dev/null; do
  RSS=$(ps -o rss= -p $PID 2>/dev/null | awk '{print int($1/1024)}'); RSS=${RSS:-0}
  FOOT=$(footprint -p $PID 2>/dev/null | awk '/phys_footprint:/{v=$2; if($3=="GB")v*=1024; print int(v); exit}'); FOOT=${FOOT:-$RSS}
  SWAP=$(sysctl -n vm.swapusage | sed -E 's/.*used = ([0-9.]+)M.*/\1/' | cut -d. -f1); SWAP=${SWAP:-0}
  FREE=$(df -m ~ | tail -1 | awk '{print $4}')
  [ "$FOOT" -gt "$PEAK" ] && PEAK=$FOOT; [ "$SWAP" -gt "$PSWAP" ] && PSWAP=$SWAP
  if [ "$FOOT" -gt 11500 ]; then WHY="memory over 11.5 GB"
  elif [ "$SWAP" -gt 6500 ]; then WHY="swap over 6.5 GB"
  elif [ "$FREE" -lt 5000 ]; then WHY="disk under 5 GB"; fi
  if [ -n "$WHY" ]; then kill -9 $PID; break; fi
  sleep 2
done
wait $PID 2>/dev/null; CODE=$?
echo "exit=$CODE seconds=$(( $(date +%s)-START )) peak_memory=${PEAK}MB peak_swap=${PSWAP}MB stopped_by='${WHY}'"
tr '\r' '\n' < "$LOG" | grep -E 'it/s|s/it|Peak|ERROR|Error|Traceback' | tail -4 | cut -c1-200
