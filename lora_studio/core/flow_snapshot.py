"""Read Studio exports, not regenerated historical captions. Only record() writes."""
from collections import defaultdict, deque
from dataclasses import dataclass, field
import json
import hashlib
from pathlib import Path
import tomllib

from lora_studio.core import studio_core as core


def _json(file):
    return json.loads(file.read_text(encoding='utf-8-sig'))


def _args(cmd):
    if not isinstance(cmd, list) or not all(isinstance(x, str) for x in cmd):
        raise ValueError('不支持的 command.json 格式')
    result = {}
    for i, arg in enumerate(cmd):
        if arg.startswith('--'):
            key, sep, val = arg[2:].partition('=')
            if not sep and i+1 < len(cmd) and not cmd[i+1].startswith('--'):
                val = cmd[i+1]
            result[key] = val
    return result


def _mode(cfg):
    if cfg.get('resume'):
        return '状态续训'
    return '仅权重续训' if cfg.get('network_weights') or cfg.get('weights') else '从头训练'


def _candidates(file, subset):
    text = file.read_text(encoding='utf-8-sig').strip()
    if not subset.get('enable_multiline_caption'):
        if '\n' in text:
            raise ValueError('单行模式含换行')
        return [text]
    sep = subset['multiline_caption_separator']
    groups = [[]]
    for line in map(str.strip, text.splitlines()):
        if line.startswith(sep):
            if line[len(sep):].partition('#')[0].strip():
                raise ValueError('候选分隔行格式错误')
            groups.append([])
        elif line:
            groups[-1].append(line)
    return [' '.join(g) for g in groups if g] or ['']


def _exports(dataset):
    config = tomllib.loads(dataset.read_text(encoding='utf-8-sig'))
    files = {}
    for ds in config['datasets']:
        for sub in ds['subsets']:
            folder = (dataset.parent / sub['image_dir']).resolve()
            for pic in folder.iterdir():
                if pic.suffix.lower() not in core.EXT:
                    continue
                if not pic.stem.isdecimal() or int(pic.stem) in files:
                    raise ValueError('非工作台编号或重复编号：' + pic.name)
                txt = pic.with_suffix(sub.get('caption_extension', '.txt'))
                try:
                    lines = _candidates(txt, sub)
                except (OSError, ValueError, KeyError):
                    lines = None
                files[int(pic.stem)] = (pic, lines, ds.get('resolution'))
    return files


@dataclass
class Row:
    path: str
    index: int | None
    previous: int | None
    old: list | None
    new: list | None
    reasons: list = field(default_factory=list)
    te: str = '未知'
    latent: str = '未知'
    detail: str = ''


@dataclass
class Report:
    run: Path
    dataset: Path
    mode: str
    rows: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    evidence: str = ''
    config: dict = field(default_factory=dict)

    def brief(self):
        changed = sum('候选' in r.reasons for r in self.rows)
        added = sum(r.previous is None for r in self.rows)
        removed = sum(r.index is None for r in self.rows)
        return (f'{self.run.name}（{self.mode}）→ {self.dataset.parent.name}：旧导出未含 {changed} 条新候选组'
                f'，新增 {added}、移除 {removed}、裁剪 {sum("裁剪" in r.reasons for r in self.rows)}'
                f'、导出缺失/异常 {sum(r.previous is not None and r.old is None for r in self.rows)}'
                f'、原图缺失 {sum("原图缺失" in r.reasons for r in self.rows)}'
                f'、当前不可导出 {sum(r.index is not None and not r.new for r in self.rows)}。\n'
                + '若沿用旧缓存：' + '；'.join(
                    f'{title} 失效 {sum(getattr(r, key) == "失效" for r in self.rows)}'
                    f' / 未知 {sum(r.index is not None and getattr(r, key) == "未知" for r in self.rows)}'
                    for key, title in [('te','TE'), ('latent','潜变量')])
                + ('。配置变化：' + '、'.join(self.config) if self.config else ''))


def _key(item):
    return Path(item['path']), tuple(item.get('region') or ())


