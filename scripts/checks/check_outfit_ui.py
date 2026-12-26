import sys
from pathlib import Path

import tkinter as tk, time, tempfile, shutil, json, os
from tkinter import messagebox as mb
from PIL import ImageGrab
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio as su, studio_core as c


def run():
    errors = []
    mb.showerror = lambda *a, **kw: errors.append(a)

    def wait():
        until = time.monotonic() + 25
        while w.busy and time.monotonic() < until:
            w.update()
            time.sleep(0.04)
        w.update()
        assert not w.busy and not errors, errors

    def shot(name):
        w.update()
        time.sleep(0.2)
        w.update()
        if "shot" in sys.argv:
            f = Path("C:/Users/Administrator/AppData/Local/hermes/cache/scratch") / (name + ".png")
            ImageGrab.grab(window=w.winfo_id()).save(f)
            print(f)

    with tempfile.TemporaryDirectory(
        dir="C:/Users/Administrator/AppData/Local/hermes/cache/scratch"
    ) as tmp:
        prev = c.ROOT / "checks/20261212-224453"
        imgs = sorted((prev / "sample").glob("*.png"))
        p = Path(tmp)
        root = p / "looks"
        for j, group in enumerate(["school uniform", "witch/cape+hat", "witch/cape", "_base"]):
            f = root / group / f"look{j}.png"
            f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(imgs[j % 2], f)
            f.with_suffix(".txt").write_text("standing in a courtyard", encoding="utf8")
        w = su.Studio(p / "projects")
        w.geometry("1220x756+40+45")
        w.update()
        w.report_callback_exception = lambda typ, ex, tb: errors.append(str(ex))
        try:
            assert str(w.tree["selectmode"]) == "extended", "thumbnail rail must support multi-select"
            w.v["trigger"].set("janus")
            w.import_paths([root], grouped=True)
            wait()
            assert len(w.items) == 4
            ids = [str(i) for i, it in enumerate(w.items) if it.get("outfit") == "witch"]
            assert len(ids) == 2
            w.tree.selection_set(ids)
            w.tree.focus(ids[-1])
            w.update()
            w.nb.select(1)
            w.update()
            assert len(w.selected_items()) == 2
            w.assign_parts(["pin"], [])
            w.update()
            assert all("pin" in x["parts"] for x in w.selected_items())
            assert sum("hat" in x["parts"] for x in w.items) == 1
            w.undo_tags()
            w.update()
            assert all("pin" not in it.get("parts", []) for it in w.items)
            w.assign_outfit("winter")
            w.update()
            assert sum(it.get("outfit") == "winter" for it in w.items) == 2
            w.undo_tags()
            w.update()
            assert len(w.selected_items()) == 2
            w.assign_parts(["pin"], ["hat"])
            w.update()
            assert not any("hat" in x.get("parts", []) for x in w.items)
            assert all("pin" in x["parts"] for x in w.selected_items())
            w.v["preview_groups"].set("school uniform\nwitch, cape, pin")
            w.v["prompt"].set("standing")
            w.set_weights(prev / "studio_check.safetensors")
            w.update()
            assert w.v["rank"].get() == "4" and not w.auto.get()
            w.persist()
            project = w.project
            shot("looks_large")
            w.geometry("1050x660")
            w.update()
            shot("looks_small")

            def children(obj):
                for ch in obj.winfo_children():
                    yield ch
                    yield from children(ch)

            def popup():
                return next(ch for ch in w.winfo_children() if isinstance(ch, tk.Toplevel))

            def action(win, title):
                next(
                    ch
                    for ch in children(win)
                    if isinstance(ch, tk.Button) and str(ch.cget("text")) == title
                ).invoke()
                w.update()

            w.part_input.set("ribbon")
            action(w, "添加部件")
            assert all("ribbon" in it["parts"] for it in w.selected_items())
            next(ch for ch in children(w.part_rows) if ch.cget("text") == "ribbon").invoke()
            w.update()
            assert all("ribbon" not in it["parts"] for it in w.selected_items())
            assert all("pin" in it["parts"] for it in w.selected_items())
            action(w, "组合统计")
            popup().destroy()
            w.nb.select(2)
            w.update()
            shot("looks_preview")
            w.variant_dialog()
            w.update()
            win = popup()
            action(win, "清空")
            action(win, "全部")
            action(win, "保存组合")
            assert len(c.variants(w.values())) == 3
            w.v["preview_groups"].set("school uniform\nwitch, cape, pin")
            w.persist()
            w.nb.select(3)
            w.update()
            shot("looks_advanced")
            for tab in range(4):
                w.nb.select(tab)
                w.update()
                panel = w.nametowidget(w.nb.tabs()[tab])
                for ch in children(panel):
                    if isinstance(ch, (tk.Button, tk.Entry, tk.Checkbutton)) and ch.winfo_ismapped():
                        lim = panel.winfo_rooty() + panel.winfo_height()
                        bottom = ch.winfo_rooty() + ch.winfo_height()
                        assert bottom <= lim + 1, (str(ch), bottom - lim)
                    if isinstance(ch, (tk.Button, tk.Entry, tk.Checkbutton)) and not isinstance(
                        ch.master.master, tk.Canvas
                    ):
                        if isinstance(ch, tk.Button) and ch.cget("text") in (
                            "打开项目目录",
                            "仅导出训练集与配置",
                            "保存组合",
                            "预览组合 · 2",
                        ):
                            assert ch.winfo_ismapped() and ch.winfo_height() >= 25, (
                                ch.cget("text"),
                                ch.winfo_height(),
                            )
                    if isinstance(ch, tk.Entry) and str(ch.cget("textvariable")) == str(w.v["cfg"]):
                        assert ch.winfo_ismapped() and ch.winfo_height() >= 25, (
                            "CFG clipped",
                            ch.winfo_height(),
                        )
            sources = sorted((c.ROOT / "checks").glob("looks-*/teapot_variants.safetensors"))
            if sources:
                shutil.copytree(sources[-1].parent, project.parent / "runs" / "check")
                w.gallery()
                w.update()
                win = popup()
                boxes = [
                    ch
                    for ch in children(win)
                    if isinstance(ch, su.ttk.Combobox) and len(ch["values"]) == 2
                ]
                assert len(boxes) == 2 and [b.current() for b in boxes] == [0, 1]
                assert len([ch for ch in children(win) if getattr(ch, "image", None)]) == 2
                boxes[0].current(1)
                boxes[0].event_generate("<<ComboboxSelected>>")
                w.update()
                win.destroy()
                print("two gallery preview choices PASS")
            w.new()
            w.update()
            assert not w.v["weights"].get()
            w.load(project)
            w.update()
            assert w.v["weights"].get() and sum("pin" in x.get("parts", []) for x in w.items) == 2
            w.start(True)
            wait()
            run = w.last
            out = json.loads((run / "prompts.json").read_text("utf8"))
            assert [r["prompt"] for r in out] == [
                "janus, school uniform, standing",
                "janus, witch, cape, pin, standing",
            ]
            assert (
                len(
                    [
                        t
                        for t in run.rglob("*.txt")
                        if "janus, witch, cape, pin" in t.read_text("utf8")
                    ]
                )
                == 2
            )
            assert all(f.read_text("utf8") == "standing in a courtyard" for f in root.rglob("*.txt"))
            assert any(
                t.startswith("--network_weights=")
                for t in json.loads((run / "command.json").read_text("utf8"))
            )
            w.set_weights(None)
            w.persist()
            assert not w.v["weights"].get()
            assert not errors, errors
            print(
                "GUI PASS",
                len(out),
                "variants, project round trip, undo, grouped import, batch edit, warm start and export",
            )
        finally:
            w.destroy()


if __name__ == "__main__":
    run()

