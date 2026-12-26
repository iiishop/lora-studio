import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

LOG = Path("F:/Program/MossTrain/projects/20261220-105233-288552/inspect_log.json")
OUT = Path("F:/Program/MossTrain/projects/20261220-105233-288552/巡检拼图")
OUT.mkdir(exist_ok=True)
log = json.loads(LOG.read_text("utf8"))
skins = ["j_wc", "j_da", "j_sc", "j_de", "j_bn", "j_ma", "j_we", "j_sm"]
scenes = ["A", "B", "C"]
by = {(e["skin"], e["scene"]): e for e in log}
font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 26)
tw, th = 480, 640
for si in range(0, len(skins), 2):
    chunk = skins[si:si + 2]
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
    p = OUT / f"sheet_{si//2+1}.png"
    sheet.save(p, quality=92)
    print(p)
