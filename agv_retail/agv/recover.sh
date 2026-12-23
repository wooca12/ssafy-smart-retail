#!/bin/bash

cd /workspace/agv || exit 1

export LANG=C.UTF-8
export LC_ALL=C.UTF-8
export PYTHONIOENCODING=utf-8
export PYTHONPATH="/workspace/JETANK/SCSCtrl${PYTHONPATH:+:$PYTHONPATH}"

exec python3 -u recover_pose_v3.py --execute "$@"
