#!/usr/bin/env bash
# 스테이션(station.py) 실행 — 라즈베리파이1(192.168.0.31)에서 폴더 이동 + 가상환경 + 실행을 한 번에
#
#   bash station_run.sh                    python3 station.py --broker 192.168.0.31
#   bash station_run.sh --nocam            인자를 주면 --broker 뒤에 그대로 덧붙임 (--broker 도 직접 주면 그 값 사용)
#   bash station_run.sh --disp 1,2 --lens2 28
# 화면 출력은 ~/logs/station.log 에도 쌓임 (데모 기록에 붙일 때: demo_order.py --attach-log station=~/logs/station.log)
# 끄기: Ctrl+C
#
# 환경 변수(바꿀 때만): DIR(기본 ~/agv_retail/station) · BROKER(기본 192.168.0.31) · LOGFILE(기본 ~/logs/station.log, NOLOG=1 이면 안 남김)
DIR="${DIR:-$HOME/agv_retail/station}"
BROKER="${BROKER:-192.168.0.31}"
LOGFILE="${LOGFILE:-$HOME/logs/station.log}"
[ -d "$DIR" ] || { echo "폴더 없음: $DIR  (DIR=... bash station_run.sh)"; exit 1; }
cd "$DIR" || exit 1
[ -f ./station.py ] || { echo "$DIR 에 station.py 가 없음"; exit 1; }
if [ -f ./myvenv/bin/activate ]; then source ./myvenv/bin/activate; else echo "(주의) $DIR/myvenv 없음 — 현재 파이썬으로 실행"; fi

if pgrep -f "python3? .*station\.py" >/dev/null 2>&1; then
  echo "⚠ station.py 가 이미 켜져 있음 — 두 개를 켜면 MQTT 연결이 서로 끊음. 기존 것을 Ctrl+C 로 끄거나: pkill -f station.py"
  exit 1
fi

ARGS=("$@")
case " ${ARGS[*]} " in *" --broker "*) ;; *) ARGS=(--broker "$BROKER" "${ARGS[@]}") ;; esac
echo "→ $DIR : python3 -u station.py ${ARGS[*]}"
if [ "$NOLOG" = "1" ]; then
  exec python3 -u station.py "${ARGS[@]}"
fi
mkdir -p "$(dirname "$LOGFILE")"
echo "===== $(date '+%F %T') station.py ${ARGS[*]} =====" >> "$LOGFILE"
python3 -u station.py "${ARGS[@]}" 2>&1 | tee -a "$LOGFILE"

