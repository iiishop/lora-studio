import unittest, tempfile, json
from pathlib import Path
from lora_studio.core import studio_core as c


class Looks(unittest.TestCase):
    def test_export(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = c.preset("角色", 2)
            cfg.update(trigger="janus", prompt="standing", seed=21)
            item = c.ingest(c.ROOT / "data/smoke/b_window_portrait.png", "角色")
            a = dict(
                item,
                outfit="school uniform",
                parts=["navy tie"],
                caption="janus, school uniform, standing",
            )
            b = dict(item, outfit="witch", parts=[], caption="janus2, in a garden")
            run = Path(d) / "run"
            cmd = c.prepare(run, [a, b], cfg)
            texts = [p.read_text("utf8") for p in sorted(run.rglob("*.txt"))]
            self.assertEqual(
                texts,
                ["janus, school uniform, navy tie, standing", "janus, witch, janus2, in a garden"],
            )
            self.assertEqual(a["caption"], "janus, school uniform, standing")
            self.assertFalse(any(s.startswith("--network_weights") for s in cmd))
            self.assertEqual(len(json.loads((run / "prompts.json").read_text("utf8"))), 1)

    def test_variants(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = c.preset("服装", 1)
            cfg.update(
                trigger="janus",
                prompt="standing",
                preview_groups="school uniform\nwitch, tall hat\nwitch, tall hat",
            )
            item = c.ingest(c.ROOT / "data/smoke/b_window_portrait.png", "角色")
            item.update(caption="sitting", outfit="witch", parts=["tall hat"])
            run = Path(d) / "run"
            c.prepare(run, [item], cfg)
            rows = json.loads((run / "prompts.json").read_text("utf8"))
            self.assertEqual(
                [r["prompt"] for r in rows],
                ["janus, school uniform, standing", "janus, witch, tall hat, standing"],
            )
            self.assertEqual({r["seed"] for r in rows}, {42})
            self.assertEqual(
                c.sample_texts([item], dict(cfg, prompt="", preview_groups="")),
                ["janus, witch, tall hat, sitting"],
            )
            self.assertNotIn("sitting", c.sample_texts([item], dict(cfg, prompt=""))[0])
            for i in (0, 1):
                f = run / "sample" / f"moss_lora_000200_{i:02d}_20261212224632_42.png"
                f.parent.mkdir(exist_ok=True)
                f.touch()
                self.assertEqual(c.sample_file(run, "moss_lora", 200, i), f)

    def test_all_samples_verified(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            (path / "sample").mkdir()
            cfg = dict(name="looks", preview_groups="school uniform\nwitch", preview=True)
            images = [
                path / "sample" / f"looks_000005_{n:02}_20261213012200_42.png" for n in range(2)
            ]
            Image.new("RGB", (16, 16)).save(images[0])
            self.assertTrue(hasattr(c, "verify_previews"))
            with self.assertRaisesRegex(RuntimeError, "witch"):
                c.verify_previews(path, cfg, 5)
            images[1].write_bytes(b"broken")
            with self.assertRaisesRegex(RuntimeError, "witch"):
                c.verify_previews(path, cfg, 5)
            Image.new("RGB", (16, 16)).save(images[1])
            c.verify_previews(path, cfg, 5)
            c.verify_previews(path, dict(cfg, preview=False), 12)

    def test_warm(self):
        old = c.ROOT / "checks/20261212-224453/studio_check.safetensors"
        with tempfile.TemporaryDirectory() as d:
            cfg = c.preset("角色", 1)
            cfg.update(weights=str(old), rank=4, alpha=1, steps=2)
            item = c.ingest(c.ROOT / "data/smoke/b_window_portrait.png", "角色")
            cmd = c.prepare(Path(d) / "warm", [item], cfg)
            self.assertIn("--network_weights=" + str(old), cmd)
            self.assertIn("--max_train_steps=2", cmd)
            self.assertFalse(any(a.startswith("--resume") for a in cmd))
            for bad in [
                dict(base="Kromoss"),
                dict(rank=16),
                dict(alpha=2),
                dict(weights=str(old.with_suffix(".pt"))),
            ]:
                with self.assertRaises(ValueError):
                    c.prepare(Path(d) / "bad", [item], dict(cfg, **bad))

    def test_groups(self):
        p = Path("janus")
        self.assertEqual(
            c.folder_tags(p, p / "school uniform" / "navy tie+blazer" / "a.png"),
            ("school uniform", ["navy tie", "blazer"]),
        )
        self.assertEqual(c.folder_tags(p, p / "_base" / "img.jpg"), ("", []))
        a = dict(caption="outdoors", outfit="witch", parts=["cape", "bow"])
        b = dict(caption="indoors", outfit="school uniform", parts=["bow"])
        c.apply_tags([a, b], None, ["pin"], ["bow"])
        self.assertEqual(a["parts"], ["cape", "pin"])
        self.assertEqual(b["parts"], ["pin"])
        self.assertEqual(b["outfit"], "school uniform")
        c.apply_tags([a], "school uniform", [], [], replace=True)
        self.assertEqual(c.look(a), "school uniform")
        self.assertEqual(a["caption"], "outdoors")