def _matches(items, previous):
    # Reserve exact regions before pairing region edits within the same source.
    exact = defaultdict(deque)
    for j, old in enumerate(previous):
        exact[_key(old)].append(j)
    matches = [q.popleft() if (q := exact[_key(item)]) else None for item in items]
    unused = set(range(len(previous))).difference(matches)
    remaining = defaultdict(deque)
    for j in sorted(unused):
        remaining[_key(previous[j])[0]].append(j)
    for i, item in enumerate(items):
        if matches[i] is None and (q := remaining[_key(item)[0]]):
            matches[i] = q.popleft()
            unused.remove(matches[i])
        yield i, matches[i]
    for j in sorted(unused):
        yield None, j


def compare(run, items, cfg, *, deep=True):
    run = Path(run).resolve()
    cmd = run/'command.json'
    command = _json(cmd) if cmd.exists() else None
    args = _args(command) if cmd.exists() else {}
    if cmd.exists() and not args.get('dataset_config'):
        raise ValueError('命令未指明数据集')
    dataset = (run / args.get('dataset_config', 'dataset.toml')).resolve()
    source = dataset.parent
    if command and (run/MANIFEST).is_file() and _json(run/MANIFEST).get('command_sha256') != _digest(command):
        raise ValueError('命令已改，无法确认原训练输入')
    previous = _json(source/'images.json')
    files = _exports(dataset)
    settings = _json(source/'settings.json')
    manifest = _json(source/MANIFEST) if (source/MANIFEST).exists() else {}
    report = Report(run, dataset, _mode(args) if args else manifest.get('mode','未知'))
    if not args and not manifest:
        report.mode = _mode(settings)
        report.notes.append('无命令记录，训练方式按设置推断。')
    if any(j >= len(previous) for j in files):
        raise ValueError('存在未登记的导出图片')
    if deep:
        report.evidence = _evidence(files)
    report.config = _config_diff(settings, cfg)
    if manifest:
        if (manifest.get('version') != 1 or manifest.get('images_sha256') != _digest(previous)
                or manifest.get('settings_sha256') != _digest(settings)
                or manifest.get('dataset_sha256') != _hash(dataset)
                or len(manifest.get('rows', [])) != len(previous)):
            raise ValueError('快照版本不支持或导出索引已变，不能确认来源')
    else:
        report.notes.append('旧版无指纹，仅核对现存文本与裁剪参数；无法证明训练时文件内容。')
    known = manifest.get('models') if source == run else None
    changed, unknown = _check_models(known or _models(args, False), deep and bool(known))
    if source != run:
        report.notes.append('本轮命令指向其他轮次的数据集，不能据此确认本轮重建了缓存。')
    if changed:
        report.notes.append('模型身份变化：' + '、'.join(changed))
    if unknown:
        report.notes.append('身份未知：' + '、'.join(unknown))
    memo = {}
    for i, j in _matches(items, previous):
        item = items[i] if i is not None else previous[j]
        old = files.get(j, (None, None, None))[1]
        row = Row(item['path'], i, j, old, None)
        report.rows.append(row)
        if i is None:
            row.reasons.append('移除')
            continue
        try:
            row.new = core.training_lines(item, cfg)
        except (ValueError, KeyError) as exc:
            row.reasons.append('无法导出：' + str(exc))
        if not Path(row.path).is_file():
            row.reasons.append('原图缺失')
        if j is None:
            row.reasons.append('新增')
        elif old is None:
            row.reasons.append('导出缺失或无法解析')
        elif row.new is not None and old != row.new:
            row.reasons.append('候选')
        if j is None:
            row.te = row.latent = '新建'
            continue
        row.reasons.extend(changed)
        before, after = _crop(previous[j], settings), _crop(item, cfg)
        row.detail = f'旧裁剪：{before}\n新裁剪：{after}'
        if before != after:
            row.reasons.append('裁剪')
        pic = files[j][0] if j in files else None
        if manifest:
            saved = manifest['rows'][j]
            if old != saved['candidates']:
                row.reasons.append('导出文本被改')
                row.detail += '\n快照原候选：' + repr(saved['candidates'])
            if deep and pic and _hash(pic) != saved['png']:
                row.reasons.append('导出图被改')
            if deep and _source(row.path, memo) != saved['source']:
                row.reasons.append('原图')
        reasons = set(row.reasons)
        row.te = _status(reasons & {'TE','分词器','候选','导出文本被改'},
                         not old or not row.new or set(unknown) & {'TE','分词器'})
        row.latent = _status(reasons & {'VAE','裁剪','原图','原图缺失','导出图被改'},
                             not manifest or not deep or not pic or 'VAE' in unknown)
    return report


