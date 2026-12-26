import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from lora_studio.core import studio, studio_core as core

class WorkflowIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.app=studio.Studio(home=self.home)
        self.addCleanup(self.app.destroy)
        self.addCleanup(self.clear_callbacks)
        self.app.update()

    def test_flow_menu_and_confirmation(self):
        a=self.app
        for size in ('1020x650','1350x850'):
            a.geometry(size);a.update()
            self.assertTrue(a.flow_btn.winfo_ismapped())
            self.assertIn('采样',a.flow_menu.entrycget(0,'label'))
            self.assertIn('验收',a.flow_menu.entrycget(1,'label'))
            self.assertIn('快照',a.flow_menu.entrycget(2,'label'))
        for module in ("flow_sampling", "flow_exam", "flow_snapshot"):
            with patch(f"lora_studio.core.{module}.edit") as edit:
                a.flow_open(module)
                edit.assert_called_once_with(a)
        def cancel():
            w=a.grab_current()
            if w: w.destroy()
        a.after(100,cancel)
        self.assertFalse(a.confirm_plan('test'*600))

    def clear_callbacks(self):
        for handle in self.app.tk.call('after','info'):
            self.app.after_cancel(handle)

    def test_plan_and_snapshot_hook(self):
        import types
        from lora_studio import core as package
        from unittest.mock import Mock
        mods={k:types.SimpleNamespace(summary=Mock(return_value=k),record=Mock())
              for k in ['flow_sampling','flow_exam','flow_snapshot']}
        p=self.home/'source.png'
        Image.new('RGB',(256,256),'green').save(p)
        item=core.ingest(p,'角色'); item.update(caption='A green rectangle.',outfit='winter')
        cfg=core.preset('角色',1); cfg.update(name='demo',trigger='hero',steps=10,every=5)
        with patch.multiple(package, create=True, **mods):
            msg=self.app.flow_report([item],cfg)
            for k in mods:self.assertIn(k,msg)
        with patch.object(package, 'flow_snapshot', mods['flow_snapshot'], create=True):
            run=self.home/'trial'
            cmd=core.prepare(run,[item],cfg)
            fn=mods['flow_snapshot'].record
            fn.assert_called_once()
            self.assertEqual(fn.call_args.args[0],run)
            self.assertEqual(fn.call_args.args[-1],cmd)

    def test_live_counts_match_combined_export(self):
        import toml
        a = self.app
        items = []
        for i, group in enumerate(('bunny','sleepy','default')):
            src = self.home / f'item{i}.png'
            Image.new('RGB', (256,256), (90+i, 160, 135)).save(src)
            it = core.ingest(src, '角色')
            it.update(outfit=group, caption='A simple object.')
            items.append(it)
        cfg = dict(core.preset('角色',3),name='fixture',trigger='hero',preview=True,steps=600,every=300,
                   workflow={'exam':{'enabled':True,'seeds':[45]},'repeats':{'default':2},'label_percent':25})
        a.load(a.project, dict(items=items, config=cfg, auto=False))
        a.update(); a.stats()
        self.assertIn('每版预览 9 张',a.summary.cget('text'))
        self.assertIn('每版 9 张',a.flow_report(a.items,core.validate(a.values())))
        run=self.home/'combined'
        core.prepare(run,a.items,a.values())
        self.assertTrue((run/'flow_snapshot.json').is_file())
        self.assertEqual(len(json.loads((run/'prompts.json').read_text('utf8'))),9)
        datasets=toml.load(run/'dataset.toml')['datasets']
        self.assertEqual(sum(len(list(Path(s['image_dir']).glob('*.png')))*s['num_repeats'] for d in datasets for s in d['subsets']),4)
        self.assertTrue(all(len(f.read_text('utf8').split(core.SEP))==4 for f in (run/'data').rglob('*.txt')))

    def test_roundtrip(self):
        a=self.app
        a.workflow={'repeats':{'winter':2}, 'label_percent':25}
        a.persist()
        project=a.project
        self.assertEqual(json.loads(project.read_text('utf8'))['config'].get('workflow'),a.workflow)
        saved=core.validate(dict(a.values(),name='test'))
        self.assertEqual(saved.get('workflow'),a.workflow)
        saved['workflow']['repeats']['winter']=8
        self.assertEqual(a.workflow['repeats']['winter'],2)
        a.load(self.home/'legacy'/'project.json',dict(items=[],config={}))
        self.assertEqual(a.workflow,{})
        a.load(project)
        self.assertEqual(a.workflow['repeats'],{'winter':2})
