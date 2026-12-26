"""Per-skin caption glossary (词组库) for MossTrain Studio.

Two layers:
- shared layer  cfg['outfit_terms_shared'] = [str]  (character-wide: hair, eyes, ears ...)
- scoped layer  cfg['outfit_terms'] = {outfit: {'core': [str], 'extra': [str]}}
- candidates    cfg['outfit_term_candidates'] = {outfit: [{'term', 'scope', 'count'}]}

The caption prompt prefers these English phrases when the detail is visible; scene
elements never enter the library. Discovery is a separate, single-purpose VLM call so
the 9B captioner is not asked to do two jobs at once.

CLI: python lora_studio/core/flow_terms.py --proj <project.json> --api <api.json> [--outfit token] [--workers 2]
"""
import argparse
import concurrent.futures
import copy
import datetime
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import captions
from lora_studio.core import flow_sampling
from lora_studio.core import studio_core as core

SCOPES = ("shared", "character", "scene")
_RANK = {"shared": 0, "character": 1, "scene": 2}
_KIND = "角色"
_LABEL = {"shared": "共用", "character": "套装", "scene": "场景·不入库"}


def norm(term):
    """Normalize a term for merging/dedupe: casefold, drop punctuation, collapse spaces."""
    if not isinstance(term, str):
        return ""
    return re.sub(r"[\W_]+", " ", term.casefold()).strip()


def _clean(term):
    return " ".join(term.split()).strip(" ,.;")


def shared_terms(cfg):
    value = cfg.get("outfit_terms_shared") if isinstance(cfg, dict) else None
    if not isinstance(value, list):
        return []
    return [t.strip() for t in value if isinstance(t, str) and t.strip()]


def outfit_terms(cfg, outfit):
    """Return (core, extra) for one outfit; empty lists when absent."""
    table = cfg.get("outfit_terms") if isinstance(cfg, dict) else None
    if not outfit or not isinstance(table, dict):
        return [], []
    row = table.get(outfit)
    if not isinstance(row, dict):
        return [], []

    def pick(value):
        if not isinstance(value, list):
            return []
        return [t.strip() for t in value if isinstance(t, str) and t.strip()]

    return pick(row.get("core")), pick(row.get("extra"))


def prompt_terms(cfg, outfit):
    """(shared, scoped) lists used by the caption prompt for this outfit."""
    core_terms, extra_terms = outfit_terms(cfg, outfit)
    return shared_terms(cfg), [*core_terms, *extra_terms]


def known_terms(cfg, outfit):
    shared, scoped = prompt_terms(cfg, outfit)
    return [*shared, *scoped]


def parse_terms(text):
    """Parse the model's JSON array of {'term', 'scope'} rows. Raises ValueError."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("视觉模型未返回词组候选")
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I).strip()
    captions.reject_decline(raw)
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        raise ValueError("视觉模型未返回词组 JSON 数组")
    try:
        data = json.loads(raw[start : end + 1])
    except ValueError:
        raise ValueError("视觉模型返回的词组 JSON 数组无法解析") from None
    if not isinstance(data, list):
        raise ValueError("视觉模型未返回词组 JSON 数组")
    rows = []
    for row in data:
        if isinstance(row, str):
            term, scope = row, "character"
        elif isinstance(row, dict):
            term, scope = row.get("term"), row.get("scope", "character")
        else:
            continue
        if not isinstance(term, str) or not norm(term):
            continue
        scope = scope.strip().lower() if isinstance(scope, str) else "scene"
        if scope not in SCOPES:
            scope = "scene"
        term = _clean(term)
        if term:
            rows.append(dict(term=term, scope=scope))
    return rows


def counted(rows):
    """Dedupe one image's rows by normalized term; each term counts once per image."""
    seen = {}
    for row in rows:
        key = norm(row.get("term", ""))
        if not key:
            continue
        scope = row.get("scope") if row.get("scope") in SCOPES else "scene"
        if key not in seen:
            seen[key] = dict(term=_clean(row.get("term", "")), scope=scope, count=1)
        elif _RANK[scope] < _RANK[seen[key]["scope"]]:
            seen[key]["scope"] = scope
    return list(seen.values())