MANIFEST = 'flow_snapshot.json'


def _digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    return hashlib.sha256(data).hexdigest()


def _hash(path, *, model=False):
    # No persistent memoization: timestamps alone cannot prove identical inputs.
    try:
        info = path.stat()
        with path.open('rb') as f:
            if model and info.st_size > 32 << 20:
                sha = hashlib.sha256()
                for offset in (0, info.st_size // 2, info.st_size - 65536):
                    f.seek(offset)
                    sha.update(f.read(65536))
                return f'sample:{info.st_size}:{info.st_mtime_ns}:{sha.hexdigest()}'
            return hashlib.file_digest(f, 'sha256').hexdigest()
    except OSError:
        return None


def _models(args, deep=True):
    result = {}
    for key, name in [('text_encoder','TE'), ('vae','VAE'), ('tokenizer_cache_dir','分词器')]:
        if not args.get(key):
            continue
        path = Path(args[key])
        sig = None
        if deep and name == '分词器':
            hashes = {str(p.relative_to(path)): _hash(p) for p in sorted(path.rglob('*')) if p.is_file()}
            if hashes.get('tokenizer.json') and all(hashes.values()):
                sig = _digest(hashes)
        elif deep:
            sig = _hash(path, model=True)
        result[name] = dict(path=str(path), signature=sig)
    return result


def _crop(item, cfg):
    return dict(res=int(cfg['res']), **{k: item.get(k) for k in ('region','x','y','z','ratio')})


def _source(path, memo):
    path = Path(path)
    if path not in memo:
        memo[path] = _hash(path)
    return memo[path]


def record(run, items, cfg, cmd):
    """Seal one fresh core.prepare export. No cache or project writes."""
    run = Path(run).resolve()
    args = _args(cmd)
    dataset = (run/args['dataset_config']).resolve()
    if dataset != run/'dataset.toml' or _digest(_json(run/'images.json')) != _digest(items):
        raise ValueError('仅记录本轮实际导出的样本')
    files = _exports(dataset)
    settings = _json(run/'settings.json')
    if files.keys() != set(range(len(items))):
        raise ValueError('导出图片与清单不符')
    models = _models(args)
    rows, memo = [], {}
    for j, item in enumerate(items):
        pic, lines, size = files[j]
        if lines != core.training_lines(item, cfg) or not pic.is_relative_to(run):
            raise ValueError(f'{j:05} 导出候选或路径不符')
        source = _source(item['path'], memo)
        crop = _crop(item, settings)
        png = _hash(pic)
        if not source or not png:
            raise ValueError(f'{j:05} 无法读取源文件或导出图')
        rows.append(dict(path=item['path'], crop=crop, source=source, size=size,
                         file=str(pic.relative_to(run)), png=png, candidates=lines,
                         prompt_sha256=_digest(lines), crop_sha256=_digest(crop),
                         text_key=_digest([lines, models.get('TE'), models.get('分词器')]),
                         latent_key=_digest([source, crop, size, png, models.get('VAE')])))
    data = dict(version=1, mode=_mode(args), dataset_sha256=_hash(dataset),
                images_sha256=_digest(items), settings_sha256=_digest(settings),
                models=models, rows=rows, command_sha256=_digest(cmd))
    path = run/MANIFEST
    with path.open('x', encoding='utf8') as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    return path


def _check_models(before, deep):
    current = _models(dict(text_encoder=core.TE, vae=core.VAE, tokenizer_cache_dir=core.TOK), deep)
    changed, unknown = [], []
    for name, now in current.items():
        old = before.get(name, {})
        if old.get('path') and Path(old['path']) != Path(now['path']):
            changed.append(name)
        elif not old.get('signature') or not now['signature']:
            unknown.append(name)
        elif old['signature'] != now['signature']:
            changed.append(name)
    return changed, unknown


def _status(changed, unknown):
    return '失效' if changed else '未知' if unknown else '未见变化'


def _evidence(files):
    te = latent = 0
    for pic, _, size in files.values():
        te += pic.with_name(pic.stem + '_moss_te.npz').is_file()
        if isinstance(size, list) and len(size) == 2:
            latent += pic.with_name(f'{pic.stem}_{size[0]:04}x{size[1]:04}_moss.npz').is_file()
    return f'数据目录现存 TE {te}、潜变量 {latent} 个文件；仅统计路径，不证明命中、重建或有效。'


def _config_diff(settings, cfg):
    result = {}
    for key in ('base','kind','trigger','caption_mode','label_line','policy','role_mode','garment_mode',
                'res','rank','alpha','batch','accum','optim','scheduler','lr','steps','every','seed'):
        a, b = settings.get(key), cfg.get(key)
        if isinstance(a, (int,float)) and not isinstance(a, bool):
            try:
                b = float(b)
            except (TypeError, ValueError):
                pass
        if a != b:
            result[key] = (a,b)
    for key in ('label_percent', 'repeats'):
        a, b = [v.get('workflow', {}).get(key) for v in (settings,cfg)]
        if a != b:
            result[key] = (a,b)
    return result


def _runs(project):
    if not project:
        return []
    folder = Path(project).parent/'runs'
    if not folder.is_dir():
        return []
    def stamp(p):
        for name in ('command.json', MANIFEST, 'dataset.toml', 'settings.json'):
            if (p/name).is_file():
                return (p/name).stat().st_mtime_ns
        return 0
    return sorted((p for p in folder.iterdir() if p.is_dir()), key=stamp, reverse=True)


def _baseline(project, cfg):
    source = cfg.get('resume') or cfg.get('weights')
    if source:
        return Path(source).parent
    return next(iter(_runs(project)), None)


def _plan(items, cfg):
    return f'{_mode(cfg)}：工作台新目录导出 {len(items)} 张，训练时 TE 与潜变量均全量重建，不沿用旧缓存。'


_ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError)


