"""把某轮立绘拼成 2x4 一张图：python comfy_tachie_montage.py <round>"""
import json, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

PROJ = Path("F:/Program/MossTrain/projects/20261220-105233-288552")
rnd = sys.argv[1] if len(sys.argv) > 1 else "1"
skins = ["j_witch", "j_dancer", "j_school", "j_default", "j_bunny", "j_maid", "j_wed", "j_swimming"]
log = json.loads((PROJ / f"tachie_r{rnd}_log.json").read_text("utf8"))
by = {e["skin"]: e for e in log}
font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 26)
tw, th = 450, 600
sheet = Image.new("RGB", (tw * 4, (th + 34) * 2), (20, 20, 20))
dr = ImageDraw.Draw(sheet)
for i, sk in enumerate(skins):
    r, c = divmod(i, 4)
    x, y = c * tw, r * (th + 34)
    e = by.get(sk)
    dr.text((x + 8, y + 3), sk, fill=(255, 255, 255), font=font)
    if e and Path(e["path"]).exists():
        im = Image.open(e["path"]).convert("RGB")
        im.thumbnail((tw, th))
        sheet.paste(im, (x + (tw - im.width) // 2, y + 34 + (th - im.height) // 2))
out = PROJ / "立绘拼图"
out.mkdir(exist_ok=True)
p = out / f"r{rnd}.png"
sheet.save(p, quality=92)
print(p)
