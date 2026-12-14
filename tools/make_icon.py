"""Generate assets/app.ico (multi-size) with Pillow. Run: python tools/make_icon.py"""
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 256
img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
for y in range(SIZE):                                   # vertical blue gradient inside a rounded square
    t = y / SIZE
    col = (int(76 - 30 * t), int(141 - 50 * t), int(255 - 40 * t), 255)
    d.line([(0, y), (SIZE, y)], fill=col)
mask = Image.new("L", (SIZE, SIZE), 0)
ImageDraw.Draw(mask).rounded_rectangle([8, 8, SIZE - 8, SIZE - 8], radius=56, fill=255)
img.putalpha(mask)
d = ImageDraw.Draw(img)
d.rectangle([62, 62, 194, 94], fill="white")           # a "T" built from two bars
d.rectangle([112, 62, 144, 196], fill="white")
out = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
out.parent.mkdir(exist_ok=True)
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("wrote", out)
