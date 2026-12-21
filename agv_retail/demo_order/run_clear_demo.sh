#!/usr/bin/env bash
# 데모 한 방 실행 — 정리 + 장치 확인 + 데모 + (끝·중단 때) 자동 정리를 파일 하나로
# 기존 코드는 건드리지 않고 mosquitto_pub/sub 와 demo_order.py 만 부른다. 파이1 ~/agv_retail/demo_order 에서.
#
#   bash demo_clear.sh                        정리 → 장치 확인 → 데모(기본 인자) → 끝나면/Ctrl+C 로 끊겨도 정리
#   bash demo_clear.sh --items 1,2,3          데모 인자를 직접 줌 (--auto-qr · --agv-drive-only 등. 줄 땐 전부 직접 적기)
#   bash demo_clear.sh reset                  정리만 (중간에 끊은 뒤)
#   bash demo_clear.sh reset --stop-agv       정리 + AGV 에 STOP
#   bash demo_clear.sh check                  장치 확인만
#   bash demo_clear.sh status                 장치 status 보기
#   bash demo_clear.sh reset --agv-clear      정리 후 젯봇의 agv_clear.sh 까지 같이 실행 (ssh 로 젯봇에 접속, 환경 변수 JETBOT 필요)
#   bash demo_clear.sh reset --agv-clear=view|recover|return|stop   agv_clear.sh 모드 지정 (기본 auto)
#      예) JETBOT=<젯봇사용자>@192.168.0.32 bash demo_clear.sh reset --agv-clear
#      (agv_clear.sh 가 agv.py 를 끄므로 끝난 뒤 젯봇에서 bash agv_run.sh <영역> 으로 AGV 를 다시 켠다)
#
# 환경 변수: BROKER(기본 192.168.0.31) · DEMO_ARGS(기본 인자, 기본 "--items 1,2 --auto-qr")
# 실행:  bash demo_clear.sh ...   (또는 chmod +x demo_clear.sh 한 번 한 뒤 ./demo_clear.sh ...)
# 환경 변수: BROKER · DEMO_ARGS · JETBOT(젯봇 ssh 주소, --agv-clear 에 필요)
BROKER="${BROKER:-192.168.0.31}"
DEMO_ARGS_DEFAULT="${DEMO_ARGS:---items 1,2 --auto-qr}"
cd "$(dirname "$0")" || exit 1

command -v mosquitto_pub >/dev/null || { echo "mosquitto_pub 없음 → sudo apt install mosquitto-clients"; exit 1; }
if [ -f ./myvenv/bin/activate ]; then
  # shellcheck disable=SC1091
  source ./myvenv/bin/activate
else
  echo "(주의) ./myvenv 가 없음 — 현재 파이썬으로 실행. paho-mqtt 가 없으면 python3 -m venv myvenv 후 pip install paho-mqtt"
fi

show_status() {
  echo "── 장치 status (3초) ──"
  mosquitto_sub -h "$BROKER" -t 'retail/+/status' -v -W 3 2>/dev/null \
    | sed -E 's/"ts": [0-9]+, //; s/"seq": [0-9]+, //' | cut -c1-170
}

