import unittest, tempfile, sys, toml, json
from pathlib import Path
from lora_studio.core import studio_core as c, captions


class Multi(unittest.TestCase):
    def test_native(self):
        sys.path.insert(0, str(c.SD))
        from library.dataset import split_caption_candidates
        from library.strategy_moss_image import MossImageTextEncoderOutputsCachingStrategy

        item = dict(
            c.ingest(c.ROOT / "data/smoke/b_window_portrait.png", "角色"),
            outfit="winter",
            parts=["pin"],
            caption_short="She waves.",
            caption="She waves at the viewer.",
            caption_long="She waves at the viewer. The light is soft.",
        )
        with tempfile.TemporaryDirectory() as d:
            for mode, fields in [
                ("混合", ["caption_short", "caption", "caption_long"]),
                ("短", ["caption_short"]),
                ("中", ["caption"]),
                ("长", ["caption_long"]),
            ]:
                cfg = dict(
                    c.preset("角色", 1), role_mode="整套皮肤", trigger="demo", caption_mode=mode
                )
                p = Path(d) / mode
                c.prepare(p, [item], cfg)
                from library.config_util import ConfigSanitizer
                assert MossImageTextEncoderOutputsCachingStrategy(True,1,False).supports_multiple_caption_candidates
                config=ConfigSanitizer(True,False,False,True).sanitize_user_config(toml.load(p / "dataset.toml"))
                ds=config['datasets'][0]['subsets'][0]
                text = next(p.rglob("*.txt")).read_text("utf8")
                assert ds.get("enable_multiline_caption", False) == (mode == "混合")
                lines = split_caption_candidates(
                    text, ds.get("multiline_caption_separator", "---===---")
                )
                self.assertEqual(lines, ["demo, winter, " + item[k] for k in fields])
                print(mode, lines)
            with self.assertRaises(ValueError):
                c.prepare(Path(d) / "missing", [dict(item, caption_long="")], cfg)

    def test_format(self):
        fields = ["caption_short", "caption_long"]
        r = captions.unpack_lengths(
            '```json\n{"short":"A table.","long":"A table by the window."}\n```', fields
        )
        self.assertEqual(set(r), set(fields))
        for bad in ["{}", "text", '{"short":"a","long":"a"}', '{"short":"a","long":null}']:
            with self.assertRaises(ValueError):
                captions.unpack_lengths(bad, fields)


if __name__ == "__main__":
    unittest.main()
