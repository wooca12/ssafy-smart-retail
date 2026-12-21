#!/usr/bin/env python3
"""픽업대 OLED (SSD1306 128x64) 드라이버 — 라이브러리 없이 spidev / smbus 로 직접 그린다.

키트 OLED = Waveshare 0.96inch OLED (B) (임베디드Firmware Day4에서 SPI로 쓴 모듈, SSD1306 128x64, 위 16줄 노랑 · 아래 파랑)
  - 기본은 4선 SPI (핀 7개: VCC GND DIN CLK CS DC RES)  ← 추천 (납땜 없이 바로)
  - 뒷면 0Ω 저항을 옮기면 I2C (핀 4개처럼 VCC GND SDA(DIN) SCL(CLK)) — 4핀짜리 다른 모듈이면 --oled i2c

배선 (BCM / 물리 핀) — 픽업대 파이 전용이라 다른 장치와 겹치지 않음
  SPI: VCC → 물리 17 (3.3V) · GND → 물리 20 · DIN → 물리 19 (GPIO10 MOSI) · CLK → 물리 23 (GPIO11 SCLK)
       CS → 물리 24 (GPIO8 CE0) · DC → 물리 22 (GPIO25) · RES → 물리 18 (GPIO24)
  I2C: VCC → 물리 1 (3.3V) · GND → 물리 9 · SDA → 물리 3 (GPIO2) · SCL → 물리 5 (GPIO3), 주소 0x3C

단독 시험:  python3 core/oled.py                 # SPI, 숫자 12 표시
            python3 core/oled.py --mode i2c
            python3 core/oled.py --text 우비      # 한글 (sudo apt install -y fonts-nanum 필요)
            python3 core/oled.py --frame          # 테두리·16줄 경계선 — 화면 끝이 잘리는지 확인
            python3 core/oled.py --yoff 4         # 화면이 위·아래로 밀려 보이면 줄 단위로 보정 (-8~8)

12/17 P1: 위 글자 윗부분·아래 글자 아랫부분이 잘려 보임 → 위·아래 여백(MARGIN)을 두고
          --frame 으로 실제 보이는 범위를 확인, 필요하면 --yoff 로 보정
"""
import os, threading, time
from PIL import Image

W, H = 128, 64
MARGIN_T, MARGIN_B = 3, 3   # 위·아래 여백 (모듈마다 끝 1~3줄이 가려질 수 있음)

EMOJI_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "emoji")
MIN_BIG = 20          # 큰 글씨(닉네임)가 이보다 작아져야 들어가면 줄이지 않고 오른쪽→왼쪽으로 흘림
SCROLL_STEP, SCROLL_SEC, SCROLL_GAP = 2, 0.08, 28

FONT_EN = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
FONT_KO = ["/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
           "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
           "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
           "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"]

INIT = [0xAE, 0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40, 0x8D, 0x14, 0x20, 0x00,
        0xA1, 0xC8, 0xDA, 0x12, 0x81, 0xCF, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6, 0xAF]


def _font(size, korean=False):
    from PIL import ImageFont
    for path in (FONT_KO if korean else []) + FONT_EN:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _has_korean(s):
    return any("가" <= ch <= "힣" or "ㄱ" <= ch <= "ㆎ" for ch in str(s))


def _fit(draw, text, max_w, max_h, start):
    """max_w·max_h 안에 들어가는 가장 큰 글꼴"""
    ko = _has_korean(text)
    size = start
    while size > 8:
        f = _font(size, ko)
        x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=f)
        if x1 - x0 <= max_w and y1 - y0 <= max_h:
            return f
        size -= 2
    return _font(8, ko)


def emoji_image(name, size):
    """assets/emoji/<name>.png (64x64 흑백 그림) → size×size 1비트 (디더링)"""
    from PIL import Image
    try:
        im = Image.open(os.path.join(EMOJI_DIR, name + ".png")).convert("L")
    except OSError:
        return None
    return im.resize((size, size), Image.LANCZOS).convert("1")


