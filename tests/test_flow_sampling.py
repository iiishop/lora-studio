import tempfile
import unittest
from pathlib import Path
import tomllib
from unittest.mock import patch

from lora_studio.core import studio_core as core
from test_opt import item


def config(**workflow):
    return dict(core.preset("角色", 3), trigger="hero", preview=False, workflow=workflow)


class Sampling(unittest.TestCase):
    def test_modal(self):
        import tkinter as tk
        from lora_studio.core import flow_sampling as flow
        from lora_studio.core import studio
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.busy, root.idx, root.items = "", 0, [item("A"), item("")]
        root.workflow = {"other": 9}
        root.caption_config = lambda: config(**root.workflow)
        saved = []
        root.sync = lambda: None
        root.persist = lambda: saved.append(True)
        w = flow.edit(root)
        root.update()
        self.assertIs(root.grab_current(), w)
        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)
        controls = list(widgets(w))
        detail, = [x for x in controls if isinstance(x, tk.Entry) and x.winfo_class() == "Entry"]
        group, repeat, ratio = [x for x in controls if x.winfo_class() == "TCombobox"]
        for widget, index in [(repeat, 2), (group, 1), (repeat, 3), (ratio, 4)]:
            widget.current(index)
            widget.event_generate("<<ComboboxSelected>>")
            root.update()
        detail.insert(0, "Blue bow.")
        save, = [x for x in controls if isinstance(x, tk.Button) and x["text"] == "保存"]
        with patch("tkinter.messagebox.showerror") as msg:
            save.invoke()
            msg.assert_called_once()
        self.assertFalse(saved)
        next(x for x in controls if isinstance(x, tk.Checkbutton)).invoke()
        save.invoke()
        self.assertEqual(saved, [True])
        self.assertEqual(root.workflow, {"other": 9, "repeats": {"A": 3, "": 4}, "label_percent": 75})
        self.assertEqual(root.items[0]["confirmed_detail"], "Blue bow.")
        self.assertNotIn("confirmed_detail", root.items[1])

    def test_summary(self):
        from lora_studio.core import flow_sampling as flow
        items = [dict(item("A"), region=[0, 0, 40, 40]), dict(item("A"), region=[40, 0, 80, 40]),
                 dict(item(""), ratio="3:2")]
        cfg = dict(config(repeats={"A": 2}, label_percent=75), batch=2, accum=2, steps=100, caption_mode="混合")
        text = flow.summary(items, cfg)
        for part in ["A：1 原图 · 2 行 × 2 = 4 抽 (80.0%)", "未分组", "3 批", "2 更新步", "12 候选", "100 步"]:
            self.assertIn(part, text)
        self.assertNotIn("没开纯标签", str(core.audit(items, cfg)))
        self.assertIn("没开纯标签", str(core.audit(items, dict(config(label_percent=0), label_line=True))))

    def test_export(self):
        items = [item("A"), item("a"), item("")]
        cfg = config(repeats={"A": 2, "": 3}, label_percent=25)
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp).resolve() / "run"
            core.prepare(run, items, cfg)
            ds, = tomllib.loads((run / "dataset.toml").read_text("utf8"))["datasets"]
            found = {}
            for subset in ds["subsets"]:
                self.assertTrue(subset["enable_multiline_caption"])
                for path in Path(subset["image_dir"]).glob("*.png"):
                    found[int(path.stem)] = subset["num_repeats"]
                    self.assertEqual(path.with_suffix(".txt").read_text("utf8").count(core.SEP), 3)
            self.assertEqual(found, {0: 2, 1: 1, 2: 3})
            for value in [0, 21, True, 1.2, "2"]:
                cfg["workflow"]["repeats"]["A"] = value
                with self.assertRaises(ValueError):
                    core.prepare(run.parent / "invalid", items, cfg)
                self.assertFalse((run.parent / "invalid").exists())

    def test_details(self):
        from lora_studio.core import flow_sampling as flow
        cfg = dict(config(label_percent=50), outfit_notes={"A": "private"})
        a = item("A")
        flow.confirm_detail(a, cfg, "Silver\nclasp.")
        a["caption"] = "Retagged"
        self.assertEqual(core.training_lines(a, cfg), ["hero, A, Retagged Silver clasp.", "hero, A"])
        for other in [item("A"), dict(a, x=.45), dict(a, region=[1, 2, 3, 4]), dict(a, path="b")]:
            self.assertNotIn("clasp", str(core.training_lines(other, cfg)))
        self.assertIn("重新确认", str(core.audit([dict(a, z=2)], cfg)))
        self.assertNotIn("clasp", str(core.training_lines(a, dict(cfg, res=768))))
        with self.assertRaises(ValueError):
            flow.confirm_detail(a, cfg, core.SEP)
        flow.confirm_detail(a, cfg, "")
        self.assertNotIn("confirmed_detail", a)

    def test_weighted(self):
        it = dict(item("A"), caption_short="smiling", caption_long="Looking at the sun.")
        for mode, n in [("中", 1), ("混合", 3)]:
            for pct in (25, 50, 75, 0):
                cfg = dict(config(label_percent=pct), caption_mode=mode, label_line=pct == 0)
                lines = core.training_lines(it, cfg)
                self.assertEqual(lines.count("hero, A") * 100, pct * len(lines))
                self.assertLessEqual(len(lines), 12)
                counts = [lines.count(x) for x in set(lines) - {"hero, A"}]
                self.assertEqual(len(counts), n)
                self.assertEqual(len(set(counts)), 1)
        for value in (30, True, "25", -1, 100):
            with self.assertRaises(ValueError):
                core.training_lines(it, config(label_percent=value))
        with self.assertRaises(ValueError):
            core.training_lines(item(""), dict(config(label_percent=25), trigger=""))
        with self.assertRaises(ValueError):
            core.training_lines(item("A", "hero, A"), config(label_percent=25))
        with self.assertRaises(ValueError):
            core.training_lines(dict(it, caption="smiling"), dict(config(label_percent=25), caption_mode="混合"))