def merge_candidates(existing, found):
    """Merge two candidate lists by normalized term, summing counts and widening scope."""
    merged = {}
    for row in list(existing or []) + list(found or []):
        if not isinstance(row, dict):
            continue
        key = norm(row.get("term", ""))
        if not key:
            continue
        scope = row.get("scope") if row.get("scope") in SCOPES else "scene"
        count = row.get("count", 1)
        if type(count) is not int or count < 1:
            count = 1
        term = _clean(row.get("term", ""))
        if key not in merged:
            merged[key] = dict(term=term, scope=scope, count=count)
            continue
        cur = merged[key]
        if _RANK[scope] < _RANK[cur["scope"]]:
            cur["scope"] = scope
            cur["term"] = term
        cur["count"] += count
    return sorted(merged.values(), key=lambda r: (-r["count"], norm(r.get("term", ""))))


def accept(cfg, outfit, terms, layer="outfit"):
    """Move selected candidate terms into the library.

    layer='outfit' -> cfg['outfit_terms'][outfit]['extra']
    layer='shared' -> cfg['outfit_terms_shared']
    Scene-scoped candidates are always refused. Already-present terms are skipped.
    """
    if layer not in ("outfit", "shared"):
        raise ValueError("采纳位置只能是 shared 或 outfit")
    if isinstance(terms, str):
        terms = [terms]
    table = cfg.setdefault("outfit_terms", {})
    if not isinstance(table, dict):
        raise ValueError("词组库配置损坏")
    if not isinstance(cfg.setdefault("outfit_terms_shared", []), list):
        raise ValueError("共用词组配置损坏")
    candidates = cfg.get("outfit_term_candidates")
    rows = candidates.get(outfit, []) if isinstance(candidates, dict) and isinstance(outfit, str) else []
    if not isinstance(rows, list):
        rows = []
    scope_of = {
        norm(r.get("term", "")): r.get("scope", "scene")
        for r in rows
        if isinstance(r, dict) and isinstance(r.get("term"), str)
    }
    picked = []
    for raw in terms or []:
        if not isinstance(raw, str):
            continue
        term = _clean(raw)
        if not norm(term):
            continue
        if scope_of.get(norm(term)) == "scene":
            raise ValueError(f"场景类词不入库：{term}")
        picked.append(term)
    def _existing(cfg, table, outfit, layer):
        shared = cfg["outfit_terms_shared"]
        if layer == "shared":
            # A shared term must not duplicate across any outfit's layers either.
            pool = shared
            names = [*shared]
            for row in table.values():
                if isinstance(row, dict):
                    names.extend(row.get("core", []))
                    names.extend(row.get("extra", []))
        else:
            row = table.setdefault(outfit, {})
            if not isinstance(row, dict):
                raise ValueError("词组库配置损坏")
            pool = row.setdefault("extra", [])
            if not isinstance(pool, list) or not isinstance(row.get("core", []), list):
                raise ValueError("词组库配置损坏")
            names = [*shared, *row.get("core", []), *pool]
        return pool, {norm(t) for t in names if isinstance(t, str)}

    moved = []
    for term in picked:
        key = norm(term)
        pool, existing = _existing(cfg, table, outfit, layer)
        if key not in existing:
            pool.append(term)
            moved.append(term)
        if isinstance(candidates, dict) and isinstance(outfit, str) and outfit in candidates:
            candidates[outfit] = [
                r for r in candidates[outfit] if norm(r.get("term", "")) != key
            ]
            if not candidates[outfit]:
                candidates.pop(outfit, None)
    return moved


def discover_instruction(cfg, outfit, known):
    listed = ", ".join(known) if known else "(none)"
    return (
        "Look at this cropped image of one character. List visible elements that belong to the "
        "character itself, plus anything that is clearly scene-only. Work on this crop only.\n"
        "Return ONLY a JSON array, no prose, no markdown. Each item must be "
        '{"term": "short English noun phrase", "scope": "shared" | "character" | "scene"}.\n'
        "Scope rules:\n"
        '- "shared": character-wide traits that stay the same in every outfit (hair color, hairstyle, '
        "eye color, skin, ears, tail, body marks).\n"
        '- "character": elements specific to the outfit worn in this crop (garments, cuts and colors, '
        "footwear, socks, headwear, jewelry, accessories held or worn).\n"
        '- "scene": anything that is not part of the character (background, furniture, lighting, '
        "text, framing, pose, expression, other people).\n"
        "Only list a term when it is clearly visible in this crop; never guess hidden parts. "
        "Use short concrete English phrases, not sentences and not bare colors. "
        "Do not repeat any of these already-known terms: " + listed + ".\n"
        + (f"Outfit token (context only, never output it): {outfit}\n" if outfit else "")
        + "If you see nothing new, return []."
    )