def _compose(top, big, bottom, emoji=None):
    """화면 틀 그리기 → (바탕 이미지, 가운데 줄 이미지, (가운데 줄 y, 높이))"""
    from PIL import Image, ImageDraw
    img = Image.new("1", (W, H), 0)
    d = ImageDraw.Draw(img)
    top_h = 16 - MARGIN_T - 1                      # 노랑 칸 안 (경계 1줄 비움)
    bot_h = 11
    bot_y = H - MARGIN_B - bot_h                   # 아래 글자 칸 시작
    if top:
        f = _fit(d, top, W - 2, top_h, top_h)
        x0, y0, x1, y1 = d.textbbox((0, 0), top, font=f)
        d.text(((W - (x1 - x0)) // 2 - x0, MARGIN_T + (top_h - (y1 - y0)) // 2 - y0), top, font=f, fill=1)
    if bottom:
        f = _fit(d, bottom, W - 2, bot_h, bot_h)
        x0, y0, x1, y1 = d.textbbox((0, 0), bottom, font=f)
        d.text(((W - (x1 - x0)) // 2 - x0, bot_y + (bot_h - (y1 - y0)) // 2 - y0), bottom, font=f, fill=1)
    area_top = 17
    area_h = (bot_y - 1 - area_top) if bottom else (H - MARGIN_B - area_top)
    line = Image.new("1", (1, area_h), 0)
    if big:
        ko = _has_korean(big)
        size = 44
        while True:
            f = _font(size, ko)
            x0, y0, x1, y1 = d.textbbox((0, 0), big, font=f)
            es = int(size * 0.8) if emoji else 0
            gap = 4 if emoji else 0
            tw = (x1 - x0) + gap + es
            if (tw <= W - 4 and y1 - y0 <= area_h) or size <= MIN_BIG:
                break
            size -= 2
        line = Image.new("1", (max(tw, 1), area_h), 0)
        ImageDraw.Draw(line).text((-x0, (area_h - (y1 - y0)) // 2 - y0), big, font=f, fill=1)
        if emoji and es:
            em = emoji_image(emoji, es)
            if em is not None:
                line.paste(em, (x1 - x0 + gap, (area_h - es) // 2))
    return img, line, (area_top, area_h)


class OLED:
    def __init__(self, mode="spi", dc=25, rst=24, spi_bus=0, spi_dev=0, i2c_bus=1, addr=0x3C, yoff=0):
        self.mode = mode
        self.io_lock = threading.Lock()
        self._anim_stop = None
        self.yoff = int(yoff) % H   # 표시 시작 줄 보정 (0xD3 display offset)
        if mode == "spi":
            import spidev
            from gpiozero import DigitalOutputDevice
            self.dc = DigitalOutputDevice(dc)
            self.rst = DigitalOutputDevice(rst, initial_value=True)
            self.spi = spidev.SpiDev()
            self.spi.open(spi_bus, spi_dev)
            self.spi.max_speed_hz = 8_000_000
            self.spi.mode = 0
            self.rst.off(); time.sleep(0.02); self.rst.on(); time.sleep(0.02)   # 하드웨어 리셋
        elif mode == "i2c":
            try:
                from smbus2 import SMBus
            except ImportError:
                from smbus import SMBus
            self.bus = SMBus(i2c_bus)
            self.addr = addr
        else:
            raise ValueError("mode = spi 또는 i2c")
        self._cmd(INIT)
        if self.yoff:
            self._cmd([0xD3, self.yoff])
        self.clear()

    # ---------- 저수준 ----------
    def _cmd(self, cmds):
        if self.mode == "spi":
            self.dc.off()
            self.spi.writebytes(list(cmds))
        else:
            for i in range(0, len(cmds), 16):
                self.bus.write_i2c_block_data(self.addr, 0x00, list(cmds[i:i + 16]))

    def _data(self, buf):
        if self.mode == "spi":
            self.dc.on()
            self.spi.writebytes2(buf)
        else:
            for i in range(0, len(buf), 16):
                self.bus.write_i2c_block_data(self.addr, 0x40, list(buf[i:i + 16]))

    def image(self, img):
        """PIL 이미지(128x64) → 화면"""
        import numpy as np
        a = (np.asarray(img.convert("1").resize((W, H)), dtype=np.uint8) & 1)   # (64,128) 0/1
        pages = a.reshape(8, 8, W)                                               # 페이지, 비트, x
        buf = np.zeros((8, W), dtype=np.uint8)
        for b in range(8):
            buf |= (pages[:, b, :] << b).astype(np.uint8)
        with self.io_lock:
            self._cmd([0x21, 0, W - 1, 0x22, 0, 7])
            self._data(bytes(buf.flatten()))

    def clear(self):
        self._stop_anim()
        with self.io_lock:
            self._cmd([0x21, 0, W - 1, 0x22, 0, 7])
            self._data(bytes(W * H // 8))

    def _stop_anim(self):
        if self._anim_stop is not None:
            self._anim_stop.set()
            self._anim_stop = None

    def close(self):
        try:
            self.clear()
            self._cmd([0xAE])
        except Exception:
            pass

    # ---------- 화면 틀 ----------
    def show(self, top="", big="", bottom="", emoji=None):
        """위(노랑 16줄) 작은 글씨 · 가운데 큰 글씨(+이모티콘) · 아래 작은 글씨.
        큰 글씨가 MIN_BIG 보다 작아져야 들어가면 가운데 줄만 오른쪽→왼쪽으로 흐른다."""
        self._stop_anim()
        base, line, area = _compose(top, big, bottom, emoji)
        if line.width <= W - 4:
            base.paste(line, ((W - line.width) // 2, area[0]))
            self.image(base)
            return
        stop = threading.Event()
        self._anim_stop = stop
        period = line.width + SCROLL_GAP

        def run():
            off = 0
            while not stop.is_set():
                frame = base.copy()
                strip = Image.new("1", (W - 4, area[1]), 0)
                for k in (0, 1):                               # 한 바퀴 돌아 다시 오른쪽에서 들어옴
                    strip.paste(line, (-off + k * period, 0))
                frame.paste(strip, (2, area[0]))
                try:
                    self.image(frame)
                except Exception:
                    return
                off = (off + SCROLL_STEP) % period
                stop.wait(SCROLL_SEC)
        threading.Thread(target=run, daemon=True).start()

    def frame(self):
        """화면 끝 확인용: 테두리 + 16줄 경계선 + 모서리 숫자"""
        from PIL import Image, ImageDraw
        img = Image.new("1", (W, H), 0)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W - 1, H - 1), outline=1)
        d.line((0, 16, W - 1, 16), fill=1)
        f = _font(10)
        d.text((3, 3), "0", font=f, fill=1)
        d.text((3, H - 13), "63", font=f, fill=1)
        d.text((40, 30), "FRAME", font=f, fill=1)
        self.image(img)


class NullOLED:
    """OLED가 없거나 열기 실패했을 때 — 화면 내용만 로그로"""
    mode = "none"

    def show(self, top="", big="", bottom="", emoji=None):
        print(f"[OLED] {top} | {big}{' ' + emoji if emoji else ''} | {bottom}", flush=True)

    def clear(self):
        pass

    def close(self):
        pass


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="spi", choices=["spi", "i2c"])
    ap.add_argument("--dc", type=int, default=25)
    ap.add_argument("--rst", type=int, default=24)
    ap.add_argument("--addr", default="0x3C")
    ap.add_argument("--text", default="12")
    ap.add_argument("--emoji", default="", help="이모티콘 이름 (assets/emoji/ 안: cat dog rabbit fox panda chick star heart clover frog)")
    ap.add_argument("--yoff", type=int, default=0, help="표시 시작 줄 보정 (화면이 밀려 보일 때, -8~8)")
    ap.add_argument("--frame", action="store_true", help="테두리 시험 화면")
    a = ap.parse_args()
    o = OLED(a.mode, dc=a.dc, rst=a.rst, addr=int(a.addr, 16), yoff=a.yoff)
    if a.frame:
        o.frame()
    else:
        o.show("PICKUP 1", a.text, "TAKE ALL ITEMS" if a.emoji else "SCAN QR", a.emoji or None)
        if a.emoji:
            time.sleep(15)            # 긴 닉네임이면 흐르는 모습을 볼 시간
    print("OLED에 표시함. Enter로 지우고 종료")
    try:
        input()
    finally:
        o.close()
