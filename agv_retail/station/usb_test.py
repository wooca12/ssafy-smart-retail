
#!/usr/bin/env python3
"""디스펜서1 USB 카메라 점검 (12/19): 프레임 1장 저장 + 바코드 읽기 + 오류 원인 출력.
사용: station 폴더에서  python3 usb_test.py   (station.py는 종료한 상태로)"""
import sys, time
from common import open_usbcam, robust_decode, sku_of, Lights, sharpness

dev = sys.argv[1] if len(sys.argv) > 1 else "auto"
lights = Lights([1])
try:
    lights.on(1)
    cap = open_usbcam(dev)
    ok_n, hits = 0, {}
    for i in range(20):
        ok, frame = cap.read()
        if not ok:
            continue
        ok_n += 1
        if i == 10:
            import cv2
            cv2.imwrite("usb_frame.jpg", frame)
            print("저장: usb_frame.jpg  크기", frame.shape, " 선명도", round(sharpness(frame), 1))
        code, how = robust_decode(frame)
        if code:
            hits[sku_of(code)] = hits.get(sku_of(code), 0) + 1
            if len(hits) == 1 and sum(hits.values()) == 1:
                print("첫 인식:", code, "방법:", how)
    print(f"읽힌 프레임 {ok_n}/20, 인식 결과 {hits or '없음'}")
    cap.release()
except Exception as e:
    print("오류:", type(e).__name__, e)
finally:
    lights.off(1)
    lights.close()

