# common.py 의 "_decode = None" ~ robust_decode 함수 끝(sku_of 앞)을 이 내용으로 교체 (12/19)
_decode = None


def robust_decode(arr):
    """여러 전처리로 Code128 바코드를 읽는다. (문자열, 방법) 또는 (None, None)"""
    global _decode
    import numpy as np
    from PIL import Image
    if _decode is None:
        from pyzbar.pyzbar import decode, ZBarSymbol
        _decode = lambda im: decode(im, symbols=[ZBarSymbol.CODE128])   # Code128만 (DataBar 경고·오인식 방지)
    a = np.asarray(arr)
    if a.ndim == 3:
        a = a[:, :, :3].mean(axis=2)
    g = Image.fromarray(a.astype("uint8"))
    tries = [("원본", g), ("1/2 축소", g.resize((g.width // 2, g.height // 2)))]
    m = float(np.asarray(g).mean())
    tries.append(("이진화", g.point(lambda v: 255 if v > m * 0.8 else 0)))
    tries.append(("이진화+축소", tries[-1][1].resize((g.width // 2, g.height // 2))))
    for name, im in tries:
        r = _decode(im)
        if r:
            return r[0].data.decode("utf-8", "ignore").strip().upper(), name
    # 12/19: 전체 화면에서 실패하면 구역을 나눠 읽는다. 포장지 도안은 바코드 위에 작은 글씨·상자 테두리가
    # 있고 바코드(Code128 한 글자)가 짧아, 화면 전체로는 zbar가 막대를 못 찾는다(바코드만 자르면 읽힘).
    W, H = g.size
    for w in (0.5, 0.65, 0.8):                  # 구역 크기(화면 대비)
        for h in (0.4, 0.55, 0.7):
            for fx in (0.0, 0.5, 1.0):          # 구역 위치(왼·가운데·오른)
                for fy in (0.0, 0.5, 1.0):      # 구역 위치(위·가운데·아래)
                    x0, y0 = int(fx * (1 - w) * W), int(fy * (1 - h) * H)
                    r = _decode(g.crop((x0, y0, x0 + int(w * W), y0 + int(h * H))))
                    if r:
                        return r[0].data.decode("utf-8", "ignore").strip().upper(), f"구역 {w:.2f}x{h:.2f} ({fx:g},{fy:g})"
    return None, None
# common.py 의 "_decode = None" ~ robust_decode 함수 끝(sku_of 앞)을 이 내용으로 교체 (12/19)
_decode = None


def robust_decode(arr):
    """여러 전처리로 Code128 바코드를 읽는다. (문자열, 방법) 또는 (None, None)"""
    global _decode
    import numpy as np
    from PIL import Image
    if _decode is None:
        from pyzbar.pyzbar import decode, ZBarSymbol
        _decode = lambda im: decode(im, symbols=[ZBarSymbol.CODE128])   # Code128만 (DataBar 경고·오인식 방지)
    a = np.asarray(arr)
    if a.ndim == 3:
        a = a[:, :, :3].mean(axis=2)
    g = Image.fromarray(a.astype("uint8"))
    tries = [("원본", g), ("1/2 축소", g.resize((g.width // 2, g.height // 2)))]
    m = float(np.asarray(g).mean())
    tries.append(("이진화", g.point(lambda v: 255 if v > m * 0.8 else 0)))
    tries.append(("이진화+축소", tries[-1][1].resize((g.width // 2, g.height // 2))))
    for name, im in tries:
        r = _decode(im)
        if r:
            return r[0].data.decode("utf-8", "ignore").strip().upper(), name
    # 12/19: 전체 화면에서 실패하면 구역을 나눠 읽는다. 포장지 도안은 바코드 위에 작은 글씨·상자 테두리가
    # 있고 바코드(Code128 한 글자)가 짧아, 화면 전체로는 zbar가 막대를 못 찾는다(바코드만 자르면 읽힘).
    W, H = g.size
    for w in (0.5, 0.65, 0.8):                  # 구역 크기(화면 대비)
        for h in (0.4, 0.55, 0.7):
            for fx in (0.0, 0.5, 1.0):          # 구역 위치(왼·가운데·오른)
                for fy in (0.0, 0.5, 1.0):      # 구역 위치(위·가운데·아래)
                    x0, y0 = int(fx * (1 - w) * W), int(fy * (1 - h) * H)
                    r = _decode(g.crop((x0, y0, x0 + int(w * W), y0 + int(h * H))))
                    if r:
                        return r[0].data.decode("utf-8", "ignore").strip().upper(), f"구역 {w:.2f}x{h:.2f} ({fx:g},{fy:g})"
    return None, None





