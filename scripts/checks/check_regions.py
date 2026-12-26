import sys
from pathlib import Path

import tempfile, hashlib
from PIL import Image, ImageDraw
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio as su, studio_core as c

with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    f = root / "sample.png"
    im = Image.new("RGB", (900, 450), "red")
    draw = ImageDraw.Draw(im)
    draw.rectangle((300, 0, 599, 449), fill="green")
    draw.rectangle((600, 0, 899, 449), fill="blue")
    im.save(f)
    before = f.read_bytes()
    w = su.Studio(root / "projects")
    w.geometry("1050x660")
    w.update()
    w.add([dict(c.ingest(f, "物件"), outfit="sample", parts=["pin"], caption="original")])
    w.update()
    assert hasattr(w, "regions")
    ed = w.regions()
    w.update()
    ed.count.set("3")
    ed.resize_count()
    w.update()
    assert len(ed.boxes) == 3

    def drag(a, b, shift=False):
        for event, p in [("ButtonPress-1", a), ("B1-Motion", b), ("ButtonRelease-1", b)]:
            x, y = ed.screen(*p)
            ed.cv.event_generate(
                "<" + event + ">",
                x=round(x),
                y=round(y),
                state=(1 if shift else 0) | (256 if "Motion" in event else 0),
            )
            w.update()

    for i, (a, b) in enumerate(
        [((20, 20), (390, 430)), ((250, 35), (665, 430)), ((880, 420), (525, 15))]
    ):
        ed.select(i)
        drag(a, b, True)
    assert ed.boxes[0][2] > ed.boxes[1][0] and ed.boxes[1][2] > ed.boxes[2][0], ed.boxes
    ed.select(1)
    drag((450, 210), (465, 210))
    assert abs(ed.boxes[1][0] - 265) < 3, ed.boxes
    drag(ed.boxes[1][:2], (255, 30))
    assert abs(ed.boxes[1][0] - 255) < 3
    ed.apply()
    w.update()
    assert len(w.items) == 3 and all(it["parts"] == ["pin"] for it in w.items)
    for i in range(3):
        w.tree.selection_set(str(i))
        w.update()
        w.caption.delete("1.0", "end")
        w.caption.insert("1.0", f"crop {i}")
        w.persist()
    w.load(w.project)
    w.update()
    assert [it["caption"] for it in w.items] == ["crop 0", "crop 1", "crop 2"]
    ed = w.regions()
    w.update()
    assert len(ed.boxes) == 3
    ed.delete()
    ed.win.destroy()
    w.update()
    assert len(w.items) == 3
    c.prepare(root / "run", w.items, w.values())
    imgs = sorted((root / "run/data").rglob("*.png"), key=lambda p: p.name)
    assert len(imgs) == 3
    colors = []
    for p in imgs:
        with Image.open(p) as img:
            colors.append(img.getpixel((img.width // 2, img.height // 2)))
    assert colors == [(255, 0, 0), (0, 128, 0), (0, 0, 255)], colors
    assert f.read_bytes() == before
    print("PASS", colors, [it["region"] for it in w.items])
    w.destroy()
