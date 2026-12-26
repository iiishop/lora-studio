import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from lora_studio.core import captions
from lora_studio.core import flow_terms
from lora_studio.core import studio
from lora_studio.core import studio_core as core


def base_cfg(**extra):
    return dict(core.preset("角色", 1), **extra)


class ValidateTests(unittest.TestCase):
    def test_validate_preserves_term_keys_as_deep_copies(self):
        cfg = base_cfg(
            outfit_terms={"A": {"core": ["red ribbon"], "extra": ["white gloves"]}},
            outfit_terms_shared=["silver twin-tails"],
            outfit_term_candidates={"A": [{"term": "gold buckle", "scope": "character", "count": 2}]},
        )
        out = core.validate(cfg)
        self.assertEqual(out["outfit_terms"], cfg["outfit_terms"])
        self.assertEqual(out["outfit_terms_shared"], cfg["outfit_terms_shared"])
        self.assertEqual(out["outfit_term_candidates"], cfg["outfit_term_candidates"])
        out["outfit_terms"]["A"]["core"].append("mutated")
        out["outfit_terms_shared"].append("mutated")
        out["outfit_term_candidates"]["A"][0]["count"] = 99
        self.assertEqual(cfg["outfit_terms"]["A"]["core"], ["red ribbon"])
        self.assertEqual(cfg["outfit_terms_shared"], ["silver twin-tails"])
        self.assertEqual(cfg["outfit_term_candidates"]["A"][0]["count"], 2)

    def test_old_project_without_term_keys_unchanged(self):
        out = core.validate(base_cfg())
        for key in ("outfit_terms", "outfit_terms_shared", "outfit_term_candidates"):
            self.assertNotIn(key, out)
        self.assertEqual(
            core.validate(base_cfg(outfit_terms={}, outfit_terms_shared=[], outfit_term_candidates={})),
            out,
        )

    def test_invalid_shapes_raise(self):
        bad = [
            dict(outfit_terms=[]),
            dict(outfit_terms={"A": []}),
            dict(outfit_terms={"A": {"core": "red ribbon"}}),
            dict(outfit_terms={"A": {"core": [1]}}),
            dict(outfit_terms={"A": {"extra": None}}),
            dict(outfit_terms_shared="silver hair"),
            dict(outfit_terms_shared=[3]),
            dict(outfit_term_candidates=[]),
            dict(outfit_term_candidates={"A": {}}),
            dict(outfit_term_candidates={"A": [{"term": "x", "scope": "bogus", "count": 1}]}),
            dict(outfit_term_candidates={"A": [{"term": "x", "scope": "shared", "count": "2"}]}),
            dict(outfit_term_candidates={"A": [{"term": "x", "scope": "shared", "count": 0}]}),
            dict(outfit_term_candidates={"A": [{"term": 5, "scope": "shared", "count": 1}]}),
        ]
        for extra in bad:
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "词组"):
                core.validate(base_cfg(**extra))


