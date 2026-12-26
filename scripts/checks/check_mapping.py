import sys
from pathlib import Path

import tempfile,time,json,tkinter as tk
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio as su, studio_core as c
from PIL import Image

def walk(w):
    for child in w.winfo_children():
        yield child
        yield from walk(child)

def click(w,title):
    next(b for b in walk(w) if isinstance(b,tk.Button) and b.cget('text')==title).invoke()
    w.update()

with tempfile.TemporaryDirectory() as d:
    p=Path(d);root=p/'雅努斯';errors=[]
    def add(name):
        f=root/name;f.parent.mkdir(parents=True,exist_ok=True)
        Image.new('RGB',(600,640),'blue').save(f,'JPEG');f.with_suffix('.txt').write_text('standing',encoding='utf8')
    for n in ['a.jpg','女仆/b.jpg','万圣节/cape/c.jpg','女仆/d.jpg']:add(n)
    w=su.Studio(p/'projects');w.geometry('1050x660');w.nb.select(1);w.update()
    su.fd.askdirectory=lambda **kw:str(root)
    w.report_callback_exception=lambda *a:errors.append(str(a))
    def wait():
        end=time.time()+20
        while w.busy and time.time()<end:w.update();time.sleep(.03)
        w.update();assert not errors and not w.busy,errors
    def dialog():return next(b for b in w.winfo_children() if isinstance(b,tk.Toplevel))
    w.v['trigger'].set('janus');click(w,'按目录导入');win=dialog()
    win.fields['女仆'].set('maid outfit');win.fields['万圣节'].set('witch');click(win,'保存并导入');wait()
    byname=lambda:{Path(i['path']).name:i for i in w.items}
    assert c.caption_for('janus',byname()['c.jpg'])=='janus, witch, cape, standing'
    assert byname()['a.jpg']['outfit']=='' and byname()['b.jpg']['outfit']=='maid outfit'
    byname()['d.jpg']['outfit']='manual';w.persist();w.load(w.project);w.update()
    click(w,'目录映射');win=dialog();assert win.fields['女仆'].get()=='maid outfit'
    win.fields['女仆'].set('maid');click(win,'保存映射');wait()
    assert byname()['d.jpg']['outfit']=='manual' and byname()['b.jpg']['outfit']=='maid'
    add('女仆/e.jpg');w.import_paths([root],grouped=True);wait();assert byname()['e.jpg']['outfit']=='maid'
    c.prepare(p/'run',w.items,w.values());texts=[f.read_text('utf8') for f in (p/'run').rglob('*.txt')];print(texts);assert 'janus, maid, standing' in texts
    w.destroy();print('mapping OK')