def discover(items, cfg, api, *, workers=2, res=768, retries=3, log=None, stop=None):
    """Run one single-purpose VLM call per crop; return ({outfit: candidates}, errors)."""
    lock = threading.Lock()
    result = {}
    errors = []
    todos = [(it, flow_sampling.outfit(it, cfg)) for it in items]

    def one(it, outfit):
        known = known_terms(cfg, outfit)
        instruction = discover_instruction(cfg, outfit, known)
        try:
            im = core.render(core.item_photo(it), it, res, output_res=max(res, 1024))
        except Exception as exc:  # noqa: BLE001
            return None, f"{Path(it.get('path', '')).name}: {exc}"
        known_keys = {norm(t) for t in known}
        last = None
        for attempt in range(1, max(1, retries) + 1):
            if stop is not None and stop.is_set():
                return None, f"{Path(it.get('path', '')).name}: 已取消"
            try:
                raw = captions.remote(im, _KIND, dict(api, instruction=instruction), "")
                rows = [r for r in parse_terms(raw) if norm(r["term"]) not in known_keys]
                return counted(rows), None
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt < max(1, retries):
                    time.sleep(min(2 * attempt, 6))
        return None, f"{Path(it.get('path', '')).name}: {last}"

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(one, it, outfit): outfit for it, outfit in todos}
        done = 0
        for future in concurrent.futures.as_completed(futures):
            outfit = futures[future]
            rows, error = future.result()
            done += 1
            if error:
                errors.append(error)
                if log:
                    log(f"  失败 {error}")
            elif rows:
                with lock:
                    result[outfit] = merge_candidates(result.get(outfit, []), rows)
            if log and (done % 10 == 0 or done == len(todos)):
                log(f"进度 {done}/{len(todos)}")
    return result, errors


def _stats(found, errors, total):
    lines = [f"处理 {total} 张 · 失败 {len(errors)}"]
    for outfit in sorted(found):
        rows = found[outfit]
        counts = {s: sum(1 for r in rows if r["scope"] == s) for s in SCOPES}
        lines.append(
            f"{outfit or '未分组'}：候选 {len(rows)}"
            f"（共用 {counts['shared']} · 套装 {counts['character']} · 场景 {counts['scene']}）"
        )
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="flow_terms.py", description="按皮肤发现词组库候选（单独一次 VLM 调用）")
    ap.add_argument("--proj", required=True)
    ap.add_argument("--api", required=True)
    ap.add_argument("--outfit", default="")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--res", type=int, default=768)
    ap.add_argument("--retries", type=int, default=3)
    args = ap.parse_args(argv)

    proj = Path(args.proj)
    try:
        data = json.loads(proj.read_text(encoding="utf8"))
        api = json.loads(Path(args.api).read_text(encoding="utf8"))
    except (OSError, ValueError) as exc:
        print(f"读取失败：{exc}", file=sys.stderr)
        return 1
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("config"), dict)
        or not isinstance(data.get("items"), list)
    ):
        print("不是有效的项目文件（缺少 config 或 items）", file=sys.stderr)
        return 1
    cfg = data["config"]
    items = data["items"]
    if args.outfit:
        items = [it for it in items if flow_sampling.outfit(it, cfg) == args.outfit]
        if not items:
            print(f"没有套装词为 {args.outfit} 的图片", file=sys.stderr)
            return 1
    if not items:
        print("项目里没有图片", file=sys.stderr)
        return 1

    print(f"模型 {api.get('model')} think={api.get('think', True)} workers={args.workers} 图片 {len(items)}")
    found, errors = discover(
        items, cfg, api, workers=args.workers, res=args.res, retries=args.retries, log=print
    )
    old = cfg.get("outfit_term_candidates", {})
    if not isinstance(old, dict):
        old = {}
    merged = copy.deepcopy(old)
    for outfit, rows in found.items():
        merged[outfit] = merge_candidates(merged.get(outfit, []), rows)
    print(_stats(found, errors, len(items)))
    if merged != old:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = proj.parent / "词组备份" / (stamp + "-terms") / "project.json"
        backup.parent.mkdir(parents=True, exist_ok=False)
        backup.write_text(proj.read_text(encoding="utf8"), encoding="utf8")
        data["config"]["outfit_term_candidates"] = merged
        tmp = proj.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf8")
        os.replace(tmp, proj)
        print(f"已写回 {proj.name}（备份 {backup}）")
    else:
        print("没有新候选，未改写项目。")
    return 0


