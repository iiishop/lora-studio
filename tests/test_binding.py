import unittest,tempfile,json,time,copy
from pathlib import Path
from lora_studio.core import studio_core as core, captions

class Policy(unittest.TestCase):
    def test_bound(self):
        from lora_studio.core import binding as b
        it=dict(outfit='winter',parts=['glasses'],caption='upper body, smiling')
        cfg=dict(kind='角色',trigger='pilot',role_mode='整套皮肤',prompt='',preview_groups='')
        self.assertEqual(core.sample_texts([it],cfg),['pilot, winter, upper body, smiling'])
        self.assertNotIn('full body',core.sample_texts([it],dict(cfg,preview_groups='winter'))[0])
        self.assertIn('twin-tails', b.instruction(cfg,it,''))
        self.assertIn('legwear', b.instruction(cfg,it,''))
        self.assertNotIn('Omit all character design', b.instruction(cfg,it,''))
        self.assertEqual(b.clean('An upper body portrait of a woman with red glasses in a black dress smiling in a garden.',cfg,it), 'upper body, red glasses, black dress, smiling, in a garden')
        self.assertEqual(b.clean('Red glasses and black boots.',cfg,it), 'red glasses, black boots')
        self.assertEqual(b.clean('A woman in a blue dress is smiling.',cfg,{}),'blue dress, smiling')
        self.assertEqual(b.clean('blue skirt',dict(cfg,policy='完整描述'),it),'blue skirt')
    def test_evidence(self):
        from lora_studio.core import binding as b
        from PIL import Image
        cfg = dict(kind='角色')
        base = b.instruction(cfg, {}, '')
        self.assertNotIn('Briefly name ordinary visible clothes', base)
        self.assertIn('clearly being worn', base)
        self.assertIn('surrounding fabric', base)
        for mode in ('短', '中', '长', '混合'):
            for outfit in ('', 'winter'):
                prompt = captions.length_prompt(b.instruction(cfg, dict(outfit=outfit), ''), core.fields_for(mode))
                body = captions.payload(Image.new('RGB', (32, 32)), 'test', '角色', prompt)
                text = body['messages'][0]['content'][0]['text']
                self.assertIn('Omit uncertain details', text)
                if outfit:
                    self.assertNotIn('Omit all character design', text)
                    self.assertIn('twin-tails', text)
                    self.assertIn('legwear', text)
        self.assertNotIn('pose, clothing', captions.DEFAULT)

    def test_parts(self):
        from lora_studio.core import binding as b
        item=dict(core.ingest(core.ROOT/'data/smoke/b_window_portrait.png','服装'),outfit='',parts=['glasses'],caption='standing')
        with tempfile.TemporaryDirectory() as d:
            for mode,expected in [('完整套装','B clothes, standing'),('本体 + 可选组件','B clothes, glasses, standing'),('完全模块化','B clothes, glasses, standing')]:
                cfg=dict(core.preset('服装',1),trigger='B clothes',garment_mode=mode)
                p=Path(d)/mode;core.prepare(p,[item],cfg)
                self.assertEqual(next(p.rglob('*.txt')).read_text('utf8'),expected)
                self.assertEqual(b.clean('A blonde woman with red round glasses standing.',cfg,item),'blonde, standing')
                self.assertEqual(item['parts'],['glasses'])
if __name__=='__main__':unittest.main()
