"""Turn docs/demo-frames/*.png (from frontend/e2e/demo-capture.ts) into docs/demo.gif.

Usage: python docs/make_gif.py
"""

from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
frames = sorted((HERE / "demo-frames").glob("*.png"))
if not frames:
    raise SystemExit("no frames: run frontend/e2e/demo-capture.ts first")

WIDTH = 360  # keeps the GIF small enough for a README
images = []
for f in frames:
    im = Image.open(f).convert("RGB")
    im = im.resize((WIDTH, round(im.height * WIDTH / im.width)), Image.LANCZOS)
    images.append(im.quantize(colors=128, method=Image.Quantize.MEDIANCUT))

out = HERE / "demo.gif"
images[0].save(out, save_all=True, append_images=images[1:], duration=700, loop=0, optimize=True)
print(f"{out} ({out.stat().st_size // 1024} KB, {len(images)} frames)")
