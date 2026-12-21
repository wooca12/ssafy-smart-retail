"""json 읽기 공통 함수 — UTF-8 이 아니면 cp949(윈도우 한글 기본)로 다시 읽는다.
예전 버전이 윈도우에서 cp949 로 쓴 manifest.json 도 그대로 읽힌다."""
import json


def load_json(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp949"):
        try:
            return json.loads(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return json.loads(raw.decode("utf-8", errors="replace"))
