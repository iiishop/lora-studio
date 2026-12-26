"""Fixed checkpoint questions. Never derive prompts from captions or outfit notes."""
from lora_studio.core import studio_core as core

FULL = "Full body, standing, head and feet in frame, neutral gray background."
HALF = "Waist-up portrait, facing the camera, neutral gray background."


def skins(items):
    return sorted({(it.get("outfit") or "").strip() for it in items})


def active(c):
    if not c.get('preview', True):
        return False
    exam = c.get('workflow', {}).get('exam', {})
    if not isinstance(exam, dict) or type(exam.get('enabled', False)) is not bool:
        raise ValueError('考题配置损坏，请重新设置')
    return exam.get('enabled', False)


def _line(text):
    if not isinstance(text, str) or not text.strip() or len(text.splitlines()) != 1:
        raise ValueError('构图和服装对照须为非空单行文字')
    return text.strip()


def questions(items, c):
    exam = c["workflow"]["exam"]
    seeds = exam.get('seeds', [42])
    if (not isinstance(seeds, list) or not 1 <= len(seeds) <= 16
            or any(type(s) is not int or not 0 <= s < 2**32 for s in seeds)
            or len(set(seeds)) != len(seeds)):
        raise ValueError('请填 1–16 个不同的整数种子（0–4294967295）')
    full, half = _line(exam.get('full', FULL)), _line(exam.get('half', HALF))
    if full == half:
        raise ValueError('全身和半身请使用不同构图')
    controls = exam.get('controls', {})
    if not isinstance(controls, dict):
        raise ValueError('服装对照配置无效')
    result = []
    for skin in skins(items):
        prefix = core.caption_for(c.get("trigger", ""), {"outfit": skin})
        if not prefix:
            raise ValueError('通用图无皮肤词，请先填触发词')
        control = _line(controls[skin]) if skin in controls else ''
        for seed in seeds:
            def add(title, *tails):
                subject = skin or "通用"
                result.append(dict(
                    subject_id=skin, subject=subject, question=title,
                    label=f'{subject} · {title} · {seed}', seed=seed,
                    prompt=", ".join((prefix, *tails)),
                ))
            add("纯词")
            for title, text in [("全身", full), ("半身", half)]:
                add(title, text)
                if control:
                    add(title + "＋服装", text, control)
    if not result:
        raise ValueError('请先导入图片')
    return result


def _cost(n, cfg):
    try:
        steps, every = int(cfg['steps']), int(cfg['every'])
        if min(steps, every) < 1:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        raise ValueError('请先填写有效的总步数和保存间隔') from None
    rounds = (steps + every - 1) // every
    note = '' if cfg.get('preview', True) else '预览关闭，实际 0 张。开启后：'
    return note + f'每版 {n} 张 × {rounds} 版，预计 {n * rounds} 张'


def summary(items, cfg):
    try:
        if not cfg.get('preview', True):
            return '预览关闭 · 不生成考题样图'
        if not active(cfg):
            return '固定考题未启用 · 沿用原预览'
        return '固定考题 · ' + _cost(len(questions(items, cfg)), cfg)
    except ValueError as exc:
        return f'固定考题 · {exc}'