def summary(items, cfg, project):
    """Preflight reads small text exports only; no model/source or PNG hashing."""
    plan = _plan(items, cfg)
    try:
        run = _baseline(project, cfg)
        if not run:
            return plan + ' 无历史对照。'
        report = compare(run, items, cfg, deep=False)
        return plan + '\n' + report.brief() + ' 快检未核验图像与模型内容。'
    except _ERRORS as exc:
        return plan + ' 历史来源无法核对：' + str(exc)


def edit(app):
    """Modal, read-only picker. Hash off the Tk thread and discard obsolete results."""
    if app.busy:
        return
    import copy
    import queue
    import threading
    import tkinter as tk
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText
    from lora_studio.core import studio as ui

    app.sync()
    items = copy.deepcopy(app.items)
    cfg = copy.deepcopy(dict(app.caption_config(), workflow=app.workflow))
    runs = _runs(app.project)
    source = _baseline(app.project, cfg)
    if source and source not in runs:
        runs.insert(0, source)
    win = ui.popup(app, '数据快照与缓存  ·  只读核对')
    win.geometry(f'{min(860,app.winfo_screenwidth()-110)}x{min(650,app.winfo_screenheight()-125)}')
    win.minsize(540, 390)
    win.bind('<Escape>', lambda e: win.destroy())
    win.grab_set()
    bar = ui.frame(win, ui.BG)
    bar.pack(fill='x', padx=12, pady=8)
    ui.label(bar, '对照轮次', ui.A, bold=True).pack(side='left')
    ui.button(bar, '关闭', win.destroy).pack(side='right')
    pick = ttk.Combobox(bar, state='readonly', values=[p.name for p in runs])
    pick.pack(side='left', fill='x', expand=True, padx=8)
    banner = ui.label(win, _plan(items, cfg), ui.A, size=9, justify='left')
    banner.pack(fill='x', padx=12)
    banner.bind('<Configure>', lambda e: banner.config(wraplength=max(200,e.width-8)))
    top = ui.frame(win)
    top.pack(fill='x', padx=12, pady=6)
    cols = ('id','file','reason','te','latent')
    ttk.Style(win).configure('Snapshot.Treeview', rowheight=max(26, int(win.winfo_fpixels('19p'))))
    tree = ttk.Treeview(top, columns=cols, show='headings', selectmode='browse', height=10, style='Snapshot.Treeview')
    for key, title, width in zip(cols, ('当前 / 旧','原图','差异','TE','潜变量'), (92,165,180,84,84)):
        tree.heading(key, text=title)
        tree.column(key, width=width, minwidth=55, stretch=key in ('file','reason'))
    scroll = ttk.Scrollbar(top, command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right', fill='y')
    tree.pack(fill='x', expand=True)
    detail = ScrolledText(win, font=(ui.FONT,10), bg=ui.D, fg=ui.C, wrap='word',
                          relief='flat', padx=8, pady=6, height=8)
    detail.pack(fill='both', expand=True, padx=12, pady=(0,10))
    detail.tag_configure('head', foreground=ui.A)

    def display(*parts):
        detail.config(state='normal')
        detail.delete('1.0', 'end')
        for title, text in parts:
            detail.insert('end', title+'\n', 'head')
            detail.insert('end', text+'\n\n')
        detail.config(state='disabled')

    def captions(lines):
        if lines is None:
            return '无数据或无法核对'
        return '\n'.join(f'{i}. {line}' for i,line in enumerate(lines,1))

    results = queue.Queue()
    current = None
    generation = 0

    def show(event=None):
        if not tree.selection() or current is None:
            return
        row = current.rows[int(tree.selection()[0])]
        config = '\n'.join(f'{k}：{a} → {b}' for k,(a,b) in current.config.items())
        display((row.path, '、'.join(row.reasons) or '所核对项目未见变化'),
                ('旧导出候选', captions(row.old)), ('当前拟导出候选', captions(row.new)),
                ('裁剪与配置', row.detail + '\n' + config),
                ('数据集 · '+str(current.dataset), '\n'.join([current.evidence, *current.notes,
                 '大模型按路径、大小、时间和首中尾抽样核对；未见变化不等于缓存可用。'])))

    def poll():
        nonlocal current
        while not results.empty():
            token, result = results.get_nowait()
            if token != generation:
                continue
            win.polling = False
            if isinstance(result, Exception):
                display(('无法核对历史来源', str(result)))
                return
            current = result
            banner.config(text=_plan(items,cfg)+'\n'+current.brief())
            for k, row in sorted(enumerate(current.rows), key=lambda pair: not pair[1].reasons):
                indices = ' / '.join(str(n+1) if n is not None else '–' for n in (row.index,row.previous))
                tree.insert('', 'end', iid=str(k), values=(indices,Path(row.path).name,
                            '、'.join(row.reasons) or '—',row.te,row.latent))
            if tree.get_children():
                tree.selection_set(tree.get_children()[0])
                show()
            else:
                display(('无样本', str(current.dataset)))
            return
        win.after(60, poll)

    def load(event=None):
        nonlocal generation, current
        generation += 1
        current = None
        tree.delete(*tree.get_children())
        banner.config(text=_plan(items,cfg))
        run = runs[pick.current()]
        display(('核对中…', str(run)))
        def worker(token):
            try:
                result = compare(run, items, cfg)
            except Exception as exc:
                result = exc
            results.put((token,result))
        threading.Thread(target=worker, args=(generation,), daemon=True).start()
        if not getattr(win,'polling',False):
            win.polling = True
            poll()

    tree.bind('<<TreeviewSelect>>', show)
    pick.bind('<<ComboboxSelected>>', load)
    if runs:
        pick.current(runs.index(source) if source in runs else 0)
        load()
    else:
        display(('暂无历史导出', '导出后可在此按轮次核对旧候选、裁剪和缓存来源。'))
    return win