class PromptTests(unittest.TestCase):
    def setUp(self):
        self.api = dict(extra="")
        self.keys = core.fields_for("中")
        self.item = dict(outfit="A", caption="x")

    def prompt(self, cfg, item=None):
        return captions.preview(
            "角色", studio.caption_prompt(cfg, item or self.item, self.api, self.keys)
        )

    def test_only_current_outfit_terms_are_injected(self):
        cfg = base_cfg(
            outfit_terms={
                "A": {"core": ["red ribbon", "sailor collar"], "extra": ["white gloves"]},
                "B": {"core": ["bunny ears"], "extra": ["fishnet stockings"]},
            }
        )
        text = self.prompt(cfg)
        for term in ("red ribbon", "sailor collar", "white gloves"):
            self.assertIn(term, text)
        for term in ("bunny ears", "fishnet stockings"):
            self.assertNotIn(term, text)
        other = self.prompt(cfg, dict(outfit="B"))
        self.assertIn("bunny ears", other)
        self.assertNotIn("red ribbon", other)

    def test_prompt_keeps_visibility_and_out_of_bank_instructions(self):
        cfg = base_cfg(
            outfit_terms_shared=["silver twin-tails"],
            outfit_terms={"A": {"core": ["red ribbon"], "extra": []}},
        )
        text = self.prompt(cfg).lower()
        self.assertIn("silver twin-tails", text)
        self.assertIn("red ribbon", text)
        self.assertIn("not visible", text)
        self.assertIn("not listed", text)
        # shared layer is listed before the outfit-specific layer
        self.assertLess(text.index("silver twin-tails"), text.index("red ribbon"))

    def test_shared_terms_apply_to_other_outfits_without_scoped_leak(self):
        cfg = base_cfg(
            outfit_terms_shared=["silver twin-tails"],
            outfit_terms={"A": {"core": ["red ribbon"], "extra": []}},
        )
        other = self.prompt(cfg, dict(outfit="B"))
        self.assertIn("silver twin-tails", other)
        self.assertNotIn("red ribbon", other)
        self.assertEqual(cfg["outfit_terms"], {"A": {"core": ["red ribbon"], "extra": []}})

    def test_notes_and_terms_both_appear_in_prompt(self):
        cfg = base_cfg(
            outfit_notes={"A": "CHECK_THE_CLASP"},
            outfit_terms_shared=["silver twin-tails"],
            outfit_terms={"A": {"core": ["red ribbon"], "extra": ["white gloves"]}},
        )
        text = self.prompt(cfg)
        self.assertIn("CHECK_THE_CLASP", text)
        for term in ("silver twin-tails", "red ribbon", "white gloves"):
            self.assertIn(term, text)
        self.assertIn("only to this crop", text)
        self.assertLess(text.index("CHECK_THE_CLASP"), text.index("red ribbon"))
        # everything stays literal in the final user message
        messages = captions.wire(
            "角色", studio.caption_prompt(cfg, self.item, self.api, self.keys)
        )
        self.assertIn("CHECK_THE_CLASP", messages[-1]["content"])
        self.assertIn("red ribbon", messages[-1]["content"])

    def test_absent_or_empty_banks_leave_prompt_unchanged(self):
        base = self.prompt(base_cfg())
        for extra in (
            dict(outfit_terms={}),
            dict(outfit_terms={"A": {"core": [], "extra": []}}),
            dict(outfit_terms={"B": {"core": ["bunny ears"], "extra": []}}),
            dict(outfit_terms_shared=[]),
            dict(outfit_term_candidates={"A": [{"term": "x", "scope": "shared", "count": 1}]}),
        ):
            with self.subTest(extra=extra):
                self.assertEqual(self.prompt(base_cfg(**extra)), base)


class CandidateTests(unittest.TestCase):
    def test_parse_dedupes_per_image(self):
        rows = flow_terms.parse_terms(
            '[{"term":"Red Ribbon","scope":"character"},{"term":"red-ribbon.","scope":"character"},'
            '{"term":"Silver Twin-tails","scope":"shared"},{"term":"wooden bench","scope":"scene"}]'
        )
        merged = flow_terms.counted(rows)
        self.assertEqual(
            [(r["term"], r["scope"], r["count"]) for r in merged],
            [("Red Ribbon", "character", 1), ("Silver Twin-tails", "shared", 1), ("wooden bench", "scene", 1)],
        )

    def test_merge_candidates_accumulates_counts_and_widens_scope(self):
        one = [{"term": "Red Ribbon", "scope": "character", "count": 1}]
        two = [
            {"term": "red-ribbon", "scope": "shared", "count": 2},
            {"term": "wooden bench", "scope": "scene", "count": 1},
        ]
        merged = flow_terms.merge_candidates(one, two)
        by = {flow_terms.norm(r["term"]): r for r in merged}
        self.assertEqual(by["red ribbon"]["count"], 3)
        self.assertEqual(by["red ribbon"]["scope"], "shared")
        self.assertEqual(by["wooden bench"]["scope"], "scene")
        self.assertEqual([r["term"] for r in merged], [r["term"] for r in
                         flow_terms.merge_candidates(merged, [])])

    def test_parse_rejects_non_array_and_garbage(self):
        for raw in ("sorry, I cannot help with that", "{}", "{not json", "I see a red ribbon."):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                flow_terms.parse_terms(raw)

    def test_parse_tolerates_prose_around_array_and_unknown_scope(self):
        rows = flow_terms.parse_terms(
            'Here you go: [{"term":"blue eyes","scope":"shared"},'
            '{"term":"lantern","scope":"weird"},{"term":"  ","scope":"shared"}] hope this helps'
        )
        self.assertEqual([r["term"] for r in rows], ["blue eyes", "lantern"])
        self.assertEqual([r["scope"] for r in rows], ["shared", "scene"])


