import tempfile
import tomllib
import unittest
from pathlib import Path

from lora_studio.core import studio_core as core


def item(outfit="j_school", caption="wearing a white sailor cap, smiling"):
    return dict(
        path=str(core.ROOT / "data/smoke/b_window_portrait.png"),
        outfit=outfit,
        caption=caption,
        x=0.5,
        y=0.5,
        z=1.0,
        ratio="自动",
        via="手调",
    )


class Opt(unittest.TestCase):
    def cfg(self, **kw):
        c = core.preset("角色", 1)
        c.update(trigger="janus_azurlane", role_mode="整套皮肤", name="t", steps=5, every=2, preview=False)
        c.update(kw)
        return c

    def test_label_line(self):
        it = item()
        off = core.training_lines(it, self.cfg())
        self.assertEqual(len(off), 1)
        on = core.training_lines(it, self.cfg(label_line=True))
        self.assertEqual(on[0], "janus_azurlane, j_school, wearing a white sailor cap, smiling")
        self.assertEqual(on[1], "janus_azurlane, j_school")
        mixed_item = dict(item(), caption_short="a sailor smile", caption_long="wearing a white sailor cap and smiling in a bright room")
        mixed = core.training_lines(mixed_item, self.cfg(label_line=True, caption_mode="混合"))
        self.assertEqual(len(mixed), 4)
        self.assertEqual(mixed[-1], "janus_azurlane, j_school")

    def test_prepare_multiline(self):
        with tempfile.TemporaryDirectory() as d:
            c = self.cfg(label_line=True)
            core.prepare(Path(d) / "a", [item()], c)
            ds = tomllib.loads((Path(d) / "a/dataset.toml").read_text(encoding="utf8"))
            self.assertTrue(ds["datasets"][0]["subsets"][0]["enable_multiline_caption"])
            txt = next((Path(d) / "a").rglob("*.txt")).read_text(encoding="utf8")
            self.assertIn(core.SEP, txt)
            self.assertTrue(txt.rstrip().endswith("janus_azurlane, j_school"))
            core.prepare(Path(d) / "b", [item()], self.cfg())
            ds = tomllib.loads((Path(d) / "b/dataset.toml").read_text(encoding="utf8"))
            self.assertFalse(ds["datasets"][0]["subsets"][0]["enable_multiline_caption"])

    def test_audit(self):
        items = [
            item(outfit=""),
            item(outfit="j_x"),
            item(outfit="j_x"),
        ]
        items[2]["path"] = items[1]["path"]
        notes = "\n".join(
            core.audit(items, dict(kind="角色", policy="跟随类型", label_line=False))
        )
        for part in ("没有皮肤词", "同一原图同一裁剪", "j_x 只有 2 张", "纯标签候选行"):
            self.assertIn(part, notes)
        boxes = [
            dict(item(), path="x.png", outfit="j_x", region=[0, 0, 50, 50], region_no=1),
            dict(item(), path="x.png", outfit="j_x", region=[50, 0, 100, 50], region_no=2),
        ]
        self.assertNotIn("同一原图同一裁剪", "\n".join(core.audit(boxes, dict(kind="角色", policy="跟随类型", label_line=True))))
        clean_items = [dict(item(), path="x.png", outfit="j_x"), dict(item(), path="y.png", outfit="j_x")]
        self.assertNotIn("没有皮肤词", "\n".join(core.audit(clean_items, dict(kind="角色", policy="完整描述", label_line=True))))


if __name__ == "__main__":
    unittest.main()
