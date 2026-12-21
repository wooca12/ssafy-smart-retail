#!/usr/bin/env python3
"""AGV(JETANK agv-1) MQTT 실행 파일.
  실장비:  python3 agv.py                   (브로커 192.168.0.31)
  PC 시험: python3 agv.py --sim --broker 127.0.0.1
  팔만 실장비: python3 agv.py --bus serial --drive sim
"""
import argparse, signal, threading, time

from core import config, mqtt_io, commands, telemetry
from core.config import log, topic
from core.executor import Executor
from core.state import set_state
from hw.arm import Arm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker", default=config.DEFAULT_BROKER, help="MQTT 브로커 IP (기본 파이1 192.168.0.31)")
    ap.add_argument("--port", type=int, default=config.DEFAULT_PORT)
    ap.add_argument("--user")
    ap.add_argument("--password")
    ap.add_argument("--sim", action="store_true", help="서보·주행 모두 모의(PC 시험) + retail/agv-1/sim 조작 토픽")
    ap.add_argument("--bus", choices=["serial", "sim"], help="서보 버스 (기본 serial, --sim 이면 sim)")
    ap.add_argument("--drive", choices=["jetank", "sim"], help="주행 (기본 jetank, --sim 이면 sim)")
    ap.add_argument("--serial-port", default="/dev/ttyTHS1")
    ap.add_argument("--zone", type=int, choices=range(6), help="시작할 때 AGV가 있는 영역(모를 때는 생략 = null)")
    ap.add_argument("--holding", action="store_true", help="바구니를 들고 시작")
    ap.add_argument("--no-check", action="store_true", help="영역·바구니 상태 조건 검사를 끔(벤치 시험용)")
    ap.add_argument("--goto-sec", type=float, default=3.0, help="모의 GOTO 소요 시간(초)")
    ap.add_argument("--arm-speed-x", type=float, default=1.0, help="팔 속도 배율(모의 시험 빠르게 보기용, 실장비는 1)")
    ap.add_argument("--drive-only", action="store_true", help="실주행 단독 시험: TEST 주문 GOTO만 허용")
    ap.add_argument("--road-dir", default="/workspace/final-pjt-1/road-following")
    ap.add_argument("--stop-file", default="v001.json")
    ap.add_argument("--full-order", action="store_true", help="Full order integration test (real hardware; start at zone 5 empty)")
    a = ap.parse_args()

    if time.time() < 1.7e9:
        log("경고: 시스템 시각이 이상함 — ts 가 틀어짐. Jetson 시각 동기화 확인")

    bus_kind = a.bus or ("sim" if a.sim else "serial")
    drive_kind = a.drive or ("sim" if a.sim else "jetank")
    if a.full_order:
        if (a.drive_only or a.sim or drive_kind != "jetank" or bus_kind != "serial"
                or a.zone != 5 or a.holding or a.no_check or a.arm_speed_x != 1.0):
            ap.error("--full-order requires real drive/serial, empty basket state, actual zone 5, normal arm speed")
    if drive_kind == "jetank":
        if not (a.drive_only or a.full_order) or a.sim or bus_kind != "serial" or a.zone is None or a.no_check:
            ap.error("Real driving requires --drive-only or --full-order, serial bus and actual zone; no-check forbidden")
    # RECOVERY_SHUTDOWN_V1
    import fcntl
    lock_file = open("/tmp/jetank-agv-hardware.lock", "a")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        raise RuntimeError("Another AGV/recovery process holds the lock")
    done = threading.Event()
    signal.signal(signal.SIGINT, lambda *x: done.set())
    signal.signal(signal.SIGTERM, lambda *x: done.set())
    bus = drive = ex = worker = None
    mqtt_started = False
    try:
        if bus_kind == "sim":
            from hw.servo_bus import SimBus
            bus = SimBus()
        else:
            from hw.servo_bus import SerialBus
            bus = SerialBus(a.serial_port)
        if drive_kind == "sim":
            from hw.drive import SimDrive
            drive = SimDrive(a.goto_sec)
        else:
            from hw.drive import JetankDrive
            drive = JetankDrive(bus, a.road_dir, a.stop_file,
                                connected=lambda: mqtt_io.mq["connected"], cancelled=done.is_set)

        if done.is_set():
            return
        set_state(zone=a.zone, holding=a.holding, publish=False)
        arm = Arm(bus)
        arm.speed_x = a.arm_speed_x
        ex = Executor(drive, arm, check_conditions=not a.no_check, full_order=a.full_order)
        if drive_kind == "jetank":
            mqtt_io.mq["reject_retained_cmd"] = True
        commands.hooks["executor"] = ex
        if a.sim:
            from hw import sim
            commands.hooks["sim"] = lambda text: sim.handle(text, drive, bus)
            mqtt_io.mq["extra_subs"] = [topic("sim")]

        worker = threading.Thread(target=ex.run_forever, daemon=True)
        worker.start()
        for fn in (commands.loop, lambda: telemetry.loop(ex)):
            threading.Thread(target=fn, daemon=True).start()
        if done.is_set():
            return
        mqtt_started = True
        mqtt_io.start(a.broker, a.port, a.user, a.password)


        log("AGV 시작 — 브로커 %s:%d (Ctrl+C 종료)" % (a.broker, a.port))
        done.wait()
    finally:
        log("종료 중")
        failures = []
        def cleanup(label, fn):
            try:
                fn()
                log("종료 완료", label)
            except BaseException as e:
                failures.append(label)
                log("종료 실패", label, repr(e))
        if ex is not None:
            cleanup("executor.shutdown", ex.shutdown)
        if drive is not None:
            cleanup("drive.stop", drive.stop)
        if worker is not None and worker.ident is not None:
            cleanup("worker.join", lambda: worker.join(timeout=5.0))
        if drive is not None:
            cleanup("drive.close", drive.close)
        if mqtt_started:
            cleanup("mqtt.stop", mqtt_io.stop)
        if worker is not None and worker.is_alive():
            failures.append("worker still alive")
            log("실행 스레드 종료 확인 실패 — 실장비 물리 정지 확인 필요")
        elif bus is not None:
            cleanup("bus.close", bus.close)
        lock_file.close()
        if failures:
            raise RuntimeError("AGV shutdown incomplete: {}".format(failures))


if __name__ == "__main__":
    main()
