"""telemetry — GOTO 실행 중(MOVING)에만 5Hz 로 좌우 제어값 발행"""
import time

from core import config, mqtt_io
from core.state import S


def loop(executor):
    dt = 1.0 / config.TELEMETRY_HZ
    while not executor.stopping:
        time.sleep(dt)
        tel, job = executor.tel, executor.job
        if tel and job and S["work_state"] == "MOVING":
            mqtt_io.telemetry(job.cmd_id, job.order_id, job.step_no, tel[0], tel[1])
