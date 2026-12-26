import json, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

LOG = Path("F:/Program/MossTrain/projects/20261220-105233-288552/inspect_v1_log.json")
OUT = Path("F:/Program/MossTrain/projects/20261220-105233-288552/巡检v1拼图")
OUT.mkdir(exist_ok=True)
log = json.loads(LOG.read_text("utf8"))
skins = []
for e in log:
    if e["skin"] not in skins:
        skins.append(e["skin"])
scenes = ["D", "E", "F"]
by = {(e["skin"], e["scene"]): e for e in log}
font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 26)
tw, th = 480, 640
per = 2
for si in range(0, len(skins), per):
    chunk = skins[si:si + per]
    sheet = Image.new("RGB", (tw * 3, (th + 36) * len(chunk)), (20, 20, 20))
    dr = ImageDraw.Draw(sheet)
    for r, sk in enumerate(chunk):
        for c, sc in enumerate(scenes):
            e = by.get((sk, sc))
            x, y = c * tw, r * (th + 36)
            dr.text((x + 8, y + 4), f"{sk}  scene {sc}", fill=(255, 255, 255), font=font)
            if e and Path(e["path"]).exists():
                im = Image.open(e["path"]).convert("RGB")
                im.thumbnail((tw, th))
                sheet.paste(im, (x + (tw - im.width) // 2, y + 36 + (th - im.height) // 2))
            else:
                dr.text((x + 30, y + 200), "(pending)", fill=(160, 160, 160), font=font)
    p = OUT / f"v1_part_{si//per+1}.png"
    sheet.save(p, quality=92)
    print(p)