class AcceptTests(unittest.TestCase):
    def cfg(self):
        return dict(
            outfit_terms={"A": {"core": ["red ribbon"], "extra": []}},
            outfit_terms_shared=["silver twin-tails"],
            outfit_term_candidates={
                "A": [
                    {"term": "white gloves", "scope": "character", "count": 2},
                    {"term": "sailor collar", "scope": "shared", "count": 1},
                    {"term": "wooden bench", "scope": "scene", "count": 3},
                ]
            },
        )

    def test_accept_moves_character_term_to_outfit_extra(self):
        cfg = self.cfg()
        moved = flow_terms.accept(cfg, "A", ["white gloves"])
        self.assertEqual(moved, ["white gloves"])
        self.assertEqual(cfg["outfit_terms"]["A"], {"core": ["red ribbon"], "extra": ["white gloves"]})
        self.assertEqual(
            [r["term"] for r in cfg["outfit_term_candidates"]["A"]], ["sailor collar", "wooden bench"]
        )
        self.assertEqual(flow_terms.accept(cfg, "A", ["White Gloves"]), [])
        self.assertEqual(cfg["outfit_terms"]["A"]["extra"], ["white gloves"])

    def test_accept_shared_layer_keeps_outfit_rows_clean(self):
        cfg = self.cfg()
        moved = flow_terms.accept(cfg, "A", ["sailor collar"], layer="shared")
        self.assertEqual(moved, ["sailor collar"])
        self.assertEqual(cfg["outfit_terms_shared"], ["silver twin-tails", "sailor collar"])
        self.assertEqual(cfg["outfit_terms"]["A"], {"core": ["red ribbon"], "extra": []})
        self.assertEqual(
            [r["term"] for r in cfg["outfit_term_candidates"]["A"]], ["white gloves", "wooden bench"]
        )

    def test_dedupe_against_core_and_shared(self):
        cfg = self.cfg()
        self.assertEqual(flow_terms.accept(cfg, "A", ["red ribbon", "silver twin-tails"]), [])
        self.assertEqual(flow_terms.accept(cfg, "A", ["silver twin-tails"], layer="shared"), [])
        self.assertEqual(cfg["outfit_terms"]["A"]["extra"], [])
        self.assertEqual(cfg["outfit_terms_shared"], ["silver twin-tails"])

    def test_scene_scope_never_enters_library(self):
        cfg = self.cfg()
        before = copy.deepcopy(cfg)
        with self.assertRaises(ValueError):
            flow_terms.accept(cfg, "A", ["wooden bench"])
        with self.assertRaises(ValueError):
            flow_terms.accept(cfg, "A", ["wooden bench"], layer="shared")
        with self.assertRaises(ValueError):
            flow_terms.accept(cfg, "A", ["white gloves", "wooden bench"])
        self.assertEqual(cfg, before)


def image(root):
    im = root / "a.png"
    Image.new("RGB", (64, 64), "steelblue").save(im)
    return im


def item_at(im, outfit, **extra):
    row = dict(path=str(im), outfit=outfit, ratio="自动", x=0.5, y=0.5, z=1.0, via="fixture", caption="")
    row.update(extra)
    return row


