"""Project sampling controls. No trainer or GUI imports on the export path."""
from math import gcd

from lora_studio.core import binding

PERCENTAGES = (0, 25, 50, 75)


def label_percent(cfg):
    workflow = cfg.get("workflow", {})
    if not isinstance(workflow, dict):
        raise ValueError("项目工作流配置无效")
    pct = workflow.get("label_percent")
    if pct is not None and (type(pct) is not int or pct not in PERCENTAGES):
        raise ValueError("纯标签比例须为继承、0、25、50 或 75")
    return pct


def labels_on(cfg):
    pct = label_percent(cfg)
    return bool(cfg.get("label_line")) if pct is None else pct > 0


def weights(n, pct):
    # Minimal integer multiplicities preserving equal probability for each prose length.
    divisor = gcd(100 - pct, n * pct)
    return (100 - pct) // divisor, n * pct // divisor


def candidates(lines, label, cfg):
    keys = {x.casefold() for x in lines}
    if len(keys) != len(lines):
        raise ValueError("混合标注有重复，请修改或选择单一长度。")
    pct = label_percent(cfg)
    if pct is None:
        return lines + ([label] if labels_on(cfg) and label and label.casefold() not in keys else [])
    if pct and not label:
        raise ValueError("纯标签比例大于零，需提供触发词或套装标签。")
    if label.casefold() in keys:
        raise ValueError("正文不能只有标签，否则无法按比例抽取。")
    copies, count = weights(len(lines), pct)
    return lines * copies + [label] * count


def _signature(item, cfg):
    return [str(item.get("path", "")), list(item.get("region") or ()), item.get("ratio"),
            item.get("x"), item.get("y"), item.get("z"), str(cfg.get("res", 512))]


def stale(item, cfg):
    return bool(item.get("confirmed_detail")) and item.get("confirmed_crop") != _signature(item, cfg)


def _clean(text):
    from lora_studio.core.captions import reject_decline
    from lora_studio.core.studio_core import SEP
    if not isinstance(text, str) or SEP in text or "\x00" in text:
        raise ValueError("人工细节无效，不可包含候选分隔符。")
    text = " ".join(text.split())
    if text:
        reject_decline(text)
    return text


def confirm_detail(item, cfg, text):
    text = _clean(text)
    if text:
        item.update(confirmed_detail=text, confirmed_crop=_signature(item, cfg))
    else:
        item.pop("confirmed_detail", None)
        item.pop("confirmed_crop", None)


def detail_for(item, cfg):
    return "" if stale(item, cfg) else _clean(item.get("confirmed_detail", ""))


def outfit(item, cfg):
    token = binding.effective(item, cfg).get("outfit")
    return token if isinstance(token, str) and token.strip() else ""


def repeats(cfg):
    label_percent(cfg)
    values = cfg.get("workflow", {}).get("repeats", {})
    if not isinstance(values, dict):
        raise ValueError("重复次数配置应按皮肤词保存。")
    for key, value in values.items():
        if not isinstance(key, str) or type(value) is not int or not 1 <= value <= 20:
            raise ValueError(f"{key or '未分组'}：重复次数须为 1 至 20 的整数。")
    return values


def _sizes(items, cfg):
    from PIL import Image
    from lora_studio.core.studio_core import geometry
    seen = {}
    result = []
    try:
        for it in items:
            if it.get("region"):
                l, t, r, b = it["region"]
                size = r - l, b - t
            else:
                path = it["path"]
                if path not in seen:
                    with Image.open(path) as im:
                        seen[path] = im.size[::-1] if im.getexif().get(274) in (5, 6, 7, 8) else im.size
                size = seen[path]
            result.append(geometry(size, it, int(cfg.get("res", 512)))[1])
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError):
        return None
    return result


def summary(items, cfg):
    return _summary(items, cfg, _sizes(items, cfg))


