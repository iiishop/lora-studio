import unittest, tempfile, json, os, sys
from pathlib import Path
from PIL import Image, ImageDraw
from lora_studio.core import studio_core as core


class Studio(unittest.TestCase):
    def test_import(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "原图.png"
            im = Image.new("RGB", (1000, 500), "white")
            ImageDraw.Draw(im).rectangle((800, 140, 950, 340), fill="navy")
            im.save(p)
            p.with_suffix(".txt").write_text("A navy rectangle.", encoding="utf8")
            raw = p.read_bytes()
            item = core.ingest(p, "物件")
            self.assertEqual(item["caption"], "A navy rectangle.")
            item["ratio"] = "1:1"
            crop = core.render(im, item, 512)
            self.assertEqual(crop.size, (512, 512))
            self.assertGreater(item["x"], 0.6)
            self.assertEqual(crop.getpixel((400, 250)), (0, 0, 128))
            self.assertEqual(p.read_bytes(), raw)
            for size in (512, 768, 1024):
                for ratio in core.RATIOS:
                    item.update(x=-1, y=2, z=1.8, ratio=ratio)
                    box, dims = core.geometry(im.size, item, size)
                    self.assertTrue(0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 500)
                    self.assertTrue(all(v % 16 == 0 for v in dims))

    def test_local(self):
        from lora_studio.core import captions

        p = core.ROOT / "data/smoke/b_window_portrait.png"
        caption = captions.local(core.photo(p))
        print("BLIP:", caption)
        self.assertGreater(len(caption.split()), 2)
        body = captions.payload(core.photo(p), "vlm", "服装", "")
        self.assertEqual(body["model"], "vlm")
        self.assertTrue(
            body["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        )
        with self.assertRaises(ValueError):
            captions.endpoint("http://example.com/v1")

    def test_run(self):
        with tempfile.TemporaryDirectory() as d:
            item = core.ingest(core.ROOT / "data/smoke/b_window_portrait.png", "角色")
            cfg = core.preset("角色", 1)
            cfg.update(name="test", steps=5, every=2, trigger="mytoken", prompt="A ship.", preview=True)
            cmd = core.prepare(Path(d) / "trial", [item], cfg)
            self.assertIn("--save_every_n_steps=2", cmd)
            self.assertIn("--sample_every_n_steps=2", cmd)
            trial = Path(d) / "trial"
            self.assertTrue(next(trial.rglob("*.txt")).read_text(encoding="utf8").startswith("mytoken"))
            self.assertEqual(
                json.loads((trial / "prompts.json").read_text(encoding="utf8"))[0]["prompt"],
                "mytoken, A ship.",
            )
            for bad in [dict(lr="nan"), dict(every=0), dict(name="../xx"), dict(rank="20a")]:
                with self.assertRaises(ValueError):
                    core.validate(dict(cfg, **bad))
            self.assertEqual(core.versions(5, 2), [2, 4, 5])

    def test_gui(self):
        from lora_studio.core import studio

        with tempfile.TemporaryDirectory() as tmp:
            app = studio.Studio(Path(tmp))
            app.update()
            p = core.ROOT / "data/smoke/b_window_portrait.png"
            app.add([core.ingest(p, "角色")])
            app.update()
            self.assertTrue(app.im)
            app.zoom(1.4)
            app.update()
            self.assertGreater(app.items[0]["z"], 1)
            app.caption.insert("end", " revised")
            app.persist()
            f = app.project
            self.assertIn("revised", json.loads(f.read_text(encoding="utf8"))["items"][0]["caption"])
            app.destroy()


if __name__ == "__main__":
    unittest.main()