class DiscoverTests(unittest.TestCase):
    def test_discover_groups_by_outfit_filters_known_and_records_scene(self):
        with tempfile.TemporaryDirectory() as tmp:
            im = image(Path(tmp))
            items = [item_at(im, "A"), item_at(im, "A"), item_at(im, "B")]
            cfg = base_cfg(
                outfit_terms_shared=["silver twin-tails"],
                outfit_terms={"A": {"core": ["red ribbon"], "extra": []}},
            )
            instructions = []
            replies = iter(
                [
                    '[{"term":"white gloves","scope":"character"},{"term":"Red Ribbon","scope":"character"},'
                    '{"term":"silver twin-tails","scope":"shared"}]',
                    '[{"term":"White-Gloves","scope":"character"},{"term":"wooden bench","scope":"scene"}]',
                    '[{"term":"bunny ears","scope":"character"},{"term":"blue eyes","scope":"shared"}]',
                ]
            )

            def remote(im_, kind, settings, key):
                instructions.append(settings["instruction"])
                return next(replies)

            with patch("lora_studio.core.captions.remote", side_effect=remote):
                found, errors = flow_terms.discover(items, cfg, {"model": "fixture"}, workers=1)

            self.assertEqual(errors, [])
            a = {flow_terms.norm(r["term"]): r for r in found["A"]}
            self.assertEqual(a["white gloves"]["count"], 2)
            self.assertEqual(a["white gloves"]["scope"], "character")
            self.assertEqual(a["wooden bench"]["scope"], "scene")
            self.assertNotIn("red ribbon", a)
            self.assertNotIn("silver twin tails", a)
            b = {flow_terms.norm(r["term"]): r for r in found["B"]}
            self.assertEqual(b["bunny ears"]["scope"], "character")
            self.assertEqual(b["blue eyes"]["scope"], "shared")

            self.assertEqual(len(instructions), 3)
            self.assertIn("silver twin-tails", instructions[0])
            self.assertIn("red ribbon", instructions[0])
            self.assertIn("JSON array", instructions[0])
            self.assertIn("shared", instructions[0])
            self.assertIn("scene", instructions[0])
            self.assertIn("silver twin-tails", instructions[2])
            self.assertNotIn("red ribbon", instructions[2])

    def test_discover_reports_failures_without_stopping(self):
        with tempfile.TemporaryDirectory() as tmp:
            im = image(Path(tmp))
            items = [item_at(im, "A"), item_at(im, "A")]
            calls = iter([ValueError("boom"), '[{"term":"white gloves","scope":"character"}]'])

            def remote(im_, kind, settings, key):
                value = next(calls)
                if isinstance(value, Exception):
                    raise value
                return value

            with patch("lora_studio.core.captions.remote", side_effect=remote):
                found, errors = flow_terms.discover(
                    items, base_cfg(), {"model": "fixture"}, workers=1, retries=1
                )
            self.assertEqual(len(errors), 1)
            self.assertIn("boom", errors[0])
            self.assertEqual(len(found["A"]), 1)