def _summary(items, cfg, sizes):
    from collections import Counter, defaultdict
    from math import ceil
    counts = repeats(cfg)
    try:
        steps, batch, accum = (int(str(cfg.get(k, 1))) for k in ("steps", "batch", "accum"))
        if min(steps, batch, accum) < 1:
            raise ValueError
    except ValueError:
        raise ValueError("请先填写有效的步数、批量和梯度累积。") from None
    paths, rows, draws, buckets = defaultdict(set), Counter(), Counter(), Counter()
    for i, it in enumerate(items):
        key = outfit(it, cfg)
        paths[key].add(it.get("path"))
        rows[key] += 1
        draws[key] += counts.get(key, 1)
        if sizes is not None:
            buckets[sizes[i]] += counts.get(key, 1)
    total = sum(draws.values())
    if sizes is None:
        batches = "裁图尺寸未知，无法估算批数与更新步"
    else:
        nb = sum(ceil(n / batch) for n in buckets.values())
        batches = f"{nb} 批 · 约 {ceil(nb / accum)} 更新步"
    lines = [f"每轮 {total} 抽 · {batches}  |  计划 {steps} 步（不自动调平）"]
    n = 3 if cfg.get("caption_mode") == "混合" else 1
    pct = label_percent(cfg)
    if pct is None:
        copies, pure = 1, int(labels_on(cfg))
    else:
        copies, pure = weights(n, pct)
    count = n * copies + pure
    lines.append(f"有标签时纯标签约 {100*pure/count:g}% · 每行 {count} 候选，重复候选也占文本缓存。")
    for key, number in draws.items():
        share = number / total
        estimate = f" · 预计 {steps*share:.1f} 步" if batch == accum == 1 else f" · 折合 {steps*share:.1f} 步份额"
        lines.append(f"{key or '未分组'}：{len(paths[key])} 原图 · {rows[key]} 行 × {counts.get(key, 1)} = "
                     f"{number} 抽 ({share:.1%})" + estimate)
    if batch * accum > 1:
        lines.append("步份额按抽样占比估算；同一步可含多组，并非各组独立更新次数。")
    return "\n".join(lines)


