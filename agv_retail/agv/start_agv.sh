#!/usr/bin/env bash
# Run on the Jetson host after SSH (MobaXterm), not inside Jupyter.
# Usage: bash start_agv.sh [broker] [--view-lan]
set -euo pipefail

broker="${BROKER:-192.168.0.31}"
container="${AGV_CONTAINER:-jetbot_jupyter}"
view_bind=127.0.0.1
port="${AGV_VIEW_PORT:-8765}"
broker_seen=0

for arg in "$@"; do
    case "$arg" in
        --view-lan) view_bind=0.0.0.0 ;;
        -h|--help)
            printf '%s\n' 'Usage: bash start_agv.sh [broker] [--view-lan]' \
                'Default broker: 192.168.0.31. Default camera viewer: localhost only.' \
                'AGV_CONTAINER may override jetbot_jupyter.'
            exit 0 ;;
        -*) echo "Unknown option: $arg" >&2; exit 2 ;;
        *)
            if [ "$broker_seen" -ne 0 ]; then echo 'Only one broker address is allowed.' >&2; exit 2; fi
            broker="$arg"; broker_seen=1 ;;
    esac
done

if ! command -v docker >/dev/null 2>&1; then
    echo 'Run this script on the Jetson SSH host, not inside the Jupyter container.' >&2
    exit 1
fi
if docker info >/dev/null 2>&1; then
    DOCKER=(docker)
else
    DOCKER=(sudo docker)
fi

running=$("${DOCKER[@]}" inspect --format '{{.State.Running}}' "$container") || {
    echo "Container not found: $container. Check sudo docker ps -a." >&2
    exit 1
}
if [ "$running" != true ]; then
    echo "Container is stopped: $container. Start it normally, then retry." >&2
    exit 1
fi

printf 'AGV container: %s\nMQTT broker: %s:1883\n' "$container" "$broker"
echo 'Start condition: physically at zone 5, no basket, normal driving posture.'
echo 'Close any running AGV, recovery or camera notebook before starting.'
if [ "$view_bind" = 0.0.0.0 ]; then
    echo 'Warning: live camera uses LAN access. Use only on a trusted network.'
fi

tty_args=(-i)
if [ -t 0 ] && [ -t 1 ]; then tty_args=(-it); fi
exec "${DOCKER[@]}" exec "${tty_args[@]}" "$container" bash -c '
    set -euo pipefail
    broker="$1"
    export LANG=C.UTF-8
    export LC_ALL=C.UTF-8
    export PYTHONIOENCODING=utf-8
    export PYTHONPATH="/workspace/JETANK/SCSCtrl${PYTHONPATH:+:$PYTHONPATH}"
    export AGV_VIEW_BIND="$2"
    export AGV_VIEW_PORT="$3"

    cd /workspace/agv
    if [ ! -r run.sh ] || [ ! -r agv.py ]; then
        echo "Missing /workspace/agv/run.sh or agv.py" >&2; exit 1
    fi
    python3 -c "import sys, paho.mqtt.client; from scservo_sdk import PortHandler, PacketHandler; print(\"SDK/MQTT OK; output={}, filesystem={}\".format(sys.stdout.encoding, sys.getfilesystemencoding())); assert sys.stdout.encoding.lower().replace(\"-\",\"\") == \"utf8\" and sys.getfilesystemencoding().lower().replace(\"-\",\"\") == \"utf8\""

    python3 - "$broker" <<\PY
import socket, sys
try:
    with socket.create_connection((sys.argv[1], 1883), 5):
        print("MQTT TCP reachable")
except OSError as e:
    sys.exit("MQTT broker unreachable: {}".format(e))
PY

    mkdir -p logs
    logfile="logs/operation-$(date +%Y%m%d-%H%M%S)-$$.log"
    echo "Text log: /workspace/agv/$logfile"
    echo "Running existing production AGV. Ctrl+C to stop."
    # No simulator, no test MQTT publishing, no image capture or recording here.
    bash ./run.sh "$broker" 2>&1 | tee "$logfile"
' bash "$broker" "$view_bind" "$port"
