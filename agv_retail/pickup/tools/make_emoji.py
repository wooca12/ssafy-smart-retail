#!/usr/bin/env python3
"""OLED 이모티콘 그림 만들기 (12/17) — 개발 PC에서 한 번만 실행하면 assets/emoji/*.png 가 생긴다.
파이에는 결과 PNG 만 있으면 되므로 이모지 폰트(fonts-noto-color-emoji)는 설치할 필요 없다.
   python3 tools/make_emoji.py          # Noto Color Emoji 폰트가 있는 PC·리눅스에서
"""
import os
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
EMOJIS = {"cat": "🐱", "dog": "🐶", "rabbit": "🐰", "fox": "🦊", "panda": "🐼",
          "chick": "🐥", "star": "⭐", "heart": "❤️", "clover": "🍀", "frog": "🐸"}
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "emoji")

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    f = ImageFont.truetype(FONT, 109)
    for name, ch in EMOJIS.items():
        im = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((0, 0), ch, font=f, embedded_color=True)
        im = im.crop(im.getbbox())
        bg = Image.new("RGB", im.size, (0, 0, 0))
        bg.paste(im, mask=im.split()[3])                      # 검은 바탕에 얹어 흑백으로
        bg.resize((64, 64), Image.LANCZOS).convert("L").save(os.path.join(OUT, name + ".png"))
        print(name)
