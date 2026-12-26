import sys
from pathlib import Path

import tempfile, time, json, tkinter as tk
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio as su, studio_core as c, binding


def walk(w):
    for child in w.winfo_children():
        yield child
        yield from walk(child)


def wait():
    end = time.monotonic() + 60
    while w.busy and time.monotonic() < end:
        w.update()
        time.sleep(0.05)
    w.update()
    assert not errors and not w.busy, errors


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    w = su.Studio(root / "projects")
    w.geometry("1020x650")
    errors = []
    w.report_callback_exception = lambda *a: errors.append(str(a))
    su.mb.showerror = lambda *a, **kw: errors.append(a)
    w.nb.select(1)
    w.update()
    assert w.structure.get() == "整套皮肤" and not w.part_panel.winfo_ismapped()
    w.v["trigger"].set("demo")
    im = c.ingest(c.ROOT / "data/smoke/b_window_portrait.png", "角色")
    w.add(
        [
            dict(
                im,
                caption="wearing a red coat, smiling in a garden",
                outfit="winter",
                parts=["glasses"],
            ),
            dict(im, caption="keep me", outfit="summer", parts=[]),
        ]
    )
    w.update()
    w.tree.selection_set("0")
    w.update()
    w.review_text()
    w.update()
    next(x for x in walk(w) if isinstance(x, tk.Button) and x.cget("text") == "应用精简").invoke()
    w.update()
    assert w.final_line.cget("text") == "demo, winter, red coat, smiling, in a garden", w.final_line.cget(
        "text"
    )
    back = next((w.project.parent / "标注备份").glob("*/project.json"))
    assert "red coat" in back.read_text("utf8")
    su.mb.askyesno = lambda *a, **k: False
    w.annotate("all")
    assert not w.busy and w.items[1]["caption"] == "keep me"
    su.mb.askyesno = lambda *a, **k: True
    w.annotate("selected")
    wait()
    print("BLIP", w.final_line.cget("text"))
    assert w.items[1]["caption"] == "keep me" and "glasses" not in w.final_line.cget("text")
    w.annotate("all")
    wait()
    assert w.items[1]["caption"] != "keep me"
    for kind in ["物件", "角色", "服装"]:
        w.v["kind"].set(kind)
        w.switch()
        w.update()
        print(kind, w.structure.get())
    assert w.structure.get() == "完整套装"
    w.structure.current(2)
    w.structure.event_generate("<<ComboboxSelected>>")
    w.update()
    assert w.part_panel.winfo_ismapped()
    assert "glasses" in w.final_line.cget("text")
    buttons = [x for x in walk(w.part_rows) if isinstance(x, tk.Checkbutton)]
    print([(x.cget("text"), x.winfo_width(), x.winfo_height()) for x in buttons])
    assert len(buttons) >= 6
    w.persist()
    w.load(w.project)
    w.update()
    assert w.structure.get() == "完全模块化"
    print(w.structure.winfo_width(), w.policy_box.winfo_width(), w.part_canvas.winfo_height())
    assert not errors, errors
    w.destroy()
    print("policy GUI PASS")