class CliTests(unittest.TestCase):
    def test_cli_writes_candidates_atomically_with_backup_and_merges(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            im = image(root)
            items = [item_at(im, "A", caption="kept"), item_at(im, "B", caption="kept")]
            data = dict(
                config=dict(core.preset("角色", 2), trigger="t", outfit_bank="A\nB"),
                items=items,
                auto=False,
            )
            proj, api = root / "project.json", root / "api.json"
            proj.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf8")
            api.write_text(json.dumps({"url": "http://127.0.0.1:11434/v1", "model": "fixture"}), encoding="utf8")

            seen = []

            def remote(im_, kind, settings, key):
                seen.append(settings["instruction"])
                return (
                    '[{"term":"white gloves","scope":"character"},{"term":"blue eyes","scope":"shared"},'
                    '{"term":"wall","scope":"scene"}]'
                )

            out = io.StringIO()
            with patch("lora_studio.core.captions.remote", side_effect=remote), contextlib.redirect_stdout(out):
                code = flow_terms.main(["--proj", str(proj), "--api", str(api), "--outfit", "A", "--workers", "1"])
            self.assertEqual(code, 0)
            self.assertEqual(len(seen), 1)
            saved = json.loads(proj.read_text(encoding="utf8"))
            cands = saved["config"]["outfit_term_candidates"]
            self.assertEqual(list(cands), ["A"])
            self.assertEqual(
                {(r["term"], r["scope"], r["count"]) for r in cands["A"]},
                {("white gloves", "character", 1), ("blue eyes", "shared", 1), ("wall", "scene", 1)},
            )
            self.assertEqual(saved["items"], items)
            self.assertNotIn("outfit_terms", saved["config"])
            backups = list((root / "词组备份").glob("*/project.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(json.loads(backups[0].read_text(encoding="utf8")), data)
            self.assertIn("A", out.getvalue())

            def remote2(im_, kind, settings, key):
                return '[{"term":"White Gloves","scope":"character"}]'

            with patch("lora_studio.core.captions.remote", side_effect=remote2), contextlib.redirect_stdout(io.StringIO()):
                code = flow_terms.main(["--proj", str(proj), "--api", str(api), "--workers", "1"])
            self.assertEqual(code, 0)
            saved = json.loads(proj.read_text(encoding="utf8"))
            by = {flow_terms.norm(r["term"]): r for r in saved["config"]["outfit_term_candidates"]["A"]}
            self.assertEqual(by["white gloves"]["count"], 2)
            self.assertEqual(by["blue eyes"]["count"], 1)
            b = saved["config"]["outfit_term_candidates"]["B"]
            self.assertEqual([(r["term"], r["count"]) for r in b], [("White Gloves", 1)])
            self.assertEqual(len(list((root / "词组备份").glob("*/project.json"))), 2)

    def test_cli_rejects_unknown_outfit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            im = image(root)
            data = dict(config=core.preset("角色", 1), items=[item_at(im, "A")], auto=False)
            proj, api = root / "project.json", root / "api.json"
            proj.write_text(json.dumps(data), encoding="utf8")
            api.write_text(json.dumps({"model": "fixture"}), encoding="utf8")
            before = proj.read_text(encoding="utf8")
            with contextlib.redirect_stdout(io.StringIO()):
                code = flow_terms.main(["--proj", str(proj), "--api", str(api), "--outfit", "Z"])
            self.assertNotEqual(code, 0)
            self.assertEqual(proj.read_text(encoding="utf8"), before)
            self.assertFalse((root / "词组备份").exists())


class StudioRoundTripTests(unittest.TestCase):
    def destroy(self, w):
        for event in w.tk.call("after", "info"):
            w.after_cancel(event)
        w.destroy()

    @staticmethod
    def walk(node, cls):
        for child in node.winfo_children():
            if isinstance(child, cls):
                yield child
            yield from StudioRoundTripTests.walk(child, cls)

    def test_terms_button_opens_dialog_and_saves(self):
        import tkinter as tk

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            im = image(root)
            items = [item_at(im, "A", caption="x")]
            cfg = base_cfg(
                outfit_terms={"A": {"core": ["red ribbon"], "extra": []}},
                outfit_term_candidates={
                    "A": [{"term": "white gloves", "scope": "character", "count": 2}]
                },
            )
            proj = root / "proj" / "project.json"
            core.save(proj, dict(config=cfg, items=items, auto=False))
            w = studio.Studio(root / "projects")
            errors = []
            w.report_callback_exception = lambda typ, ex, tb: errors.append(ex)
            try:
                w.load(proj)
                w.update()
                button = next(b for b in self.walk(w, tk.Button) if b["text"] == "词组库")
                button.invoke()
                w.update()
                win = next(self.walk(w, tk.Toplevel))
                check = next(c for c in self.walk(win, tk.Checkbutton))
                self.assertIn("white gloves", check.cget("text"))
                check.invoke()
                adopt = next(b for b in self.walk(win, tk.Button) if b["text"] == "采纳到本套装")
                adopt.invoke()
                w.update()
                save = next(b for b in self.walk(win, tk.Button) if b["text"] == "保存")
                save.invoke()
                w.update()
                self.assertEqual(errors, [])
            finally:
                self.destroy(w)
            saved = json.loads(proj.read_text(encoding="utf8"))
            self.assertEqual(
                saved["config"]["outfit_terms"]["A"],
                {"core": ["red ribbon"], "extra": ["white gloves"]},
            )
            self.assertNotIn("outfit_term_candidates", saved["config"])
            self.assertEqual(saved["items"], items)

    def test_studio_loads_and_saves_banks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            im = image(root)
            items = [item_at(im, "A", caption="x")]
            cfg = base_cfg(
                outfit_terms={"A": {"core": ["red ribbon"], "extra": ["white gloves"]}},
                outfit_terms_shared=["silver twin-tails"],
                outfit_term_candidates={"A": [{"term": "tail", "scope": "shared", "count": 2}]},
            )
            proj = root / "proj" / "project.json"
            core.save(proj, dict(config=cfg, items=items, auto=False))
            w = studio.Studio(root / "projects")
            try:
                w.load(proj)
                got = w.caption_config()
                self.assertEqual(got["outfit_terms"], cfg["outfit_terms"])
                self.assertEqual(got["outfit_terms_shared"], cfg["outfit_terms_shared"])
                self.assertEqual(got["outfit_term_candidates"], cfg["outfit_term_candidates"])
                self.assertEqual(w.values()["outfit_terms"], cfg["outfit_terms"])
                w.outfit_terms = {"B": {"core": ["bunny ears"], "extra": []}}
                w.outfit_terms_shared = ["blue eyes"]
                w.outfit_term_candidates = {"B": [{"term": "tail", "scope": "character", "count": 1}]}
                w.persist()
            finally:
                self.destroy(w)
            w2 = studio.Studio(root / "projects")
            try:
                w2.load(proj)
                self.assertEqual(w2.outfit_terms, {"B": {"core": ["bunny ears"], "extra": []}})
                self.assertEqual(w2.outfit_terms_shared, ["blue eyes"])
                self.assertEqual(w2.outfit_term_candidates, {"B": [{"term": "tail", "scope": "character", "count": 1}]})
                w2.new()
                self.assertEqual(w2.outfit_terms, {})
                self.assertEqual(w2.outfit_terms_shared, [])
                self.assertEqual(w2.outfit_term_candidates, {})
                self.assertNotIn("outfit_terms", w2.values())
            finally:
                self.destroy(w2)


class TermsEditorTests(unittest.TestCase):
    def test_editor_edits_shared_core_and_adopts_candidates(self):
        import tkinter as tk

        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        root.busy = False
        root.sync = lambda: None
        root.state_msg = tk.StringVar(root)
        root.items = [dict(outfit="A"), dict(outfit="B")]
        root.outfit_terms = {"A": {"core": ["red ribbon"], "extra": []}}
        root.outfit_terms_shared = ["silver twin-tails"]
        root.outfit_term_candidates = {
            "A": [
                {"term": "white gloves", "scope": "character", "count": 2},
                {"term": "sailor collar", "scope": "shared", "count": 1},
                {"term": "wooden bench", "scope": "scene", "count": 3},
            ]
        }
        config = dict(
            core.preset("角色", 2),
            outfit_terms=root.outfit_terms,
            outfit_terms_shared=root.outfit_terms_shared,
        )
        root.caption_config = lambda: config
        saved = []
        root.persist = lambda: saved.append(True)
        win = flow_terms.edit(root)
        root.update()
        self.assertIs(root.grab_current(), win)

        def walk(node):
            for child in node.winfo_children():
                yield child
                yield from walk(child)

        def controls():
            return list(walk(win))

        def by_text(cls, text):
            return next(w for w in controls() if isinstance(w, cls) and w["text"] == text)

        shared_box, core_box, extra_box = [w for w in controls() if isinstance(w, tk.Text)]
        self.assertEqual(shared_box.get("1.0", "end-1c"), "silver twin-tails")
        self.assertEqual(core_box.get("1.0", "end-1c"), "red ribbon")
        self.assertEqual(extra_box.get("1.0", "end-1c"), "")

        checks = {w.cget("text").split("    ")[0]: w for w in controls() if isinstance(w, tk.Checkbutton)}
        self.assertEqual(set(checks), {"white gloves", "sailor collar", "wooden bench"})
        self.assertIn("×2", checks["white gloves"].cget("text"))
        self.assertIn("套装", checks["white gloves"].cget("text"))
        self.assertIn("共用", checks["sailor collar"].cget("text"))
        self.assertIn("场景", checks["wooden bench"].cget("text"))
        self.assertIn("×3", checks["wooden bench"].cget("text"))
        self.assertEqual(str(checks["wooden bench"].cget("state")), "disabled")

        # adopt shared-scoped candidate into the shared layer
        checks["sailor collar"].invoke()
        by_text(tk.Button, "采纳到共用层").invoke()
        root.update()
        self.assertEqual(shared_box.get("1.0", "end-1c"), "silver twin-tails\nsailor collar")

        # adopt character-scoped candidate into this outfit's extra
        checks = {w.cget("text").split("    ")[0]: w for w in controls() if isinstance(w, tk.Checkbutton)}
        self.assertEqual(set(checks), {"white gloves", "wooden bench"})
        checks["white gloves"].invoke()
        by_text(tk.Button, "采纳到本套装").invoke()
        root.update()
        self.assertEqual(extra_box.get("1.0", "end-1c"), "white gloves")
        self.assertFalse(saved)

        # edit core and shared lines, switch outfit, edit its core, switch back
        core_box.insert("end", "\nblue bow")
        shared_box.insert("end", "\nblue eyes")
        chooser = next(w for w in controls() if w.winfo_class() == "TCombobox")
        chooser.current(1)
        chooser.event_generate("<<ComboboxSelected>>")
        root.update()
        shared_box, core_box, extra_box = [w for w in controls() if isinstance(w, tk.Text)]
        self.assertEqual(core_box.get("1.0", "end-1c"), "")
        self.assertEqual(extra_box.get("1.0", "end-1c"), "")
        core_box.insert("1.0", "bunny ears")
        chooser.current(0)
        chooser.event_generate("<<ComboboxSelected>>")
        root.update()
        shared_box, core_box, extra_box = [w for w in controls() if isinstance(w, tk.Text)]
        self.assertEqual(core_box.get("1.0", "end-1c"), "red ribbon\nblue bow")

        by_text(tk.Button, "保存").invoke()
        self.assertEqual(saved, [True])
        self.assertEqual(
            root.outfit_terms,
            {
                "A": {"core": ["red ribbon", "blue bow"], "extra": ["white gloves"]},
                "B": {"core": ["bunny ears"], "extra": []},
            },
        )
        self.assertEqual(root.outfit_terms_shared, ["silver twin-tails", "sailor collar", "blue eyes"])
        self.assertEqual(
            root.outfit_term_candidates,
            {"A": [{"term": "wooden bench", "scope": "scene", "count": 3}]},
        )
        root.update()

    def test_editor_does_not_write_until_saved(self):
        import tkinter as tk

        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        root.busy = False
        root.sync = lambda: None
        root.items = [dict(outfit="A")]
        root.outfit_terms = {"A": {"core": ["red ribbon"], "extra": []}}
        root.outfit_terms_shared = []
        root.outfit_term_candidates = {}
        root.caption_config = lambda: dict(core.preset("角色", 1), outfit_terms=root.outfit_terms)
        saved = []
        root.persist = lambda: saved.append(True)
        before = copy.deepcopy((root.outfit_terms, root.outfit_terms_shared, root.outfit_term_candidates))
        win = flow_terms.edit(root)
        root.update()

        def walk(node):
            for child in node.winfo_children():
                yield child
                yield from walk(child)

        shared_box = next(w for w in walk(win) if isinstance(w, tk.Text))
        shared_box.insert("1.0", "blue eyes")
        cancel = next(w for w in walk(win) if isinstance(w, tk.Button) and w["text"] == "取消")
        cancel.invoke()
        self.assertFalse(saved)
        self.assertEqual((root.outfit_terms, root.outfit_terms_shared, root.outfit_term_candidates), before)
        self.assertFalse(win.winfo_exists())
        root.update()