reset_all() {
  local stop_agv="$1" t
  echo "── 정리 시작 (브로커 $BROKER) ──"
  # 1. 남은 retained 주문 상태 전부 삭제 (픽업대가 옛 주문을 기억하지 않게)
  mapfile -t topics < <(mosquitto_sub -h "$BROKER" -t 'retail/order/+/status' -v -W 2 2>/dev/null | awk '{print $1}' | grep -E '^retail/order/[^/]+/status$' | sort -u)
  if [ "${#topics[@]}" -eq 0 ]; then
    echo "남은 주문 상태 없음"
  else
    for t in "${topics[@]}"; do
      mosquitto_pub -h "$BROKER" -r -n -t "$t" && echo "삭제: $t"
    done
  fi
  # 2. 픽업대 진행 중 주문 비우기 (pickup.py 가 꺼져 있으면 효과 없음 — 켜진 뒤 다시 ./demo_clear.sh reset)
  mosquitto_pub -h "$BROKER" -t retail/pi-pickup/cmd -m CLEAR && echo "픽업대 CLEAR 전송"
  # 3. 선택: AGV 정지
  if [ "$stop_agv" = "yes" ]; then
    mosquitto_pub -h "$BROKER" -t retail/agv-1/cmd -m "{\"cmd_id\":$(date +%s),\"cmd\":\"STOP\"}" && echo "AGV STOP 전송"
  fi
  sleep 1
  # 4. 결과 요약 + AGV·스테이션 경고
  local st
  st="$(mosquitto_sub -h "$BROKER" -t 'retail/+/status' -v -W 3 2>/dev/null)"
  echo "$st" | sed -E 's/"ts": [0-9]+, //; s/"seq": [0-9]+, //' | cut -c1-170
  echo "$st" | grep -q 'retail/pi-station/status.*"online"' || echo "⚠ pi-station 이 online 아님 → station.py 켜기"
  echo "$st" | grep -q 'retail/pi-pickup/status.*"online"'  || echo "⚠ pi-pickup 이 online 아님 → pickup.py 켜기"
  if echo "$st" | grep 'retail/agv-1/status' | tail -1 | grep -Eq 'PAUSED|FAULT|MOVING|WORKING'; then
    echo "⚠ AGV 가 IDLE 이 아님 → STOP/RESUME 또는 Jetson 에서 agv.py 재시작(README '데모를 중간에 끊었을 때')"
  fi
  echo "── 정리 끝 ──"
}

# --agv-clear[=모드] 는 어디에 적어도 되게 먼저 뽑아낸다
AGV_CLEAR=""; REST=()
for x in "$@"; do
  case "$x" in
    --agv-clear)   AGV_CLEAR="auto" ;;
    --agv-clear=*) AGV_CLEAR="${x#*=}" ;;
    *)             REST+=("$x") ;;
  esac
done
set -- "${REST[@]}"

run_agv_clear() {
  if [ -z "$JETBOT" ]; then
    echo "⚠ JETBOT 가 비어 있음 → JETBOT=<젯봇사용자>@192.168.0.32 bash demo_clear.sh reset --agv-clear"
    echo "  (또는 젯봇에서 직접: bash agv_clear.sh)"
    return 1
  fi
  [ -f ./agv_clear.sh ] || { echo "⚠ ./agv_clear.sh 가 이 폴더에 없음"; return 1; }
  echo "── 젯봇 AGV 정리 (agv_clear.sh $AGV_CLEAR @ $JETBOT) ──"
  REMOTE="$JETBOT" bash ./agv_clear.sh "$AGV_CLEAR"
}

case "$1" in
  reset)  reset_all "$([ "$2" = "--stop-agv" ] && echo yes || echo no)"
          [ -n "$AGV_CLEAR" ] && { run_agv_clear; exit $?; }
          exit 0 ;;
  check)  exec python3 demo_order.py --broker "$BROKER" --check-only ;;
  status) show_status; exit 0 ;;
esac

# 일반 실행: 정리 → 확인 → 데모 → (어떻게 끝나도) 정리
if [ -n "$AGV_CLEAR" ]; then
  echo "--agv-clear 는 reset 과 같이 쓰세요 (AGV 프로그램이 꺼져서 데모를 못 돌림): bash demo_clear.sh reset --agv-clear"
  exit 1
fi
reset_all no
trap 'echo; echo "(종료 — 자동 정리)"; reset_all no' EXIT
if [ "$#" -gt 0 ]; then
  python3 demo_order.py --broker "$BROKER" "$@" --clear-after
else
  # shellcheck disable=SC2086
  python3 demo_order.py --broker "$BROKER" $DEMO_ARGS_DEFAULT --clear-after
fi

