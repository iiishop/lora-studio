import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from lora_studio.core import studio_core as core


class Exam(unittest.TestCase):
    def setUp(self):
        self.items = [dict(outfit=s, caption="training prose", parts=["part"]) for s in ["red", "blue", "red"]]
        self.exam = dict(enabled=True, seeds=[0, 92], full="full body", half="waist up", controls={"red": "red coat"})
        self.cfg = dict(core.preset("角色", 3), trigger="hero", name="demo", steps=5, every=2,
                        prompt="legacy", preview_groups="old", outfit_notes={"red":"secret"},
                        workflow={"exam": self.exam})

    def test_validation(self):
        from lora_studio.core import flow_exam
        for invalid in [dict(seeds=[]), dict(seeds=[True]), dict(seeds=[-1]), dict(seeds=[2**32]),
                        dict(seeds=[2, 2]), dict(full=' '), dict(half='full body'), dict(controls=[]),
                        dict(controls={'red':'line\nbreak'})]:
            cfg = dict(self.cfg, workflow={'exam':dict(self.exam, **invalid)})
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                core.sample_texts(self.items, cfg)
        self.assertIn('48 张', flow_exam.summary(self.items, self.cfg))
        self.assertIn('关闭', flow_exam.summary(self.items, dict(self.cfg, preview=False)))
        self.assertEqual(core.sample_texts([{}], self.cfg)[0], 'hero')
        with self.assertRaises(ValueError):
            core.sample_texts([{}], dict(self.cfg, trigger=''))

    def test_editor(self):
        import tkinter as tk
        from lora_studio.core import flow_exam
        app = tk.Tk()
        self.addCleanup(app.destroy)
        app.withdraw()
        app.busy = False
        app.sync = lambda: None
        app.items = self.items
        app.workflow = self.cfg['workflow']
        app.caption_config = lambda: self.cfg
        saved = []
        app.persist = lambda: saved.append(json.dumps(app.workflow))
        win = flow_exam.edit(app)
        def walk(node):
            for child in node.winfo_children():
                yield child
                yield from walk(child)
        widgets = list(walk(win))
        preview = next(w for w in widgets if isinstance(w, tk.Text))
        self.assertIn('hero, red, full body, red coat', preview.get('1.0', 'end'))
        seed = next(w for w in widgets if isinstance(w, tk.Entry) and '92' in w.get())
        save = next(w for w in widgets if isinstance(w, tk.Button) and '启用' in w['text'])
        seed.delete(0, 'end')
        self.assertEqual(save['state'], 'disabled')
        seed.insert(0, '18, 72')
        self.assertIn('72', preview.get('1.0', 'end'))
        save.invoke()
        self.assertEqual(json.loads(saved[0])['exam']['seeds'], [18, 72])

    def test_export(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / 'test.png'
            Image.new('RGB', (256, 256)).save(image)
            items = [dict(it, path=str(image), ratio='自动', x=.5, y=.5, z=1) for it in self.items]
            run = root / 'trial'
            self.cfg.update(caption_mode='中', res=256)
            cmd = core.prepare(run, items, self.cfg)
            self.assertIn('--sample_every_n_steps=2', cmd)
            prompts = json.loads((run / 'prompts.json').read_text('utf8'))
            saved = json.loads((run / 'settings.json').read_text('utf8'))
            self.assertEqual(len(prompts), 16)
            self.assertEqual([q['prompt'] for q in prompts], core.sample_texts(items, self.cfg))
            self.assertEqual(sorted(q['seed'] for q in prompts), [0]*8+[92]*8)
            self.assertEqual(len(set(core.variants(saved))), 16)
            self.assertEqual(core.variants(saved), core.variants(self.cfg, items))
            (run / 'sample').mkdir()
            for i in range(15):
                Image.new('RGB', (2, 2)).save(run / 'sample' / f'demo_000005_{i:02d}_test.png')
            with self.assertRaisesRegex(RuntimeError, '第 16 组'):
                core.verify_previews(run, self.cfg, 5)
            Image.new('RGB', (2, 2)).save(run / 'sample' / 'demo_000005_15_test.png')
            core.verify_previews(run, self.cfg, 5)
            self.cfg['preview'] = False
            cmd = core.prepare(root / 'off', items, self.cfg)
            self.assertFalse(any('sample_prompts' in a for a in cmd))
            self.assertFalse((root / 'off' / 'prompts.json').exists())

    def test_prompts(self):
        texts = core.sample_texts(self.items, self.cfg)
        self.assertEqual(len(texts), 16)
        for skin in ("red", "blue"):
            for tail in ("", ", full body", ", waist up"):
                self.assertEqual(texts.count("hero, " + skin + tail), 2)
        self.assertEqual(texts.count("hero, red, full body, red coat"), 2)
        self.assertFalse(any(word in str(texts) for word in ("secret", "legacy", "training", "part")))
        self.assertEqual(core.sample_texts([dict(outfit="green")], self.cfg).count("hero, green"), 2)
        self.exam["enabled"] = False
        self.assertEqual(core.sample_texts(self.items, self.cfg), ["hero, old, legacy"])
