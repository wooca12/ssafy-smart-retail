# 픽업대 검출 연결 수정안 (미적용 — 확인 후 적용)

요청: MQTT 요청이 오면 바로 models/det640.onnx 로 웹캠1 비전 검사.
기존 파일은 그대로 두고, 아래 수정본·새 파일만 이 폴더에 있다. 적용하려면 같은 경로에 덮어쓴다.

| 파일 | 변경 |
|---|---|
| core/basket_det.py | **새 파일** — det640.onnx 로 프레임 3장 검출, 개수 중앙값, 박스, 검사 사진 저장(data/last_vision.jpg) |
| core/det_onnx.py | **새 파일** — onnxruntime 검출기 (basket_det 폴더의 것과 같음) |
| core/commands.py | `VISION_CHECK` 명령 추가 (텍스트 또는 JSON {"cmd":"VISION_CHECK","req_id":"abc"}) → event `VISION_RESULT` |
| core/basket_check.py | `--detector det` 분기 추가 (수령 확인 후 반복 검사에도 쓰고 싶을 때만) |
| core/config.py | 오류 코드 `E-PK-DET_NOT_READY` 문구 추가 |
| pickup.py | 옵션 `--det-model det640.onnx · --det-imgsz 640 · --det-conf 0.7 · --det-threads 4`, `--detector det` 선택지, 시작할 때 모델 미리 올림 |

기본 동작은 바뀌지 않는다: `--detector` 기본은 여전히 ai. VISION_CHECK 는 어떤 단계에서든 결과만 보고하고 수령 흐름·화면을 건드리지 않는다.

## 파이에서 쓰는 법
1. models/det640.onnx 두기 (이미 파이에 있음)
2. 수정본 6개 덮어쓰기 → `python3 -m py_compile pickup.py core/*.py && echo OK`
3. 실행 `python3 pickup.py` (수령 흐름도 검출로 하려면 `python3 pickup.py --detector det`)
4. 다른 터미널: `mosquitto_sub -h 192.168.0.31 -t 'retail/pi-pickup/#' -v`
5. 요청: `mosquitto_pub -h 192.168.0.31 -t retail/pi-pickup/cmd -m VISION_CHECK`
6. 응답(event): `{"type":"VISION_RESULT","empty":false,"items":2,"counts":[2,2,2],"boxes":[[x1,y1,x2,y2,점수],…],"conf":0.7,"imgsz":640,"ms":600,"model":"det640.onnx","req_id":null,…}`
   JSON 요청 `{"cmd":"VISION_CHECK","req_id":"abc"}` 이면 req_id 가 그대로 돌아온다.