def edit(app):
    import tkinter as tk
    from tkinter import messagebox, ttk
    from pathlib import Path
    from lora_studio.core import studio as ui

    if app.busy:
        return
    app.sync()
    cfg = dict(app.caption_config(), workflow=app.workflow)
    try:
        counts = repeats(cfg).copy()
        pct = label_percent(cfg)
    except ValueError as exc:
        messagebox.showerror("采样配置", str(exc), parent=app)
        return
    items = app.items
    current = items[app.idx] if 0 <= app.idx < len(items) else None
    keys = list(dict.fromkeys(outfit(it, cfg) for it in items))
    sizes = _sizes(items, cfg)
    w = ui.popup(app, "采样与人工细节")
    panel = ui.frame(w, padx=16, pady=12)
    panel.pack(fill="both", expand=True)
    ui.label(panel, "皮肤采样  /  按实际套装词精确匹配", ui.A, 11, True).pack(anchor="w")
    top = ui.row(panel)
    group = tk.StringVar(w)
    names = [f"{i+1}. {key or '未分组'}" for i, key in enumerate(keys)]
    chooser = ui.combo(top, group, names, 23)
    chooser.pack(side="left")
    ui.label(top, "  重复 ").pack(side="left")
    repeat = tk.StringVar(w)
    mult = ui.combo(top, repeat, range(1, 21), 3)
    mult.pack(side="left")
    ui.label(top, "  纯标签 ").pack(side="left")
    choices = ["继承高级页"] + [f"{x}%" for x in PERCENTAGES]
    ratio = tk.StringVar(w, choices[0] if pct is None else f"{pct}%")
    combo = ui.combo(top, ratio, choices, 11)
    combo.pack(side="left")
    box = ui.frame(panel)
    box.pack(fill="both", expand=True, pady=6)
    report = tk.Text(box, width=65, height=9, wrap="word", bg=ui.D, fg=ui.C,
                     font=(ui.FONT, 10), bd=0, padx=8, pady=6, spacing3=3)
    scroll = ttk.Scrollbar(box, command=report.yview)
    scroll.pack(side="right", fill="y")
    report.configure(yscrollcommand=scroll.set)
    report.pack(fill="both", expand=True)

    def draft():
        data = dict(app.workflow)
        if counts:
            data["repeats"] = counts.copy()
        else:
            data.pop("repeats", None)
        if combo.current() == 0:
            data.pop("label_percent", None)
        else:
            data["label_percent"] = PERCENTAGES[combo.current()-1]
        return dict(cfg, workflow=data)

    def refresh(event=None):
        if keys:
            key = keys[chooser.current()]
            value = int(repeat.get())
            if value == 1:
                counts.pop(key, None)
            else:
                counts[key] = value
        try:
            text = _summary(items, draft(), sizes)
        except ValueError as exc:
            text = str(exc)
        report.configure(state="normal")
        report.delete("1.0", "end")
        report.insert("end", text)
        report.configure(state="disabled")
        if keys:
            report.see(f"{3 + chooser.current()}.0")

    def select(event=None):
        repeat.set(str(counts.get(keys[chooser.current()], 1)))
        refresh()

    if keys:
        chooser.current(keys.index(outfit(current, cfg)) if current is not None else 0)
        chooser.bind("<<ComboboxSelected>>", select)
        select()
    else:
        chooser.configure(state="disabled")
        mult.configure(state="disabled")
        refresh()
    mult.bind("<<ComboboxSelected>>", refresh)
    combo.bind("<<ComboboxSelected>>", refresh)
    confirmed = tk.BooleanVar(w, False)
    if current is not None:
        title = f"仅第 {app.idx+1} 行 · {Path(current['path']).name} · 只追加到正文，重打标保留"
        ui.label(panel, title, ui.A, wraplength=540).pack(fill="x")
        original = current.get("confirmed_detail", "")
        detail = tk.StringVar(w, original)
        ui.entry(panel, detail).pack(fill="x", ipady=4, pady=4)
        detail.trace_add("write", lambda *_: confirmed.set(False))
        confirmed.set(bool(original) and not stale(current, cfg))
        if stale(current, cfg):
            ui.label(panel, "裁剪已变，旧细节不导出；核对后请重新确认。", "#ffca82").pack(anchor="w")
        tk.Checkbutton(panel, variable=confirmed, text="我已确认当前裁图可见这些细节（清空可移除）",
                       bg=ui.P, fg=ui.C, selectcolor=ui.D, activebackground=ui.P,
                       activeforeground=ui.C, font=(ui.FONT, 10)).pack(anchor="w")
    else:
        ui.label(panel, "选中图片后可添加仅该裁图可见的细节。", ui.M).pack(anchor="w")

    def save():
        if app.busy:
            return
        new = draft()
        try:
            repeats(new)
            if current is not None:
                text = detail.get()
                if text.strip() and not confirmed.get():
                    if text != original or not stale(current, cfg):
                        raise ValueError("请先核对当前裁图并勾选确认，或清空细节。")
                else:
                    confirm_detail(current, new, text)
        except ValueError as exc:
            messagebox.showerror("采样配置", str(exc), parent=w)
            return
        app.workflow.update(new["workflow"])
        for key in ("label_percent", "repeats"):
            if key not in new["workflow"]:
                app.workflow.pop(key, None)
        app.persist()
        w.destroy()

    bottom = ui.row(panel)
    ui.button(bottom, "保存", save, True).pack(side="right")
    ui.button(bottom, "取消", w.destroy).pack(side="right", padx=8)
    w.bind("<Escape>", lambda _: w.destroy())
    w.grab_set()
    return w
