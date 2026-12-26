import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio, studio_core as core
import os, time, tempfile, tkinter as tk, shutil, json
from PIL import ImageGrab
from tkinter import messagebox as mb

errors = []


def error(*args, **kwargs):
    errors.append(str(args))
    print("ERROR", args, flush=True)


mb.showerror = error
mb.showinfo = error
with tempfile.TemporaryDirectory() as tmp:
    w = studio.Studio(Path(tmp))
    w.report_callback_exception = lambda typ, ex, tb: error(typ, ex)
    w.geometry("1220x756+90+80")
    w.update()

    def wait():
        until = time.monotonic() + 70
        while w.busy and time.monotonic() < until:
            w.update()
            time.sleep(0.05)
        w.update()
        assert not w.busy and not errors, errors
        print(w.state_msg.get(), flush=True)

    def shot(win, slug):
        win.update()
        time.sleep(0.25)
        win.update()
        p = Path(os.environ["TMPDIR"]) / ("studio_" + slug + ".png")
        ImageGrab.grab(window=win.winfo_id()).save(p)
        print(p, flush=True)

    d = Path(tmp) / "in"
    d.mkdir()
    for _, _, img in core.version_files(core.ROOT / "checks/20261212-224453"):
        shutil.copy(img, d)
    w.import_paths([d])
    wait()
    assert len(w.items) == 2
    w.zoom(1.25)
    w.canvas.event_generate("<Button-1>", x=120, y=140)
    w.canvas.event_generate("<B1-Motion>", x=144, y=152)
    w.canvas.event_generate("<ButtonRelease-1>")
    w.update()
    assert w.items[0]["x"] > 0.5
    w.caption.insert("end", "A painted teapot.")
    w.persist()
    w.annotate(True)
    wait()
    assert all(it["caption"] for it in w.items)
    assert w.items[0]["caption"] == "A painted teapot."
    print(w.items[1]["caption"])
    w.tree.selection_set("1")
    w.update()
    shot(w, "main")
    w.start(True)
    wait()
    assert (w.last / "dataset.toml").exists()
    shutil.copytree(core.ROOT / "checks/20261212-224453", w.project.parent / "runs/zcheck")
    w.gallery()
    w.update()
    popup = next(x for x in w.winfo_children() if isinstance(x, tk.Toplevel))
    shot(popup, "gallery")
    boxes = [
        a
        for pair in popup.winfo_children()
        for pane in pair.winfo_children()
        for a in pane.winfo_children()
        if isinstance(a, studio.ttk.Combobox)
    ]
    print([x.get() for x in boxes])
    assert len(boxes) == 2 and "3" in boxes[1].get()
    popup.destroy()
    w.api_dialog()
    w.update()
    next(x for x in w.winfo_children() if isinstance(x, tk.Toplevel)).destroy()
    w.geometry("1050x660")
    w.update()
    shot(w, "small")
    w.new()
    w.update()
    w.destroy()
    assert not errors, errors
