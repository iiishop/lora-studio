import sys
from pathlib import Path

import tempfile, time, tkinter as tk
from PIL import ImageGrab
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio as su, studio_core as c
import toml, json

with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    w = su.Studio(root / "projects")
    w.geometry("1050x660")
    w.update()
    errors = []
    w.report_callback_exception = lambda *args: errors.append(str(args))
    su.mb.showerror = lambda *a, **kw: errors.append(str(a))
    f = next((c.ROOT / "checks/20261212-224453/sample").glob("*.png"))
    it = c.ingest(f, "物件")
    it.update(caption="An orange teapot sits on a wooden counter.", outfit="ceramic")
    w.add([it])
    w.update()
    w.v["trigger"].set("teapot")
    w.length_box.current(3)
    w.length_box.event_generate("<<ComboboxSelected>>")
    w.update()
    assert w.slot == "caption" and w.v["caption_mode"].get() == "混合"
    for k, v in [
        ("caption_short", "A teapot on the counter."),
        (
            "caption_long",
            "An orange teapot sits on a wooden counter. Sunlight enters from a window to the right. Soft shadows fall to the left.",
        ),
    ]:
        w.slot_buttons[k].invoke()
        w.update()
        w.caption.insert("1.0", v)
    w.slot_buttons["caption"].invoke()
    w.update()
    assert w.caption.get("1.0", "end-1c") == it["caption"]
    w.persist()
    w.load(w.project)
    w.update()
    assert (
        w.v["caption_mode"].get() == "混合"
        and w.items[0]["caption_short"] == "A teapot on the counter."
    )
    for btn in w.slot_buttons.values():
        assert btn.winfo_width() == btn.winfo_reqwidth()
    w.show_captions()
    w.update()
    top = next(n for n in w.winfo_children() if isinstance(n, tk.Toplevel))
    text = next(n for n in top.winfo_children() if isinstance(n, tk.Text)).get("1.0", "end")
    assert text.count("teapot, ceramic,") == 3
    top.destroy()
    w.start(True)
    end = time.monotonic() + 20
    while w.busy and time.monotonic() < end:
        w.update()
        time.sleep(0.05)
    assert not errors and not w.busy, errors
    print(next(w.last.rglob("*.txt")).read_text("utf8"))
    assert len(list(w.last.rglob("*.png"))) == 1
    w.destroy()
    print("3 fields persist, preview and export PASS")
