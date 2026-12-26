import sys
from pathlib import Path

import tempfile, json
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio as su, captions as c, studio_core as core
from PIL import Image
with tempfile.TemporaryDirectory() as d:
    home=Path(d)/'projects';home.mkdir()
    core.save(home/'api.json',dict(url='http://127.0.0.1:11434/v1',model='test',instruction='Keep this custom rule.'))
    w=su.Studio(home); w.geometry('1050x660'); w.update()
    try:
        w.add([dict(core.ingest(core.ROOT/'data/smoke/b_window_portrait.png','角色'),outfit='winter',caption='Example.')]);w.update()
        w.v['kind'].set('角色');w.v['policy'].set('跟随类型');w.v['caption_mode'].set('混合');w.update()
        win=w.api_dialog();w.update();assert win and hasattr(win,'extra'), 'missing additive editor'
        win.geometry('660x540');w.update()
        assert win.save_button.winfo_ismapped() and win.save_button.winfo_height()>=25
        assert win.base['state']=='disabled' and win.preview['state']=='disabled'
        rule='Prefer concrete spatial descriptions.'
        win.extra.insert('end',rule);w.update()
        text=win.preview.get('1.0','end-1c');assert text.count(rule)==1 and 'legwear' in text and 'Keep this custom' not in text
        win.only_missing.invoke();w.update();assert 'medium:' not in win.preview.get('1.0','end')
        win.save_button.invoke();w.update();saved=json.loads((home/'api.json').read_text('utf8')); assert saved['extra']==rule and saved['instruction']=='Keep this custom rule.' and 'key' not in saved
        prompt=su.caption_prompt(w.values(),w.items[0],saved,core.fields_for('混合'))
        assert text==c.payload(Image.new('RGB',(32,32)),'test','角色',prompt)['messages'][0]['content'][0]['text']
        w.v['policy'].set('自定义指令');win=w.api_dialog();w.update();assert 'Keep this custom rule.' in win.preview.get('1.0','end') and rule in win.preview.get('1.0','end')
        win.extra.delete('1.0','end');w.update();assert rule not in win.preview.get('1.0','end');win.destroy();assert w.api['extra']==rule
        print('PASS: old settings, minimum window, live preview, partial fields, payload match, save, custom and cancel')
    finally:w.destroy()