def edit(app):
    import re
    import tkinter as tk
    from tkinter import messagebox, ttk
    from lora_studio.core import studio as ui

    if app.busy:
        return
    app.sync()
    cfg = app.caption_config()
    current = app.workflow.get('exam', {})
    old = current if isinstance(current, dict) else {}
    groups = skins(app.items)
    saved = old.get('controls', {})
    if not isinstance(saved, dict):
        saved = {}
    win = ui.popup(app, '固定考题  /  每版同题对比')
    win.minsize(640, 440)
    panel = ui.frame(win, padx=14, pady=10)
    panel.pack(fill='both', expand=True)
    ui.label(panel, '每个皮肤 × 每个种子：纯词、全身、半身', size=12, bold=True).pack(fill='x')
    ui.label(panel, '替代原预览组合，不改训练标注。纯词只用触发词和皮肤词；不读打标备注。', fg=ui.M).pack(fill='x')

    def field(title, value):
        line = ui.row(panel, 3)
        ui.label(line, title, width=10).pack(side='left')
        var = tk.StringVar(win, value)
        ui.entry(line, var, 62).pack(side='left', fill='x', expand=True)
        return var

    seeds = old.get('seeds', [cfg.get('seed', 42)])
    seed = field('种子（逗号）', ', '.join(map(str, seeds)) if isinstance(seeds, list) else '')
    full = field('全身构图', old.get('full', FULL))
    half = field('半身构图', old.get('half', HALF))
    controls = {g: tk.StringVar(win, saved.get(g, '')) for g in groups}
    if groups:
        line = ui.row(panel)
        ui.label(line, '服装对照', width=10).pack(side='left')
        choices = [g or '通用（无皮肤词）' for g in groups]
        picker = ui.combo(line, tk.StringVar(win, choices[0]), choices, 16)
        picker.pack(side='left', padx=(0, 6))
        clothes = ui.entry(line, controls[groups[0]], 32)
        clothes.pack(side='left', fill='x', expand=True)
        picker.bind('<<ComboboxSelected>>', lambda e: clothes.configure(textvariable=controls[groups[picker.current()]]))
    ui.label(panel, '逐套手填服装描述，留空不加对照。填写后同种子另加全身、半身各一张。', fg=ui.M).pack(fill='x')
    status = tk.StringVar(win)
    ui.label(ui.row(panel), textvariable=status, fg=ui.A, bold=True).pack(side='left')
    area = ui.frame(panel)
    area.pack(fill='both', expand=True)
    preview = tk.Text(area, height=9, width=72, bg=ui.D, fg=ui.C, wrap='word', relief='flat',
                      font=(ui.FONT, 10), padx=8, pady=5, spacing3=4)
    scroll = ttk.Scrollbar(area, command=preview.yview)
    preview.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right', fill='y')
    preview.pack(fill='both', expand=True)
    ui.label(panel, '沿用预览尺寸、采样步数、CFG 和负面词；更多考题会延长训练。版本对比中按题切换。', fg=ui.M, size=9).pack(fill='x')
    buttons = ui.row(panel)
    draft = {}

    def refresh(*_):
        draft.clear()
        try:
            parts = re.split(r'[,，\s]+', seed.get().strip())
            if not all(re.fullmatch('[0-9]{1,10}', s) for s in parts):
                raise ValueError('请用逗号分隔整数种子')
            exam = dict(enabled=True, seeds=list(map(int, parts)), full=full.get().strip(),
                        half=half.get().strip(), controls={g:v.get().strip() for g,v in controls.items() if v.get().strip()})
            rows = questions(app.items, dict(cfg, workflow={'exam':exam}))
            status.set(_cost(len(rows), cfg))
            text = '\n'.join(f"{n+1}. {q['label']}\n{q['prompt']}" for n,q in enumerate(rows))
            draft.update(exam)
        except ValueError as exc:
            status.set(str(exc))
            text = ''
        save.configure(state='normal' if draft else 'disabled')
        preview.configure(state='normal')
        preview.delete('1.0', 'end')
        preview.insert('1.0', text)
        preview.configure(state='disabled')

    def apply(enable):
        if app.busy or (enable and not draft):
            return
        app.workflow['exam'] = draft.copy() if enable else dict(old, enabled=False)
        try:
            app.persist()
        except Exception as exc:
            app.workflow['exam'] = current
            messagebox.showerror('保存失败', str(exc), parent=win)
            return
        win.destroy()

    ui.button(buttons, '停用 · 恢复原预览', lambda: apply(False)).pack(side='left')
    caption = '保存并启用' if cfg.get('preview', True) else '保存 · 待预览开启'
    save = ui.button(buttons, caption, lambda: apply(True), True)
    save.pack(side='right')
    ui.button(buttons, '取消', win.destroy).pack(side='right', padx=8)
    for var in [seed, full, half, *controls.values()]:
        var.trace_add('write', refresh)
    refresh()
    win.bind('<Escape>', lambda e: win.destroy())
    win.grab_set()
    return win
