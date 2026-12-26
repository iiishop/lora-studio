import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from lora_studio.core import studio_core as core
from lora_studio.core import flow_snapshot as snap


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = h = Path(temp.name).resolve()
        self.project = h / 'project.json'
        self.run1 = h / 'runs' / 'original'
        (h / 'tok').mkdir()
        for name in ('te', 'vae', 'base', 'tok/tokenizer.json'):
            (h / name).write_bytes(b'fixture')
        env = patch.multiple(core, TE=h/'te', VAE=h/'vae', TOK=h/'tok', BASES={'base': h/'base'})
        env.start()
        self.addCleanup(env.stop)
        self.cfg = dict(core.preset('角色', 2), trigger='demo', label_line=True, res=256)
        self.pic = h/'a.png'
        Image.new('RGB', (48, 24), 'red').save(self.pic)
        self.items = [dict(path=str(self.pic), region=[x, 0, x+24, 24], x=.5, y=.5, z=1.,
                           ratio='自动', caption=cap) for x, cap in [(0,'left'), (24,'right')]]
        with patch.object(snap, 'record'):
            self.cmd = core.prepare(self.run1, self.items, self.cfg)
        self.txt = next(self.run1.rglob('00000.txt'))

    def test_cli_dataset_not_resume_metadata(self):
        cli = self.home/'runs'/'resume'
        core.save(cli/'command.json', self.cmd + ['--resume', 'old-state'])
        core.save(cli/'images.json', [])
        self.txt.write_text('actual text', encoding='utf8')
        result = snap.compare(cli, self.items[::-1], self.cfg)
        self.assertEqual(result.dataset, self.run1/'dataset.toml')
        self.assertEqual(result.mode, '状态续训')
        self.assertEqual(result.rows[1].old, ['actual text'])
        self.assertEqual(result.rows[1].new, ['demo, left', 'demo'])
        self.assertEqual(result.rows[0].old, result.rows[0].new)
        self.assertIn('旧导出未含 1', result.brief())
        self.assertIn('未知', result.brief())

    def test_manifest_separates_cache_dependencies(self):
        manifest = snap.record(self.run1, self.items, self.cfg, self.cmd)
        self.assertTrue(manifest.is_file())
        with self.assertRaises(FileExistsError):
            snap.record(self.run1, self.items, self.cfg, self.cmd)
        self.items[0]['caption'] = 'changed'
        self.items[1]['region'][0] = 25
        rows = snap.compare(self.run1, self.items, self.cfg).rows
        self.assertEqual([(r.te, r.latent) for r in rows], [('失效','未见变化'), ('未见变化','失效')])
        self.assertIn('裁剪', rows[1].reasons)
        (self.home/'tok/tokenizer.json').write_bytes(b'changed')
        Image.new('RGB', (48,24), 'blue').save(self.pic)
        rows = snap.compare(self.run1, self.items, self.cfg).rows
        self.assertIn('原图', rows[0].reasons)
        self.assertIn('分词器', rows[1].reasons)
        self.assertTrue(all(r.te == r.latent == '失效' for r in rows))

    def test_modified_export_not_trusted(self):
        snap.record(self.run1, self.items, self.cfg, self.cmd)
        self.txt.write_text('changed', encoding='utf8')
        self.txt.with_suffix('.png').write_bytes(b'changed')
        row = snap.compare(self.run1, self.items, self.cfg).rows[0]
        self.assertEqual(row.old, ['changed'])
        self.assertIn('导出文本被改', row.reasons)
        self.assertIn('导出图被改', row.reasons)
        self.assertEqual(row.latent, '失效')

    def test_summary_uses_selected_source_no_image_hash(self):
        snap.record(self.run1, self.items, self.cfg, self.cmd)
        self.cfg.update(weights=str(self.run1/'a.safetensors'), res=512, label_line=False)
        digest = snap._hash
        with patch.object(snap, '_hash', side_effect=lambda p: digest(p) if p.suffix == '.toml' else self.fail(str(p))):
            text = snap.summary(self.items, self.cfg, self.project)
        for term in ('仅权重续训', '全量重建', '旧导出未含 2', '裁剪 2', 'label_line'):
            self.assertIn(term, text)
        self.cfg.update(resume=str(self.home/'missing'/'a-state'), weights='')
        self.assertIn('无法核对', snap.summary(self.items, self.cfg, self.project))

    def test_observed_artifacts_and_missing_text(self):
        self.cmd = core.prepare(self.home/'runs'/'new', self.items, self.cfg)
        run = self.home/'runs'/'new'
        txt = next(run.rglob('00000.txt'))
        txt.rename(txt.with_suffix('.backup'))
        (txt.parent/'00000_moss_te.npz').touch()
        report = snap.compare(run, self.items, self.cfg)
        self.assertIsNone(report.rows[0].old)
        self.assertIn('导出缺失', report.brief())
        self.assertIn('TE 1', report.evidence)

    def test_windows_alias_and_multiple_repeat_subsets(self):
        self.items[0]['outfit'] = 'group'
        cfg = dict(self.cfg, workflow={'label_percent': 75, 'repeats': {'group': 2}})
        alias = self.home/'runs'/'original'/'..'/'trial'
        core.prepare(alias, self.items, cfg)
        report = snap.compare(alias, self.items, self.cfg)
        self.assertIn('repeats', report.config)
        self.assertIn('label_percent', report.config)
        self.assertEqual(len(report.rows[0].old), 4)
        self.assertTrue(all(r.latent == '未见变化' for r in report.rows))

    def test_modal_read_only(self):
        import tkinter as tk
        from tkinter import ttk
        import time
        app = tk.Tk()
        self.addCleanup(app.destroy)
        app.busy = False
        app.items, app.project, app.workflow = self.items, self.project, {}
        app.sync = lambda: None
        app.caption_config = lambda: self.cfg
        app.items[0]['caption'] = 'modal change'
        win = snap.edit(app)
        def widgets(w):
            for child in w.winfo_children():
                yield child
                yield from widgets(child)
        tree = next(x for x in widgets(win) if isinstance(x, ttk.Treeview))
        deadline = time.monotonic()+4
        while not tree.get_children() and time.monotonic() < deadline:
            app.update()
            time.sleep(.01)
        app.update()
        self.assertEqual(win.grab_current(), win)
        self.assertEqual(len(tree.get_children()), 2)
        text = ''.join(x.get('1.0','end') for x in widgets(win) if isinstance(x, tk.Text))
        self.assertIn('demo, left', text)
        self.assertIn('demo, modal change', text)
        self.assertFalse(self.project.exists())

    def test_model_and_command_provenance(self):
        snap.record(self.run1, self.items, self.cfg, self.cmd)
        core.save(self.run1/'command.json', self.cmd)
        (self.home/'te').write_bytes(b'different')
        r = snap.compare(self.run1, self.items, self.cfg).rows[0]
        self.assertEqual((r.te, r.latent), ('失效', '未见变化'))
        (self.home/'vae').write_bytes(b'different')
        r = snap.compare(self.run1, self.items, self.cfg).rows[0]
        self.assertIn('VAE', r.reasons)
        core.save(self.run1/'command.json', self.cmd + ['--network_weights=elsewhere'])
        self.assertIn('命令已改', snap.summary(self.items, self.cfg, self.project))

    def test_missing_export_image_and_invalid_caption(self):
        self.txt.with_suffix('.png').rename(self.txt.with_suffix('.backup'))
        self.items[1]['caption'] = ''
        result = snap.compare(self.run1, self.items, self.cfg)
        self.assertIn('导出缺失', result.brief())
        self.assertIn('当前不可导出 1', result.brief())
        self.assertIsNone(result.rows[0].old)
        self.assertIsNone(result.rows[1].new)

    def test_untracked_new_run_and_deleted_source(self):
        self.items.pop()
        self.items.append(dict(self.items[0], path=str(self.home/'missing.png')))
        report = snap.compare(self.run1, self.items, self.cfg)
        self.assertIn('原图缺失 1', report.brief())
        self.assertIn('新增 1、移除 1', report.brief())





