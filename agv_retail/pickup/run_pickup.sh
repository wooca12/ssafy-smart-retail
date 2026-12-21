#!/usr/bin/env bash
# 픽업대(pickup.py) 실행 — 라즈베리파이2(192.168.0.29)에서 폴더 이동 + 가상환경 + 실행을 한 번에
#
#   bash pickup_run.sh                     python3 pickup.py --broker 192.168.0.31
#   bash pickup_run.sh --kiosk             + LCD 화면(chromium --kiosk http://localhost:8080)도 같이 띄움 (파이2 데스크톱 세션에서)
#   bash pickup_run.sh --timeout 60        그 밖의 인자는 pickup.py 에 그대로 (--swap · --nocam --oled none 등)
# 화면 출력은 ~/logs/pickup.log 에도 쌓임 (데모 기록에 붙일 때: demo_order.py --attach-log pickup=~/logs/pickup.log)
# 끄기: Ctrl+C (--kiosk 로 띄운 크롬도 같이 닫힘)
#
# 환경 변수(바꿀 때만): DIR(기본 ~/agv_retail/pickup) · BROKER(기본 192.168.0.31) · LOGFILE(기본 ~/logs/pickup.log, NOLOG=1 이면 안 남김)
#                       DISPLAY(기본 :0) · URL(기본 http://localhost:8080)
DIR="${DIR:-$HOME/agv_retail/pickup}"
BROKER="${BROKER:-192.168.0.31}"
LOGFILE="${LOGFILE:-$HOME/logs/pickup.log}"
URL="${URL:-http://localhost:8080}"
KIOSK=0; ARGS=()
for x in "$@"; do [ "$x" = "--kiosk" ] && KIOSK=1 || ARGS+=("$x"); done

[ -d "$DIR" ] || { echo "폴더 없음: $DIR  (DIR=... bash pickup_run.sh)"; exit 1; }
cd "$DIR" || exit 1
[ -f ./pickup.py ] || { echo "$DIR 에 pickup.py 가 없음"; exit 1; }
if [ -f ./myvenv/bin/activate ]; then source ./myvenv/bin/activate; else echo "(주의) $DIR/myvenv 없음 — 현재 파이썬으로 실행"; fi

if pgrep -f "python3? .*pickup\.py" >/dev/null 2>&1; then
  echo "⚠ pickup.py 가 이미 켜져 있음 — 8080 포트·MQTT 연결이 겹침. 기존 것을 Ctrl+C 로 끄거나: pkill -f pickup.py"
  exit 1
fi

case " ${ARGS[*]} " in *" --broker "*) ;; *) ARGS=(--broker "$BROKER" "${ARGS[@]}") ;; esac

CHROME_PID=""
cleanup() { [ -n "$CHROME_PID" ] && kill "$CHROME_PID" 2>/dev/null; }
trap cleanup EXIT

if [ "$KIOSK" = "1" ]; then
  BROWSER="$(command -v chromium || command -v chromium-browser)"
  if [ -z "$BROWSER" ]; then
    echo "⚠ chromium 이 없음 — 화면은 건너뜀 (sudo apt install chromium)"
  else
    (   # pickup.py 가 8080 을 열 때까지 최대 30초 기다렸다가 크롬 실행
      for _ in $(seq 1 30); do curl -fs "$URL/state" >/dev/null 2>&1 && break; sleep 1; done
      DISPLAY="${DISPLAY:-:0}" exec "$BROWSER" --kiosk "$URL"
    ) &
    CHROME_PID=$!
    echo "→ 화면: $BROWSER --kiosk $URL (pickup.py 가 뜨면 자동 실행)"
  fi
fi

echo "→ $DIR : python3 -u pickup.py ${ARGS[*]}"
if [ "$NOLOG" = "1" ]; then
  python3 -u pickup.py "${ARGS[@]}"
else
  mkdir -p "$(dirname "$LOGFILE")"
  echo "===== $(date '+%F %T') pickup.py ${ARGS[*]} =====" >> "$LOGFILE"
  python3 -u pickup.py "${ARGS[@]}" 2>&1 | tee -a "$LOGFILE"
fi

