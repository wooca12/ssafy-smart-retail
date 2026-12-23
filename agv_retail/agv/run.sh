#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
export LANG=C.UTF-8
export LC_ALL=C.UTF-8
export PYTHONIOENCODING=utf-8
export PYTHONPATH="/workspace/JETANK/SCSCtrl${PYTHONPATH:+:$PYTHONPATH}"
broker="${BROKER:-192.168.0.31}"
if [[ $# -gt 0 ]]; then broker="$1"; shift; fi
exec python3 -u agv.py --full-order --zone 5 --broker "$broker" "$@"
