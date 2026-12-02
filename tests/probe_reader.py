"""Not a test: prints what this system's text reader returns for drawn text at several sizes, so a
build log shows how it behaves. Run by the build."""
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, ".")
from openeve import platform as plat             # noqa: E402
from tests.test_platform import _font           # noqa: E402

LINES = ["Customs Office (Zaveral IV) [6th Armored Division]", "Reinforced until 2026.11.27 04:59:27",
         "A Route 34 Jumps", "Tama 0.3 < Isoma < The Citadel", "Keba 0.5 < Maal < Aridia", "Nourvukaiken 0.8 < Okela"]
for px in (11, 13, 16, 22):
    img = Image.new("RGB", (900, 40 + len(LINES) * (px + 14)), (10, 12, 16))
    d = ImageDraw.Draw(img)
    for i, t in enumerate(LINES):
        d.text((30, 20 + i * (px + 14)), t, fill=(225, 225, 225), font=_font(px))
    for grow in (1, 2, 3, 4):
        big = img.resize((img.width * grow, img.height * grow), Image.LANCZOS)
        try:
            got = [t for t, _ in plat.read_lines(big, min_height=0)]
        except Exception as e:
            got = [f"{type(e).__name__}: {e}"]
        print(f"text {px}px x{grow} ({px * grow}px): {got}")

from tests.test_platform import timer_read      # noqa: E402

for px in (10, 11, 12, 13, 14, 15, 16, 18, 20, 22):
    try:
        print(f"timer at {px}px: {timer_read(px)}")
    except Exception as e:
        print(f"timer at {px}px: {type(e).__name__}: {e}")