def edit(app):
    """套装面板「词组库」窗口：编辑共用层与各套装 core，勾选候选采纳到 extra。"""
    import tkinter as tk
    from tkinter import messagebox, ttk
    from lora_studio.core import studio as ui

    if app.busy:
        return
    app.sync()
    cfg = app.caption_config()
    work = dict(
        outfit_terms_shared=list(app.outfit_terms_shared),
        outfit_terms=copy.deepcopy(app.outfit_terms),
        outfit_term_candidates=copy.deepcopy(app.outfit_term_candidates),
    )
    keys = list(
        dict.fromkeys(
            [flow_sampling.outfit(it, cfg) for it in app.items]
            + list(work["outfit_terms"])
            + list(work["outfit_term_candidates"])
        )
    )
    keys = [k for k in keys if k] or [""]
    current = {"key": keys[0]}
    if hasattr(app, "group_var"):
        picked = app.group_var.get()
        if picked in keys:
            current["key"] = picked

    win = ui.popup(app, "套装词组库  /  打标首选措辞")
    win.geometry("720x700")
    win.minsize(640, 560)
    panel = ui.frame(win, padx=14, pady=10)
    panel.pack(fill="both", expand=True)
    ui.label(panel, "词组库：打标时首选这些英文措辞；只收角色元素，场景不入库。", ui.A, 11, True).pack(fill="x")
    ui.label(
        panel,
        "共用层对所有套装生效，区分层只对当前套装生效。画面里看得见才用、看不见不写；词库外的可见细节照常描写。保存不会重打，之后重打标才用新词库。",
        fg=ui.M, size=9, wraplength=660, justify="left",
    ).pack(fill="x", pady=(2, 6))
    top = ui.row(panel)
    ui.label(top, "套装", fg=ui.M, size=9).pack(side="left")
    outfit_var = tk.StringVar(win)
    chooser = ui.combo(top, outfit_var, [k or "未分组" for k in keys], 24)
    chooser.pack(side="left", padx=(4, 0))
    chooser.current(keys.index(current["key"]))
    status = tk.StringVar(win, "")
    ui.label(top, textvariable=status, fg=ui.A, size=9).pack(side="left", padx=(10, 0))

    def text_box(parent, value, height, locked=False):
        scroll = ttk.Scrollbar(parent)
        scroll.pack(side="right", fill="y")
        text = tk.Text(parent, bg=ui.D, fg=ui.C, insertbackground=ui.C, font=(ui.FONT, 10),
                       wrap="word", height=height, padx=7, pady=5, undo=not locked,
                       yscrollcommand=scroll.set)
        scroll.configure(command=text.yview)
        text.pack(fill="both", expand=True)
        text.insert("1.0", value)
        if locked:
            text.configure(state="disabled")
        return text

    ui.label(panel, "共用层 · 所有套装通用（每行一个英文词组，如 silver twin-tails）", fg=ui.M, size=9).pack(
        fill="x", pady=(8, 2)
    )
    shared_box = text_box(panel, "\n".join(work["outfit_terms_shared"]), 4)
    scoped_title = tk.StringVar(win, "")
    ui.label(panel, textvariable=scoped_title, fg=ui.M, size=9).pack(fill="x", pady=(8, 2))
    core_box = text_box(panel, "", 5)
    ui.label(panel, "已采纳到本套装 extra（由下面的候选自动追加）", fg=ui.M, size=9).pack(fill="x", pady=(8, 2))
    extra_box = text_box(panel, "", 3, locked=True)

    ui.label(panel, "候选 · 逐行 词 / 次数 / 分类（勾选后采纳；场景类不可勾选）", fg=ui.M, size=9).pack(
        fill="x", pady=(8, 2)
    )
    area = ui.frame(panel, ui.D)
    area.pack(fill="both", expand=True)
    canvas = tk.Canvas(area, bg=ui.D, highlightthickness=0, height=120)
    sb = ttk.Scrollbar(area, command=canvas.yview)
    sb.pack(side="right", fill="y")
    canvas.configure(yscrollcommand=sb.set)
    canvas.pack(side="left", fill="both", expand=True)
    rows = ui.frame(canvas, ui.D)
    slot = canvas.create_window(0, 0, anchor="nw", window=rows)
    rows.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(slot, width=e.width))
    checks = {}

    def stash():
        key = current["key"]
        core_list = [t.strip() for t in core_box.get("1.0", "end-1c").splitlines() if t.strip()]
        row = dict(work["outfit_terms"].get(key, {}))
        row["core"] = core_list
        row.setdefault("extra", [])
        if row["core"] or row["extra"]:
            work["outfit_terms"][key] = row
        else:
            work["outfit_terms"].pop(key, None)

    def load_outfit():
        for child in rows.winfo_children():
            child.destroy()
        checks.clear()
        key = current["key"]
        row = work["outfit_terms"].get(key, {})
        core_box.delete("1.0", "end")
        core_box.insert("1.0", "\n".join(row.get("core", [])))
        extra_box.configure(state="normal")
        extra_box.delete("1.0", "end")
        extra_box.insert("1.0", "\n".join(row.get("extra", [])))
        extra_box.configure(state="disabled")
        scoped_title.set(f"区分层 · 仅 {key or '未分组'} 的 core 词（每行一个英文词组）")
        cands = work["outfit_term_candidates"].get(key, [])
        if not cands:
            ui.label(rows, "还没有候选。运行 python lora_studio/core/flow_terms.py --proj <project.json> --api <api.json> 生成。",
                     ui.M, 9).pack(anchor="w", padx=6, pady=6)
            return
        for cand in sorted(cands, key=lambda r: (-r.get("count", 1), norm(r.get("term", "")))):
            scope = cand.get("scope", "scene")
            text = f"{cand.get('term', '')}    ×{cand.get('count', 1)}    {_LABEL.get(scope, scope)}"
            var = tk.BooleanVar(win, False)
            box = tk.Checkbutton(
                rows, variable=var, text=text, bg=ui.D,
                fg=ui.M if scope == "scene" else ui.C, selectcolor=ui.D,
                activebackground=ui.D, activeforeground=ui.C, anchor="w",
                font=(ui.FONT, 10), state="disabled" if scope == "scene" else "normal",
            )
            box.pack(fill="x", padx=4, pady=1)
            checks[cand.get("term", "")] = var

    def switched(event=None):
        stash()
        current["key"] = keys[chooser.current()]
        status.set("")
        load_outfit()

    def shared_lines():
        return [t.strip() for t in shared_box.get("1.0", "end-1c").splitlines() if t.strip()]

    def adopt(layer):
        stash()
        picked = [term for term, var in checks.items() if var.get()]
        if not picked:
            status.set("先勾选要采纳的候选词。")
            return
        work["outfit_terms_shared"] = shared_lines()
        try:
            moved = accept(work, current["key"], picked, layer=layer)
        except ValueError as exc:
            status.set(str(exc))
            return
        shared_box.delete("1.0", "end")
        shared_box.insert("1.0", "\n".join(work["outfit_terms_shared"]))
        load_outfit()
        target = "共用层" if layer == "shared" else "本套装 extra"
        extra = f"，跳过重复 {len(picked) - len(moved)}" if len(moved) < len(picked) else ""
        status.set(f"已采纳 {len(moved)} 个到{target}{extra}（保存后生效）")

    def save():
        if app.busy:
            return
        stash()
        shared = shared_lines()
        cleaned = {}
        for key, row in work["outfit_terms"].items():
            core_list = [t for t in row.get("core", []) if isinstance(t, str) and t.strip()]
            extra = [t for t in row.get("extra", []) if isinstance(t, str) and t.strip()]
            if core_list or extra:
                cleaned[key] = {"core": core_list, "extra": extra}
        cands = {k: v for k, v in work["outfit_term_candidates"].items() if v}
        old = (app.outfit_terms, app.outfit_terms_shared, app.outfit_term_candidates)
        app.outfit_terms = cleaned
        app.outfit_terms_shared = shared
        app.outfit_term_candidates = copy.deepcopy(cands)
        try:
            app.persist()
        except Exception as exc:  # noqa: BLE001
            app.outfit_terms, app.outfit_terms_shared, app.outfit_term_candidates = old
            messagebox.showerror("保存词组库失败", str(exc), parent=win)
            return
        win.destroy()
        try:
            app.state_msg.set("词组库已保存；仅影响之后的重打标。")
        except AttributeError:
            pass

    load_outfit()
    chooser.bind("<<ComboboxSelected>>", switched)
    foot = ui.row(panel)
    ui.button(foot, "采纳到共用层", lambda: adopt("shared")).pack(side="left")
    ui.button(foot, "采纳到本套装", lambda: adopt("outfit")).pack(side="left", padx=6)
    ui.button(foot, "保存", save, True).pack(side="right")
    ui.button(foot, "取消", win.destroy).pack(side="right", padx=6)
    win.bind("<Escape>", lambda e: win.destroy())
    win.grab_set()
    return win


if __name__ == "__main__":
    raise SystemExit(main())
