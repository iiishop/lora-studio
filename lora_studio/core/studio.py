from importlib import import_module
from lora_studio.core import binding
import os, sys, ctypes, threading, queue, datetime, subprocess, json, re, traceback, copy, shutil
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog as fd, messagebox as mb
from tkinterdnd2 import TkinterDnD, DND_FILES
from PIL import Image, ImageTk, ImageDraw
from lora_studio.core import studio_core as core
from lora_studio.core import captions

ROOT = core.ROOT
BG = "#171b22"
P = "#21262e"
D = "#101318"
L = "#343c48"
C = "#e9eef6"
M = "#aeb9cb"
A = "#9cc9ff"
SEL = "#304965"
FONT = "Microsoft YaHei UI"
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


def frame(parent, bg=P, **kw):
    return tk.Frame(parent, bg=bg, **kw)


def label(parent, text="", fg=C, size=10, bold=False, **kw):
    return tk.Label(
        parent,
        text=text,
        bg=parent["bg"],
        fg=fg,
        font=(FONT, size, "bold" if bold else "normal"),
        anchor="w",
        **kw,
    )


def button(parent, text, command, primary=False, **kw):
    return tk.Button(
        parent,
        text=text,
        command=command,
        font=(FONT, 10, "bold" if primary else "normal"),
        bd=0,
        relief="flat",
        padx=10,
        pady=5,
        highlightthickness=0,
        bg=A if primary else L,
        fg=D if primary else C,
        activebackground="#bddcff" if primary else SEL,
        activeforeground=D if primary else C,
        disabledforeground="#778596",
        cursor="hand2",
        **kw,
    )


def row(parent, y=4):
    a = frame(parent, parent["bg"])
    a.pack(fill="x", pady=y)
    return a


def entry(p, v, width=10, show=""):
    return tk.Entry(
        p,
        textvariable=v,
        show=show,
        width=width,
        bg=D,
        fg=C,
        insertbackground=C,
        selectbackground=SEL,
        relief="flat",
        highlightthickness=1,
        highlightbackground=L,
        highlightcolor=A,
        font=(FONT, 10),
    )


def combo(p, v, choices, width=10, fn=None):
    x = ttk.Combobox(
        p, textvariable=v, values=tuple(choices), state="readonly", width=width, font=(FONT, 10)
    )
    x.bound_variable = v
    if fn:
        x.bind("<<ComboboxSelected>>", lambda e: fn())
    return x


def caption_base(cfg, item, settings):
    return (binding.instruction(cfg, item, settings.get("instruction", "")).strip()
            or "Describe the visible image in natural English.")


def effective_outfit(item, cfg):
    token = binding.effective(item, cfg).get("outfit", "")
    return token if isinstance(token, str) and token.strip() else ""


def caption_prompt(cfg, item, settings, fields):
    base = caption_base(cfg, item, settings)
    extra = settings.get("extra", "").strip()
    if extra:
        if captions.strip_turns(extra):
            base += "\nAdditional caption preferences (within the rules above):\n" + extra + "\n"
        else:
            base += "\n" + extra
    base = captions.length_prompt(base, fields)
    outfit = effective_outfit(item, cfg)
    notes = cfg.get("outfit_notes", {})
    note = notes.get(outfit) if outfit and isinstance(notes, dict) else None
    literal = ""
    if isinstance(note, str) and note.strip():
        literal += (
            "\n\nOutfit checklist (applies only to this crop and does not override the rules above):\n"
            + note
            + "\nUse these notes only to check details directly visible in this crop. "
            "Do not infer obscured, off-frame, or ambiguous details, assume every listed detail is present, "
            "or copy the checklist into the caption."
        )
    from lora_studio.core import flow_terms
    shared, scoped = flow_terms.prompt_terms(cfg, outfit)
    if shared or scoped:
        literal += (
            "\n\nPreferred English wording for this character. Use these exact phrases only when the "
            "described detail is clearly visible in this crop; never write a term whose detail is not visible. "
            "Visible character details that are not listed here must still be described normally. "
            "Do not paste this list into the caption."
        )
        if shared:
            literal += "\nShared character terms (apply to every outfit): " + ", ".join(shared)
        if scoped:
            literal += "\nPreferred terms for this outfit only: " + ", ".join(scoped)
    if literal:
        return captions.ScopedPrompt(base, literal)
    return base


def popup(owner, title):
    w = tk.Toplevel(owner, bg=BG)
    w.title(title)
    w.transient(owner)
    w.geometry("+%d+%d" % (owner.winfo_rootx() + 65, owner.winfo_rooty() + 50))
    return w


def startstyle(root):
    st = ttk.Style(root)
    st.theme_use("clam")
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))
    root.option_add("*TCombobox*Listbox.background", P)
    root.option_add("*TCombobox*Listbox.foreground", C)
    root.option_add("*TCombobox*Listbox.selectBackground", SEL)
    st.configure(
        ".",
        background=P,
        foreground=C,
        font=(FONT, 10),
        bordercolor=L,
        lightcolor=P,
        darkcolor=P,
        focuscolor=A,
    )
    st.configure("TCombobox", padding=4, arrowcolor=M, fieldbackground=D, background=L)
    st.map(
        "TCombobox",
        fieldbackground=[("readonly", D)],
        foreground=[("readonly", C)],
        selectbackground=[("readonly", D)],
        selectforeground=[("readonly", C)],
        background=[("active", SEL)],
    )
    st.configure(
        "Horizontal.TProgressbar",
        troughcolor=L,
        background=A,
        borderwidth=0,
        lightcolor=A,
        darkcolor=A,
    )
    st.configure("Vertical.TScrollbar", troughcolor=BG, background=L, arrowcolor=M, arrowsize=12)
    st.configure(
        "Treeview",
        rowheight=62,
        fieldbackground=P,
        background=P,
        foreground=C,
        borderwidth=0,
        font=(FONT, 9),
    )
    st.map("Treeview", background=[("selected", SEL)], foreground=[("selected", "white")])
    st.configure("TNotebook", borderwidth=0, tabmargins=0)
    st.configure("TNotebook.Tab", padding=(12, 6), foreground=M, background=BG)
    st.map("TNotebook.Tab", background=[("selected", P)], foreground=[("selected", A)])


class RegionEditor:
    def __init__(self, owner):
        self.owner = owner
        self.base = owner.items[owner.idx]
        self.im = core.photo(self.base["path"])
        self.w, self.h = self.im.size
        self.indices = [i for i, it in enumerate(owner.items) if it["path"] == self.base["path"]]
        self.original = [owner.items[i] for i in self.indices]
        self.refs = list(self.original)
        self.boxes = [tuple(it.get("region", (0, 0, self.w, self.h))) for it in self.refs]
        self.active = self.indices.index(owner.idx)
        self.drag = None
        self.scale = 0
        self.cached = None
        win = self.win = popup(owner, "多区域裁剪  /  " + Path(self.base["path"]).name)
        win.geometry("980x620")
        win.minsize(740, 460)
        win.grab_set()
        bar = row(win, 6)
        label(bar, "选框数量", M, 9).pack(side="left", padx=8)
        self.count = tk.StringVar(value=str(len(self.boxes)))
        spin = ttk.Spinbox(
            bar, from_=1, to=128, width=5, textvariable=self.count, command=self.resize_count
        )
        spin.pack(side="left", ipady=3)
        spin.bind("<Return>", lambda e: self.resize_count())
        button(bar, "设置", self.resize_count).pack(side="left", padx=4)
        button(bar, "新增", self.append).pack(side="left")
        button(bar, "删除当前", self.delete).pack(side="left", padx=4)
        self.which = ttk.Combobox(bar, state="readonly", width=12)
        self.which.pack(side="left", padx=6, ipady=3)
        self.which.bind("<<ComboboxSelected>>", lambda e: self.select(self.which.current()))
        button(bar, "恢复整图", self.restore).pack(side="right", padx=8)
        foot = row(win, 6)
        foot.pack_configure(side="bottom")
        button(foot, "应用选框", self.apply, True).pack(side="right", padx=8)
        button(foot, "取消", win.destroy).pack(side="right")
        self.note = label(foot, fg=A, size=9)
        self.note.pack(side="left", padx=10)
        label(
            win, "拖框内移动，拖角缩放。按住 Shift 拖动可重画当前框。重叠时用编号或 Tab 切换。", M, 9
        ).pack(side="bottom", anchor="w", padx=10, pady=3)
        self.cv = cv = tk.Canvas(win, bg=D, highlightthickness=0, width=100, height=100)
        cv.pack(fill="both", expand=True, padx=8)
        cv.bind("<Configure>", self.draw)
        cv.bind("<Button-1>", self.press)
        cv.bind("<B1-Motion>", self.motion)
        cv.bind("<ButtonRelease-1>", self.release)
        cv.bind("<Tab>", self.next_box)
        cv.focus_set()
        win.bind("<Escape>", lambda e: win.destroy())
        self.select(self.active)

    def next_box(self, e):
        self.select((self.active + 1) % len(self.boxes))
        return "break"

    def select(self, i):
        self.active = i
        self.drag = None
        self.which["values"] = [f"选框 {n+1}" for n in range(len(self.boxes))]
        self.which.current(i)
        self.count.set(str(len(self.boxes)))
        self.draw()

    def resize_count(self):
        try:
            n = int(self.count.get())
        except ValueError:
            n = 0
        if not 1 <= n <= 128:
            self.count.set(str(len(self.boxes)))
            return mb.showerror("选框数量", "请输入 1 到 128 的整数。", parent=self.win)
        prev = len(self.boxes)
        if n == prev:
            return
        if n < prev:
            del self.boxes[n:]
            del self.refs[n:]
        elif prev == 1 and self.boxes[0] == (0, 0, self.w, self.h) and self.w >= 16 * n:
            self.boxes = [
                (round(i * self.w / n), 0, round((i + 1) * self.w / n), self.h) for i in range(n)
            ]
            self.refs.extend([None] * (n - prev))
        else:
            for i in range(prev, n):
                x = round(self.w * (0.1 + 0.05 * (i % 6)))
                y = round(self.h * (0.1 + 0.05 * (i % 6)))
                self.boxes.append((x, y, x + round(self.w * 0.55), y + round(self.h * 0.55)))
                self.refs.append(None)
        self.select(n - 1)

    def append(self):
        self.count.set(str(len(self.boxes) + 1))
        self.resize_count()

    def delete(self):
        if len(self.boxes) > 1:
            self.boxes.pop(self.active)
            self.refs.pop(self.active)
            self.select(min(self.active, len(self.boxes) - 1))

    def restore(self):
        self.boxes = [(0, 0, self.w, self.h)]
        self.refs = [self.refs[self.active] or self.base]
        self.select(0)

    def screen(self, x, y):
        return self.ox + x * self.scale, self.oy + y * self.scale

    def point(self, e):
        return (
            min(self.w, max(0, round((e.x - self.ox) / self.scale))),
            min(self.h, max(0, round((e.y - self.oy) / self.scale))),
        )

    def draw(self, e=None):
        cv = self.cv
        W, H = cv.winfo_width(), cv.winfo_height()
        if min(W, H) < 20:
            return
        self.scale = min((W - 18) / self.w, (H - 18) / self.h)
        size = max(1, round(self.w * self.scale)), max(1, round(self.h * self.scale))
        self.ox, self.oy = (W - size[0]) // 2, (H - size[1]) // 2
        if size != self.cached:
            self.bg = ImageTk.PhotoImage(self.im.resize(size, Image.Resampling.LANCZOS))
            self.cached = size
        cv.delete("all")
        cv.create_image(self.ox, self.oy, image=self.bg, anchor="nw")
        for i in [j for j in range(len(self.boxes)) if j != self.active] + [self.active]:
            l, t, r, b = self.boxes[i]
            x, y = self.screen(l, t)
            u, v = self.screen(r, b)
            sel = i == self.active
            color = "#ffcd72" if sel else A
            cv.create_rectangle(x, y, u, v, outline=D, width=4 if sel else 3)
            cv.create_rectangle(x, y, u, v, outline=color, width=2 if sel else 1)
            cv.create_rectangle(x + 5, y + 5, x + 35, y + 24, fill=color, outline=D)
            cv.create_text(x + 20, y + 14, text=str(i + 1), fill=D, font=(FONT, 9, "bold"))
            if sel:
                for a in (x, u):
                    for b1 in (y, v):
                        cv.create_rectangle(a - 4, b1 - 4, a + 4, b1 + 4, fill=color, outline=D)
                self.note.config(
                    text=f"第 {i+1} 框   {r-l} × {b-t} px     /     应用后共 {len(self.boxes)} 个样本，原文件不变"
                )

    def press(self, e):
        self.cv.focus_set()
        x, y = self.point(e)
        mode = "new"
        start = (x, y)
        if not e.state & 1:
            l, t, r, b = self.boxes[self.active]
            for a in (l, r):
                for h in (t, b):
                    if max(abs(x - a), abs(y - h)) * self.scale <= 8:
                        self.drag = (
                            "new",
                            (r if a == l else l, b if h == t else t),
                            self.boxes[self.active],
                        )
                        return
            for i in [self.active] + list(reversed(range(len(self.boxes)))):
                l, t, r, b = self.boxes[i]
                if l <= x <= r and t <= y <= b:
                    self.select(i)
                    mode = "move"
                    break
        self.drag = (mode, start, self.boxes[self.active])

    def motion(self, e):
        if not self.drag:
            return
        mode, (a, h), (l, t, r, b) = self.drag
        x, y = self.point(e)
        if mode == "move":
            dx = max(-l, min(self.w - r, x - a))
            dy = max(-t, min(self.h - b, y - h))
            rect = (l + dx, t + dy, r + dx, b + dy)
        else:
            rect = (min(a, x), min(h, y), max(a, x), max(h, y))
        self.boxes[self.active] = rect
        self.draw()

    def release(self, e):
        if not self.drag:
            return
        l, t, r, b = self.boxes[self.active]
        if min(r - l, b - t) < 16:
            self.boxes[self.active] = self.drag[2]
        self.drag = None
        self.draw()

    def apply(self):
        if self.count.get() != str(len(self.boxes)):
            self.resize_count()
            return
        if self.drag:
            return
        if any(min(r - l, b - t) < 16 for l, t, r, b in self.boxes):
            return mb.showerror("选框太小", "每条边至少 16 像素，请调整。", parent=self.win)
        removed = sum(not any(it is ref for ref in self.refs) for it in self.original)
        if removed and not mb.askyesno(
            "减少区域",
            f"将从项目移除 {removed} 个原有区域及各自标注，继续？",
            parent=self.win,
            default="no",
        ):
            return
        group = []
        for i, (rect, ref) in enumerate(zip(self.boxes, self.refs), 1):
            it = copy.deepcopy(ref or self.base)
            if ref is None or tuple(it.get("region", (0, 0, self.w, self.h))) != rect:
                it.update(x=0.5, y=0.5, z=1.0, ratio="原比例", via="区域")
            if len(self.boxes) == 1 and rect == (0, 0, self.w, self.h):
                it.pop("region", None)
                it.pop("region_no", None)
            else:
                it.update(region=list(rect), region_no=i)
            group.append(it)
        w = self.owner
        first = self.indices[0]
        ids = set(self.indices)
        items = (
            w.items[:first]
            + group
            + [it for j, it in enumerate(w.items) if j > first and j not in ids]
        )
        self.win.destroy()
        w.history_tags.clear()
        w.idx = -1
        w.im = None
        w.items = []
        w.thumb = []
        w.tree.delete(*w.tree.get_children())
        w.add(items)
        target = str(first + self.active)
        w.tree.focus(target)
        w.tree.selection_set(target)
        w.tree.see(target)
        w.pick()
        w.persist()
        w.state_msg.set(f"本图已设 {len(group)} 个样本，请逐框检查标注与最终构图。")


class Studio(TkinterDnD.Tk):
    def __init__(self, home=ROOT / "projects"):
        super().__init__()
        self.title("MOSS Studio   /   LoRA 训练工作台")
        self.configure(bg=BG)
        self.home = home
        home.mkdir(exist_ok=True, parents=True)
        self.geometry(
            f"{min(self.winfo_screenwidth()-50,1350)}x{min(self.winfo_screenheight()-85,850)}"
        )
        self.minsize(1020, 650)
        startstyle(self)
        self.jobs = queue.Queue()
        self.busy = ""
        self.stop = threading.Event()
        self.proc = None
        self.last = None
        self.thumb = []
        self.drag = None
        self.key = ""
        self.items = []
        self.outfit_notes = {}
        self.workflow = {}
        self.outfit_terms = {}
        self.outfit_terms_shared = []
        self.outfit_term_candidates = {}
        self.idx = -1
        self.im = None
        self.project = None
        self.pending = None
        self.loading = True
        self.v = {
            k: (tk.BooleanVar(value=x) if type(x) == bool else tk.StringVar(value=x))
            for k, x in core.preset("角色", 0).items()
        }
        self.ratio = tk.StringVar(value="自动")
        self.source = tk.StringVar(value="本机 BLIP")
        self.auto = tk.BooleanVar(value=True)
        self.state_msg = tk.StringVar(value="就绪")
        self.titlevar = tk.StringVar()
        self.zoomtext = tk.StringVar(value="100%")
        self.api = {"url": "http://127.0.0.1:11434/v1", "model": "", "instruction": captions.DEFAULT}
        try:
            self.api.update(json.loads((home / "api.json").read_text(encoding="utf8")))
        except (OSError, ValueError):
            pass
        top = frame(self, BG)
        top.pack(fill="x", padx=14, pady=10)
        label(top, "MOSS", A, 15, True).pack(side="left")
        label(top, "  Studio", C, 14).pack(side="left", padx=(0, 18))
        for text, fn in [("新建", self.new), ("打开", self.open_project), ("保存", self.manual_save)]:
            button(top, text, fn).pack(side="left", padx=2)
        label(top, fg=M, textvariable=self.titlevar).pack(side="left", padx=12)
        for text, fn in [
            ("版本对比", self.gallery),
            ("训练日志", self.logs),
            ("视觉 API", self.api_dialog),
        ]:
            button(top, text, fn).pack(side="right", padx=3)
        foot = frame(self, BG)
        foot.pack(side="bottom", fill="x", padx=15, pady=9)
        self.go = button(foot, "开始训练", self.start, True, width=14)
        self.go.pack(side="right")
        self.cancel = button(foot, "停止", self.abort, state="disabled")
        self.cancel.pack(side="right", padx=8)
        self.flow_btn = tk.Menubutton(foot, text="训练流程 ▴", direction="above", bg=L, fg=C,
                                      activebackground=SEL, activeforeground=C, relief="flat", bd=0,
                                      padx=10, pady=5, font=(FONT, 10), cursor="hand2", takefocus=True)
        self.flow_menu = tk.Menu(self.flow_btn, tearoff=False, bg=P, fg=C, font=(FONT, 10),
                                 activebackground=SEL, activeforeground=C)
        self.flow_btn.configure(menu=self.flow_menu)
        for title, module in (("采样与标注", "flow_sampling"), ("固定验收题库", "flow_exam"),
                              ("快照与缓存", "flow_snapshot")):
            self.flow_menu.add_command(label=title, command=lambda name=module: self.flow_open(name))
        self.flow_btn.pack(side="right")
        self.prog = ttk.Progressbar(foot, length=175, mode="determinate")
        self.prog.pack(side="right", padx=10)
        label(foot, textvariable=self.state_msg, fg=M).pack(side="left", fill="x", expand=True)
        main = frame(self, BG)
        main.pack(fill="both", expand=True, padx=12)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(0, weight=1)
        left = frame(main)
        left.grid(row=0, column=0, sticky="nsew")
        tools = row(left, 9)
        for t, fn in [("加图片", self.choose), ("文件夹", self.folder), ("移除", self.remove)]:
            button(tools, t, fn).pack(side="left", padx=3)
        self.count = label(left, fg=M, size=9)
        self.count.pack(side="bottom", fill="x", padx=8, pady=8)
        self.tree = ttk.Treeview(left, show="tree", selectmode="extended")
        self.tree.column("#0", width=195, minwidth=160, stretch=True)
        sb = ttk.Scrollbar(left, command=self.tree.yview)
        sb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(expand=True, fill="both")
        self.tree.bind("<<TreeviewSelect>>", self.pick)
        middle = frame(main, BG)
        middle.grid(row=0, column=1, padx=9, sticky="nsew")
        bar = row(middle, 2)
        combo(bar, self.ratio, core.RATIOS, 7, self.change_ratio).pack(side="left")
        button(bar, "重算本张", self.refit).pack(side="left", padx=4)
        button(bar, "批量裁图", self.allfit).pack(side="left")
        button(bar, "多区域", self.regions, True).pack(side="left", padx=3)
        for t, f in [("+", lambda: self.zoom(1.1)), ("−", lambda: self.zoom(0.91))]:
            button(bar, t, f).pack(side="right", padx=1)
        label(bar, textvariable=self.zoomtext, fg=M, size=9).pack(side="right", padx=6)
        self.caption = tk.Text(
            middle,
            height=4,
            wrap="word",
            font=(FONT, 10),
            padx=10,
            pady=8,
            bg=P,
            fg=C,
            insertbackground=C,
            relief="flat",
            undo=True,
            selectbackground=SEL,
        )
        final = frame(middle, BG)
        final.pack(side="bottom", fill="x", pady=(3, 0))
        label(final, "实际标注", M, 9).pack(side="left", padx=(0, 8))
        self.final_line = label(final, fg=A, size=9, width=12)
        self.final_line.pack(side="left", fill="x", expand=True)
        self.final_line.bind("<Button-1>", lambda e: self.coverage())
        self.final_line.configure(cursor="hand2")
        self.caption.pack(side="bottom", fill="x")
        self.caption.bind("<<Modified>>", self.dirty_caption)
        self.slot = "caption"
        lengths = frame(middle, BG)
        lengths.pack(side="bottom", fill="x", pady=(0, 3))
        label(lengths, "训练标注", M, 9).pack(side="left", padx=(0, 5))
        self.length_box = combo(
            lengths, self.v["caption_mode"], ["短", "中", "长", "混合"], 5, self.switch_length
        )
        self.length_box.pack(side="left")
        self.slot_buttons = {}
        for title, field in core.CAP_FIELDS.items():
            btn = button(lengths, title, lambda k=field: self.switch_length(k))
            btn.pack(side="left", padx=(4, 0))
            self.slot_buttons[field] = btn
        button(lengths, "看全文", self.show_captions).pack(side="right")
        cb = frame(middle, BG)
        cb.pack(side="bottom", fill="x", pady=3)
        self.caption_menu = tk.Menubutton(
            cb,
            text="更多打标",
            relief="flat",
            bg=L,
            fg=C,
            font=(FONT, 10),
            activebackground=SEL,
            activeforeground=C,
            padx=6,
            pady=4,
        )
        self.caption_menu.pack(side="left")
        menu = tk.Menu(
            self.caption_menu,
            tearoff=False,
            bg=P,
            fg=C,
            activebackground=SEL,
            activeforeground=C,
            font=(FONT, 10),
        )
        self.caption_menu.config(menu=menu)
        menu.add_command(label="打标选中", command=lambda: self.annotate("selected"))
        menu.add_command(label="全部重打", command=lambda: self.annotate("all"))
        menu.add_separator()
        menu.add_command(label="精简选中描述（先预览）", command=self.review_text)
        menu.add_command(label="打标策略与套装", command=lambda: self.nb.select(1))
        combo(cb, self.source, ["本机 BLIP", "视觉 API"], 10).pack(side="left", padx=6)
        button(cb, "补全空白", lambda: self.annotate(True)).pack(side="right")
        button(cb, "打标本张", lambda: self.annotate(False)).pack(side="right", padx=4)
        self.info = label(middle, fg=M, size=9)
        self.info.pack(side="bottom", fill="x", pady=(6, 0))
        self.canvas = tk.Canvas(middle, bg=D, highlightthickness=0, width=200, height=100)
        self.canvas.pack(fill="both", expand=True, pady=(6, 0))
        self.canvas.bind("<Configure>", self.paint)
        self.canvas.bind("<Button-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.motion)
        self.canvas.bind("<MouseWheel>", lambda e: self.zoom(1.1 if e.delta > 0 else 0.91))
        for w in (self.tree, self.canvas):
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>", lambda e: self.import_paths(self.tk.splitlist(e.data)))
        side = frame(main, width=324)
        side.grid(row=0, column=2, sticky="nsew")
        side.pack_propagate(False)
        self.inspector(side)
        for k, var in self.v.items():
            var.trace_add("write", self.debounce)
        self.bind("<Control-s>", lambda e: self.manual_save())
        self.bind("<Control-o>", lambda e: self.open_project())
        self.bind("<Control-i>", lambda e: self.choose())
        self.protocol("WM_DELETE_WINDOW", self.close)
        paths = sorted(home.glob("*/project.json"), key=lambda p: p.stat().st_mtime)
        if paths:
            self.load(paths[-1])
        else:
            self.new()
        self.after(100, self.pump)

    def inspector(self, side):
        head = frame(side)
        head.pack(fill="x", padx=12, pady=(10, 4))
        label(head, "训练方案", C, 11, True).pack(side="left")
        combo(head, self.v["kind"], core.KINDS, 9, self.switch).pack(side="right")
        body = frame(side)
        body.pack(fill="x", padx=12)
        line = row(body, 3)
        label(line, "底模", M, 9).pack(side="left", padx=(0, 5))
        button(line, "探查", self.scan_bases).pack(side="right", padx=(4, 0))
        self.base_box = combo(line, self.v["base"], core.BASES, 10)
        self.base_box.pack(side="left", fill="x", expand=True)
        self.field(body, "输出名", "name")
        self.field(body, "触发词", "trigger")
        self.nb = nb = ttk.Notebook(side)
        nb.pack(fill="both", expand=True, pady=(8, 0))
        pages = []
        for title in ["训练", "套装", "预览", "高级"]:
            tab = frame(nb)
            nb.add(tab, text=title)
            a = frame(tab)
            a.pack(fill="both", expand=True, padx=12, pady=7)
            pages.append(a)
        a, looks, b, d = pages
        self.look_panel(looks)
        line = row(a)
        tk.Checkbutton(
            line,
            variable=self.auto,
            text="随图数推荐",
            bg=P,
            fg=C,
            selectcolor=D,
            activebackground=P,
            activeforeground=A,
            font=(FONT, 10),
            command=self.switch,
        ).pack(side="left")
        button(line, "套用推荐", self.recommend).pack(side="right")
        for title, k, options in [
            ("尺寸基准", "res", (512, 640, 768, 896, 1024)),
            ("学习率", "lr", None),
            ("Rank", "rank", None),
            ("Alpha", "alpha", None),
            ("总步数", "steps", None),
            ("每 N 步保存", "every", None),
        ]:
            self.field(a, title, k, options)
        self.summary = label(a, fg=A, size=9, wraplength=275, justify="left")
        self.summary.pack(fill="x", pady=(8, 4))
        label(
            a, "推荐值是起点。手改步数和学习率后，\n关闭随图数推荐可保留设置。", M, 9, justify="left"
        ).pack(fill="x")
        tk.Checkbutton(
            b,
            text="每版生成同种子样图",
            variable=self.v["preview"],
            bg=P,
            fg=C,
            selectcolor=D,
            activebackground=P,
            activeforeground=A,
            font=(FONT, 10),
        ).pack(anchor="w")
        for title, k in [
            ("正向描述 · 多组共用，单张留空取首图", "prompt"),
            ("负向提示词", "negative"),
        ]:
            label(b, title, M, 9).pack(fill="x", pady=(8, 3))
            entry(b, self.v[k]).pack(fill="x", ipady=4)
        tools = row(b, 4)
        button(
            tools, "用当前描述", lambda: self.v["prompt"].set(self.caption.get("1.0", "end-1c"))
        ).pack(side="left")
        self.variants_btn = button(tools, "预览组合", self.variant_dialog)
        self.variants_btn.pack(side="right")
        self.field_pair(b, ("固定种子", "seed"), ("预览边长", "side"))
        self.field_pair(b, ("采样步数", "sample"), ("CFG", "cfg"))
        label(b, "采样会暂停训练，组合越多耗时越长。", M, 9).pack(anchor="w", pady=4)
        self.field(d, "优化器", "optim", ["AdamW8bit", "AdamW"])
        self.field(d, "调度", "scheduler", ["constant", "cosine", "linear"])
        self.field_pair(d, ("批量大小", "batch"), ("梯度累积", "accum"))
        self.field(d, "换出层数", "swap")
        tk.Checkbutton(
            d,
            variable=self.v["label_line"],
            text="每图追加纯标签候选行（只含触发词+皮肤词）",
            bg=P,
            fg=C,
            selectcolor=D,
            activebackground=P,
            activeforeground=A,
            font=(FONT, 9),
            command=self.stats,
        ).pack(anchor="w", pady=(4, 0))
        label(d, "训练时随机抽候选：描述行学细节，标签行让 token 单独可出图。", M, 9).pack(
            anchor="w", pady=(0, 2)
        )
        self.warm_note = label(d, fg=A, size=9, width=25)
        self.warm_note.pack(fill="x", pady=(5, 1))
        tools = row(d, 3)
        button(tools, "选择旧 LoRA", self.choose_weights).pack(side="left")
        button(tools, "改为从头训练", self.clear_source).pack(side="right")
        label(d, "只继承权重，步数从零计。请混入旧图。", M, 9).pack(anchor="w", pady=2)
        tools = row(d, 3)
        button(tools, "选择续训状态", self.choose_resume).pack(side="left")
        button(tools, "取消续训状态", lambda: self.set_resume(None)).pack(side="right")
        label(d, "状态保留优化器、步数与随机状态，步数填新增。", M, 9).pack(anchor="w", pady=2)
        tools = row(d, 3)
        button(tools, "检查数据", self.audit_data).pack(side="left")
        button(tools, "仅导出训练集与配置", lambda: self.start(True)).pack(side="right")
        button(tools, "打开项目目录", lambda: os.startfile(self.project.parent)).pack(side="right", padx=4)

    def flow_open(self, name):
        if self.busy:
            self.state_msg.set("请等当前任务结束后再调整训练流程。")
            return
        self.sync()
        try:
            return import_module(f".{name}", __package__).edit(self)
        except (OSError, ValueError) as exc:
            mb.showerror("训练流程", str(exc), parent=self)

    def flow_report(self, items, cfg):
        from lora_studio.core import flow_sampling, flow_exam, flow_snapshot
        return "\n\n".join((
            "▸ 采样与标注\n" + flow_sampling.summary(items, cfg),
            "▸ 固定验收\n" + flow_exam.summary(items, cfg),
            "▸ 数据快照与缓存\n" + flow_snapshot.summary(items, cfg, self.project),
        ))

    def confirm_plan(self, text):
        win = popup(self, "开始训练前核对")
        win.geometry(f"660x{min(600, self.winfo_screenheight()-130)}")
        win.minsize(450, 310)
        label(win, "训练计划", A, 12, True).pack(anchor="w", padx=15, pady=(12, 4))
        actions = row(win, 10)
        actions.pack_configure(side="bottom", padx=14)
        accepted = False

        def accept():
            nonlocal accepted
            accepted = True
            win.destroy()

        button(actions, "按此计划开始", accept, True).pack(side="right")
        cancel = button(actions, "返回检查", win.destroy)
        cancel.pack(side="right", padx=8)
        panel = frame(win, D)
        panel.pack(fill="both", expand=True, padx=14, pady=4)
        bar = ttk.Scrollbar(panel)
        bar.pack(side="right", fill="y")
        view = tk.Text(panel, bg=D, fg=C, selectbackground=SEL, font=(FONT, 10), wrap="word",
                       padx=12, pady=9, bd=0, spacing3=4, yscrollcommand=bar.set)
        bar.configure(command=view.yview)
        view.pack(fill="both", expand=True)
        view.tag_configure("section", foreground=A, font=(FONT, 10, "bold"), spacing1=6)
        for line in text.splitlines():
            view.insert("end", line + "\n", "section" if line.startswith("▸ ") else ())
        view.configure(state="disabled")
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        cancel.focus_set()
        self.wait_window(win)
        return accepted

    def audit_data(self):
        if self.busy:
            return
        notes = core.audit(self.items, self.values())
        if not notes:
            return mb.showinfo("数据检查", "没有发现明显问题。", parent=self)
        mb.showinfo("数据检查", "\n".join("· " + n for n in notes), parent=self)

    def scan_bases(self):
        if self.busy:
            return
        found, excluded = core.discover_bases(core.BASE_ROOTS, core.BASE_ALIASES)
        core.BASES, core.EXCLUDED = found, excluded
        self.base_box.configure(values=tuple(found))
        current = self.v["base"].get()
        if not current and found:
            self.v["base"].set(next(iter(found)))
        msg = [f"通过结构检查：{len(found)} 个（不代表已试训）"]
        msg.extend(f"{k}  /  {v.name}" for k, v in found.items())
        if current and current not in found:
            msg.append("当前项目底模不可用，请重新选择。")
        if excluded:
            msg.append("\n未加入下拉框：")
            msg.extend(f"{p.name}：{reason}" for p, reason in excluded.items())
        mb.showinfo("MOSS 底模探查", "\n".join(msg), parent=self)

    def field_pair(self, parent, left, right):
        line = row(parent, 3)
        for i, (title, key) in enumerate((left, right)):
            label(line, title, M, 9).grid(row=0, column=2 * i, padx=(10 if i else 0, 5), sticky="w")
            line.columnconfigure(2 * i + 1, weight=1)
            entry(line, self.v[key], width=7 if key == "seed" else 4).grid(
                row=0, column=2 * i + 1, sticky="ew", ipady=4
            )

    def look_panel(self, pane):
        self.folder_maps = {}
        self.last_root = ""
        self.history_tags = []
        self.group_var = tk.StringVar()
        self.part_input = tk.StringVar()
        self.parts_cache = None
        line = row(pane, 2)
        self.structure = combo(line, self.v["role_mode"], binding.ROLES, 11, self.policy_change)
        self.structure.pack(side="left", fill="x", expand=True)
        self.policy_box = combo(line, self.v["policy"], binding.POLICIES, 9, self.policy_change)
        self.policy_box.pack(side="right", padx=(4, 0))
        line = row(pane, 2)
        self.selection_note = label(line, fg=A, size=9)
        self.selection_note.pack(side="left")
        self.undo_btn = button(line, "撤销", self.undo_tags)
        self.undo_btn.pack(side="right")
        button(line, "同组", self.select_group).pack(side="right", padx=4)
        self.group_title = label(pane, "", M, 9)
        self.group_title.pack(fill="x", pady=(3, 1))
        line = row(pane, 2)
        self.group_box = ttk.Combobox(line, textvariable=self.group_var, font=(FONT, 10), width=13)
        self.group_box.pack(side="left", fill="x", expand=True)
        self.group_box.bind("<Return>", lambda e: self.assign_outfit(self.group_var.get()))
        button(line, "应用", lambda: self.assign_outfit(self.group_var.get()), True).pack(
            side="left", padx=4
        )
        button(line, "清空", lambda: self.assign_outfit("")).pack(side="left")
        line = row(pane, 2)
        button(line, "打标备注", self.outfit_notes_dialog).pack(side="left")
        button(line, "词组库", self.outfit_terms_dialog).pack(side="left", padx=(4, 0))
        button(line, "仅重打当前皮肤", lambda: self.annotate("outfit")).pack(side="left", padx=4)
        self.part_panel = frame(pane)
        self.mode_note = label(pane, "", M, 9, wraplength=270, justify="left")
        self.parts_title = label(self.part_panel, "组件", M, 9)
        self.parts_title.pack(fill="x", pady=(3, 1))
        line = row(self.part_panel, 2)
        box = entry(line, self.part_input)
        box.pack(side="left", fill="x", expand=True, ipady=4)
        box.bind("<Return>", lambda e: self.add_parts())
        button(line, "添加部件", self.add_parts).pack(side="right", padx=(4, 0))
        bottom = row(pane, 3)
        bottom.pack_configure(side="bottom")
        button(bottom, "按目录导入", self.group_folder).pack(side="left")
        button(bottom, "组合统计", self.coverage).pack(side="left", padx=2)
        button(bottom, "目录映射", lambda: self.group_folder(False)).pack(side="left")
        button(bottom, "教程", lambda: os.startfile(ROOT / "docs/多套装训练.md")).pack(side="right")
        self.part_area = frame(self.part_panel, D)
        self.part_area.pack(fill="both", expand=True, pady=4)
        self.part_canvas = tk.Canvas(self.part_area, bg=D, height=50, width=100, highlightthickness=0)
        sb = ttk.Scrollbar(self.part_area, command=self.part_canvas.yview)
        sb.pack(side="right", fill="y")
        self.part_canvas.configure(yscrollcommand=sb.set, yscrollincrement=28)
        self.part_canvas.pack(side="left", fill="both", expand=True)
        self.part_rows = frame(self.part_canvas, D)
        slot = self.part_canvas.create_window(0, 0, anchor="nw", window=self.part_rows)
        self.part_rows.bind(
            "<Configure>",
            lambda e: self.part_canvas.configure(scrollregion=self.part_canvas.bbox("all")),
        )
        self.part_canvas.bind(
            "<Configure>", lambda e: self.part_canvas.itemconfigure(slot, width=e.width)
        )
        self.part_canvas.bind("<MouseWheel>", self.part_scroll)
        self.tree.bind("<Control-a>", self.select_all)

    def policy_change(self):
        self.persist()
        self.state_msg.set("已更改策略，已有描述和手填预览不变。可用「更多打标」精简或重打。")

    def show_strategy(self, cfg):
        kind = cfg["kind"]
        role = kind == "角色"
        garment = kind == "服装"
        if role or garment:
            var = self.v["role_mode" if role else "garment_mode"]
            self.structure.configure(
                textvariable=var, values=binding.ROLES if role else binding.GARMENTS, state="readonly"
            )
        else:
            self.structure.configure(textvariable="", values=("普通标注",), state="disabled")
            self.structure.set("普通标注")
        self.group_title.config(
            text=(
                "皮肤词   /   一套一个词，日常散图留空"
                if role
                else "套装词   /   共用词已填在触发词时留空"
            )
        )
        if binding.parts_on(cfg):
            self.mode_note.pack_forget()
            if not self.part_panel.winfo_manager():
                self.part_panel.pack(fill="both", expand=True)
            self.parts_title.config(
                text=(
                    "勾选实际出现的部件，每件一个词"
                    if garment and cfg["garment_mode"] == binding.GARMENTS[2]
                    else "不勾选为本体，勾选追加部件词"
                )
            )
        else:
            self.part_panel.pack_forget()
            if not self.mode_note.winfo_manager():
                self.mode_note.pack(fill="x", pady=9)
            tip = (
                "角色词 + 皮肤词。无皮肤词的散图可保留普通穿着。"
                if role
                else "完整套装由触发词表示。要控制配饰，请切换为本体 + 可选组件。"
            )
            if cfg["policy"] == "跟随类型":
                tip += "\n本机 BLIP 提取动作和场景短语；视觉 API 按策略生成描述。"
            else:
                tip += "\n当前打标策略可能写入服装细节。"
            self.mode_note.config(text=tip + "\n已有部件暂不导出，原描述不会自动更改。")

    def part_scroll(self, e):
        self.part_canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
        return "break"

    def select_all(self, e=None):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def selected_items(self):
        return [self.items[int(i)] for i in self.tree.selection()]

    def select_group(self):
        if self.idx < 0:
            return
        key = self.items[self.idx].get("outfit", "")
        self.tree.selection_set(
            [str(i) for i, it in enumerate(self.items) if it.get("outfit", "") == key]
        )

    def refresh_looks(self, reset=False):
        cfg = self.values()
        self.show_strategy(cfg)
        selected = self.selected_items()
        if reset:
            groups = {it.get("outfit", "") for it in selected}
            self.group_var.set(next(iter(groups)) if len(groups) == 1 else "")
            self.part_input.set("")
        self.selection_note.config(
            text=f"已选 {len(selected)} 张"
            + (" · 混合" if len({it.get("outfit", "") for it in selected}) > 1 else "")
        )
        self.undo_btn.config(state="normal" if self.history_tags else "disabled")
        outfits = [effective_outfit(it, cfg) for it in self.items]
        self.group_box["values"] = list(dict.fromkeys(
            core.tokens(self.v["outfit_bank"].get(), *outfits) + [key for key in outfits if key]
        ))
        parts = core.tokens(
            self.v["part_bank"].get(), *(tag for it in self.items for tag in it.get("parts", []))
        )
        if cfg["kind"] == "服装" and cfg["garment_mode"] == binding.GARMENTS[2]:
            parts = core.tokens(
                *parts, "top clothes", "skirt", "stockings", "shoes", "glasses", "hat"
            )
        chosen = [set(t.casefold() for t in it.get("parts", [])) for it in selected]
        key = (tuple(parts), tuple(self.tree.selection()), tuple(tuple(sorted(x)) for x in chosen))
        if self.parts_cache != key:
            self.parts_cache = key
            for child in self.part_rows.winfo_children():
                child.destroy()
            if not parts:
                label(
                    self.part_rows,
                    "例如：cape, witch hat\n逗号分隔多个部件，回车添加。",
                    M,
                    9,
                    justify="left",
                ).pack(anchor="w", padx=8, pady=6)
            self.part_rows.columnconfigure((0, 1), weight=1, uniform="parts")
            for n, tag in enumerate(parts):
                count = sum(tag.casefold() in tags for tags in chosen)
                value = tk.IntVar(value=int(bool(count) and count == len(chosen)))
                title = tag + (f"   ({count}/{len(chosen)})" if 0 < count < len(chosen) else "")
                cb = tk.Checkbutton(
                    self.part_rows,
                    text=title,
                    variable=value,
                    anchor="w",
                    bg=D,
                    fg=C,
                    font=(FONT, 10),
                    activebackground=SEL,
                    activeforeground=C,
                    selectcolor=P,
                    wraplength=106,
                    state="normal" if selected else "disabled",
                    justify="left",
                    pady=3,
                    command=lambda v=value, t=tag: (
                        self.assign_parts([t], []) if v.get() else self.assign_parts([], [t])
                    ),
                )
                cb.bound_variable = value
                cb.grid(row=n // 2, column=n % 2, sticky="ew")
                cb.bind("<MouseWheel>", self.part_scroll)
        text = "选图后用 Ctrl / Shift 多选，批量指定套装和部件"
        if self.idx >= 0:
            item = self.items[self.idx]
            text = (
                core.caption_for(
                    self.v["trigger"].get(),
                    dict(binding.effective(item, cfg), caption=item.get(self.slot, "")),
                )
                or "等待填写标注"
            )
        self.final_line.config(text=text)
        self.warm_note.config(
            text=(
                ("状态续训  /  " + Path(self.v["resume"].get()).name)
                if self.v["resume"].get()
                else (
                    "继续训练  /  " + Path(self.v["weights"].get()).name
                    if self.v["weights"].get()
                    else "从底模重训   /   新旧素材一起使用"
                )
            )
        )
        self.go.config(
            text="继续训练"
            if self.v["weights"].get() or self.v["resume"].get()
            else "开始训练"
        )
        from lora_studio.core import flow_exam
        try:
            cfg = self.values()
            n = len(core.variants(cfg, self.items))
            exam = flow_exam.active(cfg)
            self.variants_btn.config(text=f"固定验收 · {n}" if exam else f"预览组合 · {n or 1}")
        except ValueError:
            self.variants_btn.config(text="检查固定验收")

    def assign_outfit(self, name):
        terms = core.tokens(name)
        if len(terms) > 1 or (not terms and name != ""):
            return mb.showerror("套装词", "只填一个套装名，其他部件填在下方。", parent=self)
        self.apply_selection(terms[0] if terms else "", [], [])

    def add_parts(self):
        tags = core.tokens(self.part_input.get())
        if not tags:
            return
        if self.selected_items():
            self.assign_parts(tags, [])
        else:
            self.v["part_bank"].set(", ".join(core.tokens(self.v["part_bank"].get(), *tags)))
            self.part_input.set("")
            self.persist()
            self.state_msg.set("已加入部件库，选中图片后勾选即可应用。")

    def assign_parts(self, add, remove):
        if self.v["kind"].get() == "角色" and add:
            self.v["role_mode"].set(binding.ROLES[1])
        self.apply_selection(None, add, remove)

    def apply_selection(self, group, add, remove):
        ids = [int(x) for x in self.tree.selection()]
        if not ids:
            self.state_msg.set("请先在左侧选择图片。")
            return
        self.sync()
        before = [
            (i, self.items[i].get("outfit", ""), self.items[i].get("parts", [])[:]) for i in ids
        ]
        self.history_tags = (self.history_tags + [before])[-30:]
        self.v["part_bank"].set(
            ", ".join(
                core.tokens(
                    self.v["part_bank"].get(), *(x for _, _, parts in before for x in parts), *add
                )
            )
        )
        self.v["outfit_bank"].set(
            ", ".join(
                core.tokens(self.v["outfit_bank"].get(), *(g for _, g, _ in before), group or "")
            )
        )
        core.apply_tags(self.selected_items(), group, add, remove)
        for i in ids:
            self.tree.item(str(i), text=self.itemname(i))
        self.refresh_looks(True)
        self.persist()
        self.state_msg.set(f"已更新 {len(ids)} 张的标签，原描述不变。可点「撤销」。")

    def undo_tags(self):
        if not self.history_tags:
            return
        before = self.history_tags.pop()
        for i, group, parts in before:
            self.items[i].update(outfit=group, parts=parts)
            self.tree.item(str(i), text=self.itemname(i))
        self.refresh_looks(True)
        self.persist()
        self.state_msg.set(f"已撤销 {len(before)} 张的标签修改。")

    def group_folder(self, importing=True):
        if self.busy:
            return
        folder = self.last_root if not importing else ""
        if not folder or not Path(folder).is_dir():
            folder = fd.askdirectory(title="选择素材总目录，一级目录为套装")
        if folder:
            self.mapping_dialog(Path(folder).resolve(), importing)

    def mapping_dialog(self, root, importing):
        from collections import Counter

        try:
            counts = Counter(
                core.folder_tags(root, f)[0]
                for f in root.rglob("*")
                if f.suffix.lower() in core.EXT and f.is_file()
            )
        except OSError as exc:
            return mb.showerror("目录读取失败", str(exc), parent=self)
        names = sorted(k for k in counts if k)
        if not names:
            if importing:
                return self.import_paths([root], grouped=True)
            return mb.showinfo(
                "目录映射", "没有套装子目录，请选择包含各套装的上一级目录。", parent=self
            )
        key = str(root).casefold()
        old = self.folder_maps.get(key, {})
        win = popup(self, "目录映射  /  仅保存在本项目")
        win.geometry("640x480")
        win.minsize(540, 360)
        win.grab_set()
        head = row(win, 8)

        def change():
            picked = fd.askdirectory(parent=win, initialdir=root, title="选择素材总目录")
            if picked:
                win.destroy()
                self.mapping_dialog(Path(picked).resolve(), importing)

        button(head, "更换目录", change).pack(side="right", padx=10)
        label(head, str(root), A, 10, True).pack(side="left", padx=12, fill="x", expand=True)
        label(
            win,
            f'根目录和 _base 共 {counts[""]} 张，不加套装词。每行填一个词组，留空也不加词。',
            M,
            9,
        ).pack(anchor="w", padx=12)
        foot = row(win, 8)
        foot.pack_configure(side="bottom")
        force = tk.BooleanVar(value=False)
        tk.Checkbutton(
            foot,
            text="覆盖手动改过的套装词",
            variable=force,
            bg=P,
            fg=C,
            selectcolor=D,
            activebackground=P,
            activeforeground=C,
            font=(FONT, 9),
        ).pack(side="left", padx=8)
        label(win, "仅更新套装词。部件、描述和裁剪保留，已写好的预览组合需自行核对。", M, 9).pack(
            side="bottom", anchor="w", padx=12
        )
        area = frame(win)
        area.pack(fill="both", expand=True, padx=12, pady=6)
        canvas = tk.Canvas(area, bg=P, highlightthickness=0, width=200, height=80)
        bar = ttk.Scrollbar(area, command=canvas.yview)
        bar.pack(side="right", fill="y")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(fill="both", expand=True)
        box = frame(canvas)
        slot = canvas.create_window(0, 0, anchor="nw", window=box)
        box.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(slot, width=e.width))
        box.columnconfigure(0, weight=2, uniform="cols")
        box.columnconfigure(2, weight=3, uniform="cols")
        win.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        for col, text in enumerate(["文件夹名称", "图片", "训练套装词"]):
            label(box, text, M, 9).grid(row=0, column=col, sticky="ew", pady=4)
        win.fields = {}

        for i, name in enumerate(names, 1):
            label(box, name, width=1).grid(row=i, column=0, sticky="ew")
            label(box, str(counts[name]), M, 9, width=6).grid(row=i, column=1)
            win.fields[name] = tk.StringVar(value=old.get(name, name))
            entry(box, win.fields[name]).grid(
                row=i, column=2, sticky="ew", ipady=4, pady=3, padx=(0, 8)
            )

        def save_mapping():
            mapping = old.copy()
            for name, var in win.fields.items():
                word = var.get().strip()
                if any(x in word for x in (",", "，", "\n")) or word.casefold() == "_base":
                    return mb.showerror(
                        "检查套装词", name + "：只填一个词组，不加词请留空。", parent=win
                    )
                mapping[name] = word
            self.sync()
            changes = []
            manual = 0
            for i, it in enumerate(self.items):
                path = Path(it["path"])
                if not path.is_relative_to(root):
                    continue
                name = core.folder_tags(root, path)[0]
                if not name or name not in win.fields:
                    continue
                current = it.get("outfit", "")
                if current == mapping[name]:
                    continue
                if not force.get() and current != old.get(name, name):
                    manual += 1
                    continue
                changes.append((i, mapping[name]))
            if (
                force.get()
                and changes
                and not mb.askyesno(
                    "覆盖套装词",
                    f"将更新 {len(changes)} 张，包含手动改过的图片。继续？",
                    parent=win,
                    default="no",
                )
            ):
                return
            self.folder_maps[key] = mapping
            self.last_root = str(root)
            if changes:
                self.history_tags.clear()
            for i, word in changes:
                self.items[i]["outfit"] = word
                self.tree.item(str(i), text=self.itemname(i))
            self.refresh_looks(True)
            self.persist()
            win.destroy()
            self.state_msg.set(
                f"已更新 {len(changes)} 张，保留 {manual} 张手动标签。请核对预览组合。"
            )
            if importing:
                self.import_paths([root], grouped=True)

        button(foot, "保存并导入" if importing else "保存映射", save_mapping, True).pack(
            side="right", padx=12
        )
        button(foot, "取消", win.destroy).pack(side="right")
        win.bind("<Escape>", lambda e: win.destroy())

    def coverage(self):
        from collections import Counter

        self.sync()
        win = popup(self, "组合统计  /  双击一行选中该组图片")
        win.geometry("680x490")
        win.grab_set()
        cfg = self.values()
        keys = [core.look(binding.effective(it, cfg)) for it in self.items]
        counts = Counter(keys)
        label(
            win, f"{len(keys)} 张图片   /   {len(counts)} 种组合      双击一行批量选中", A, 10, True
        ).pack(fill="x", padx=14, pady=10)
        area = row(win)
        lst = tk.Listbox(
            area,
            bg=D,
            fg=C,
            selectbackground=SEL,
            selectforeground=C,
            highlightthickness=0,
            bd=0,
            font=(FONT, 11),
            height=8,
        )
        sb = ttk.Scrollbar(area, command=lst.yview)
        sb.pack(side="right", fill="y")
        lst.config(yscrollcommand=sb.set)
        lst.pack(fill="both", expand=True, padx=10)
        for key, n in counts.items():
            lst.insert("end", f'  {n:3} 张    {key or "无套装 / 部件词"}')

        def jump(e=None):
            if not lst.curselection():
                return
            match = list(counts)[lst.curselection()[0]]
            ids = [str(i) for i, key in enumerate(keys) if key == match]
            win.destroy()
            self.tree.selection_set(ids)
            self.tree.focus(ids[0])
            self.tree.see(ids[0])
            self.pick()

        lst.bind("<Double-1>", jump)
        lst.bind("<Return>", jump)
        tips = []
        for group in dict.fromkeys(it.get("outfit", "") for it in self.items):
            rows = [it for it in self.items if it.get("outfit", "") == group]
            always = set.intersection(*(set(it.get("parts", [])) for it in rows))
            if cfg["kind"] == "服装" and cfg["garment_mode"] == binding.GARMENTS[2]:
                missing = sum(not it.get("parts") for it in rows)
                if missing:
                    tips.append(
                        f'{group or "未分组"}：{missing} 张未指定部件，请确认是否只需要基础词。'
                    )
            if always and binding.parts_on(cfg):
                tips.append(
                    f'{group or "未分组"}：{", ".join(sorted(always))} 每张都有。想单独控制，就补不带该部件的图。'
                )
        label(win, "部件检查与当前图片的最终标注", M, 9).pack(fill="x", padx=12, pady=6)
        text = tk.Text(
            win, bg=P, fg=C, wrap="word", relief="flat", padx=10, pady=8, font=(FONT, 10), height=6
        )
        text.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        text.insert(
            "end",
            "\n".join(tips or ["未发现每张都出现的部件。仍需复核图中实际穿搭。"])
            + "\n\n"
            + self.final_line.cget("text"),
        )
        text.config(state="disabled")

    def choose_weights(self):
        if self.busy:
            return
        path = fd.askopenfilename(
            title="选择本工作台保存的完整 LoRA",
            initialdir=self.project.parent / "runs" if self.runs() else self.home,
            filetypes=[("LoRA", "*.safetensors")],
        )
        if path:
            self.set_weights(path)

    def set_weights(self, path):
        if path:
            try:
                values = core.weight_info(path)
            except ValueError as e:
                return mb.showerror("无法载入旧版", str(e), parent=self)
            self.auto.set(False)
            for k, v in values.items():
                self.v[k].set(v)
            self.v["weights"].set(str(path))
            self.v["resume"].set("")
            self.state_msg.set("已匹配底模、Rank、Alpha。请另设本轮步数和学习率，保留旧图。")
        else:
            self.v["weights"].set("")
            self.state_msg.set("已改为从底模训练，参数保留。可手动套用推荐。")
        self.persist()

    def choose_resume(self):
        if self.busy:
            return
        path = fd.askdirectory(
            title="选择训练状态文件夹（名字以 -state 结尾）",
            initialdir=self.project.parent / "runs" if self.runs() else self.home,
            mustexist=True,
        )
        if path:
            self.set_resume(path)

    def set_resume(self, path):
        if path:
            try:
                info = core.state_info(path)
            except ValueError as e:
                return mb.showerror("无法载入训练状态", str(e), parent=self)
            self.auto.set(False)
            for k in ("base", "rank", "alpha"):
                if info[k] is not None:
                    self.v[k].set(info[k])
            self.v["weights"].set("")
            self.v["resume"].set(Path(path).as_posix())
            self.state_msg.set(
                f"已选第 {info['step']} 步状态：本轮步数填新增步数，优化器与进度保留。"
            )
        else:
            self.v["resume"].set("")
            self.state_msg.set("已取消状态续训。")
        self.persist()

    def clear_source(self):
        self.v["weights"].set("")
        self.v["resume"].set("")
        self.state_msg.set("已改为从底模训练，参数保留。可手动套用推荐。")
        self.persist()

    def variant_dialog(self):
        from collections import Counter
        from lora_studio.core import flow_exam
        if flow_exam.active(self.values()):
            return self.flow_open('flow_exam')

        win = popup(self, "每版预览  /  同种子比较")
        win.geometry("700x430")
        win.grab_set()
        top = row(win, 10)
        label(top, "选择左侧组合，或在右侧直接编辑", A, 11, True).pack(side="left", padx=12)
        foot = row(win, 10)
        foot.pack_configure(side="bottom")
        label(foot, "清空列表即恢复单张。_base 表示只用全局触发词。", M, 9).pack(side="left", padx=12)
        label(
            win,
            "每行一组，共用「预览」页的正向描述、负向词和种子。多组会增加采样时间。正向描述留空时，每行只输出「触发词 + 皮肤词」。",
            M,
            9,
        ).pack(fill="x", padx=12)
        area = frame(win, BG)
        area.pack(fill="both", expand=True, padx=12, pady=8)
        cfg = self.values()
        choices = Counter(core.look(binding.effective(it, cfg)) or "_base" for it in self.items)
        ls = tk.Listbox(
            area,
            bg=P,
            fg=C,
            bd=0,
            selectbackground=SEL,
            selectforeground=C,
            highlightthickness=0,
            font=(FONT, 10),
            selectmode="extended",
            exportselection=False,
        )
        for key, n in choices.items():
            ls.insert("end", f" {n} 张   {key}")
        edit = tk.Text(
            area,
            bg=D,
            fg=C,
            insertbackground=C,
            wrap="none",
            font=(FONT, 10),
            bd=0,
            padx=6,
            pady=6,
            width=20,
            undo=True,
        )
        edit.insert("1.0", self.v["preview_groups"].get())
        area.columnconfigure((0, 2), weight=1, uniform="groups")
        area.rowconfigure(0, weight=1)
        ls.grid(row=0, column=0, sticky="nsew")
        edit.grid(row=0, column=2, sticky="nsew")
        for col, widget in [(0, ls), (2, edit)]:
            x = ttk.Scrollbar(area, orient="horizontal", command=widget.xview)
            x.grid(row=1, column=col, sticky="ew")
            widget.configure(xscrollcommand=x.set)
        tools = frame(area, BG)
        tools.grid(row=0, column=1, padx=6)

        def append(all_rows=False):
            keys = list(choices)
            lines = edit.get("1.0", "end-1c").splitlines() + (
                [*keys] if all_rows else [keys[i] for i in ls.curselection()]
            )
            edit.delete("1.0", "end")
            edit.insert("end", "\n".join(dict.fromkeys(x.strip() for x in lines if x.strip())))

        button(tools, "加入", append).pack(fill="x")
        button(tools, "全部", lambda: append(True)).pack(fill="x", pady=6)
        button(tools, "清空", lambda: edit.delete("1.0", "end")).pack(fill="x")
        ls.bind("<Double-1>", lambda e: append())

        def save():
            lines = core.variants({"preview_groups": edit.get("1.0", "end-1c")})
            self.v["preview_groups"].set("\n".join(lines))
            self.v["preview"].set(True)
            win.destroy()
            self.persist()
            self.state_msg.set(f"每版预览 {len(lines) or 1} 张。多组时正向词只写共同的场景和动作。")

        button(foot, "保存组合", save, True).pack(side="right", padx=12)

    def field(self, parent, title, k, options=None):
        r = row(parent, 3)
        label(r, title, M, 9, width=10).pack(side="left")
        v = self.v[k]
        w = combo(r, v, options, 11) if options else entry(r, v)
        w.pack(side="left", fill="x", expand=True, ipady=0 if options else 4)

    def values(self):
        cfg = {k: v.get() for k, v in self.v.items()}
        if self.workflow:
            cfg["workflow"] = copy.deepcopy(self.workflow)
        if self.outfit_terms:
            cfg["outfit_terms"] = copy.deepcopy(self.outfit_terms)
        if self.outfit_terms_shared:
            cfg["outfit_terms_shared"] = list(self.outfit_terms_shared)
        if self.outfit_term_candidates:
            cfg["outfit_term_candidates"] = copy.deepcopy(self.outfit_term_candidates)
        return cfg

    def caption_config(self):
        cfg = self.values()
        if self.outfit_notes:
            cfg["outfit_notes"] = self.outfit_notes.copy()
        return cfg

    def debounce(self, *args):
        if self.loading:
            return
        if self.pending:
            self.after_cancel(self.pending)
        self.pending = self.after(450, self.persist)

    def switch_length(self, field=None):
        self.sync()
        mode = self.v["caption_mode"].get()
        if field and mode != "混合":
            mode = next(k for k, v in core.CAP_FIELDS.items() if v == field)
            self.v["caption_mode"].set(mode)
        self.slot = field or core.CAP_FIELDS.get(mode, "caption")
        self.populate_caption()
        self.persist()
        for i in range(len(self.items)):
            self.tree.item(str(i), text=self.itemname(i))
        self.state_msg.set(
            "混合模式：每图需三份不同描述。缓存开销增加，训练时随机取一份。"
            if mode == "混合"
            else "仅训练所选长度，其余描述仍保存在项目。"
        )

    def populate_caption(self):
        self.caption.delete("1.0", "end")
        if self.idx >= 0:
            self.caption.insert("1.0", self.items[self.idx].get(self.slot, ""))
        self.caption.edit_reset()
        self.caption.edit_modified(False)

    def show_captions(self):
        if self.idx < 0:
            return
        self.sync()
        cfg = self.values()
        it = self.items[self.idx]
        win = popup(self, "训练标注  /  当前图片")
        win.geometry("650x420")
        win.grab_set()
        text = tk.Text(
            win, wrap="word", bg=D, fg=C, font=(FONT, 11), padx=13, pady=10, bd=0, width=30, height=10
        )
        sb = ttk.Scrollbar(win, command=text.yview)
        sb.pack(side="right", fill="y")
        text.config(yscrollcommand=sb.set)
        text.pack(fill="both", expand=True)
        text.tag_configure("title", foreground=A)
        for title, field in core.CAP_FIELDS.items():
            label_text = "用于训练" if field in core.fields_for(cfg["caption_mode"]) else "仅保存"
            text.insert("end", f"{title}   /   {label_text}\n", "title")
            value = it.get(field, "").strip()
            text.insert(
                "end",
                (
                    core.caption_for(cfg["trigger"], dict(binding.effective(it, cfg), caption=value))
                    if value
                    else "未填写"
                )
                + "\n\n",
            )
        text.configure(state="disabled")
        win.bind("<Escape>", lambda e: win.destroy())

    def sync(self):
        if self.idx >= 0:
            self.items[self.idx][self.slot] = self.caption.get("1.0", "end-1c").strip()

    def dirty_caption(self, e):
        if self.caption.edit_modified():
            self.caption.edit_modified(False)
            self.debounce()

    def persist(self):
        if self.loading or not self.project:
            return
        self.sync()
        self.stats()
        self.paint()
        self.titlevar.set(self.v["name"].get()[:16] + "   /   " + self.project.parent.name[9:15])
        core.save(
            self.project,
            dict(
                config=self.caption_config(),
                items=self.items,
                auto=self.auto.get(),
                folder_maps=self.folder_maps,
                last_root=self.last_root,
            ),
        )

    def manual_save(self):
        self.persist()
        self.state_msg.set("项目已保存   /   " + self.project.parent.name)

    def stats(self):
        self.refresh_looks()
        mode = self.v["caption_mode"].get()
        missing = sum(bool(core.missing_fields(it, mode)) for it in self.items)
        for title, field in core.CAP_FIELDS.items():
            filled = self.idx >= 0 and self.items[self.idx].get(field, "").strip()
            active = field == self.slot
            self.slot_buttons[field].configure(
                text=title if filled else title + " 空", bg=A if active else L, fg=D if active else C
            )
        self.count.config(
            text=f"{len(self.items)} 张   /   已选 {len(self.tree.selection())}   /   待标 {missing}"
        )
        if self.idx >= 0:
            self.tree.item(str(self.idx), text=self.itemname(self.idx))
        try:
            c = core.validate(self.values())
            n = (c["steps"] + c["every"] - 1) // c["every"]
            self.summary.config(
                text=f"共 {n} 个进度点   /   每次更新 {c['batch']*c['accum']} 张\n"
                + (f"每版预览 {len(core.variants(c, self.items)) or 1} 张" if c["preview"] else "不生成预览")
                + (
                    "   /   状态续训"
                    if c["resume"]
                    else ("   /   旧权重续训" if c["weights"] else "")
                )
            )
        except ValueError as e:
            self.summary.config(text=str(e))

    def switch(self):
        if self.auto.get():
            self.recommend()
        self.stats()
        self.state_msg.set("已切换方案，已有描述和构图保持不变。")
        self.debounce()

    def recommend(self):
        if self.v["weights"].get() or self.v["resume"].get():
            self.auto.set(False)
            self.state_msg.set("续训时保留旧版 Rank 和 Alpha，请手动设置本轮步数、学习率。")
            return
        c = core.preset(self.v["kind"].get(), len(self.items))
        for k in (
            "lr",
            "steps",
            "every",
            "rank",
            "alpha",
            "optim",
            "scheduler",
            "swap",
            "batch",
            "accum",
        ):
            self.v[k].set(c[k])
        self.stats()

    def new(self):
        if self.busy:
            return
        self.persist()
        d = self.home / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.load(d / "project.json", {})

    def open_project(self):
        if self.busy:
            return
        f = fd.askopenfilename(initialdir=self.home, filetypes=[("MOSS 项目", "project.json")])
        if f:
            if Path(f).name.lower() != "project.json":
                mb.showerror("无法打开", "请选择 project.json")
                return
            try:
                self.persist()
                self.load(Path(f))
            except Exception as e:
                mb.showerror("无法打开", str(e))

    def load(self, path, data=None):
        if data is None:
            data = json.loads(path.read_text(encoding="utf8"))
            if "items" not in data or "config" not in data:
                raise ValueError("请选择项目下的 project.json")
        self.loading = True
        self.project = path
        self.folder_maps = data.get("folder_maps", {})
        self.last_root = data.get("last_root", "")
        self.history_tags.clear()
        self.part_input.set("")
        self.group_var.set("")
        self.titlevar.set(path.parent.name[:15])
        self.last = None
        self.idx = -1
        self.items = []
        self.thumb = []
        self.im = None
        self.tree.delete(*self.tree.get_children())
        self.caption.delete("1.0", "end")
        self.auto.set(data.get("auto", True))
        saved = data.get("config", {})
        workflow = saved.get("workflow", {})
        self.workflow = copy.deepcopy(workflow) if isinstance(workflow, dict) else {}
        notes = saved.get("outfit_notes", {})
        self.outfit_notes = notes.copy() if isinstance(notes, dict) else {}
        terms = saved.get("outfit_terms", {})
        self.outfit_terms = copy.deepcopy(terms) if isinstance(terms, dict) else {}
        shared = saved.get("outfit_terms_shared", [])
        self.outfit_terms_shared = list(shared) if isinstance(shared, list) else []
        candidates = saved.get("outfit_term_candidates", {})
        self.outfit_term_candidates = copy.deepcopy(candidates) if isinstance(candidates, dict) else {}
        defaults = core.preset("角色", 0)
        existing_parts = any(it.get("parts") for it in data.get("items", []))
        defaults["role_mode"] = binding.ROLES[int(existing_parts)]
        defaults["garment_mode"] = binding.GARMENTS[int(existing_parts)]
        if (
            "policy" not in saved
            and self.api.get("instruction") not in ("", captions.DEFAULT)
            and data.get("items")
        ):
            defaults["policy"] = "自定义指令"
        for k, v in (defaults | saved).items():
            if k in self.v:
                self.v[k].set(v)
        self.slot = core.CAP_FIELDS.get(self.v["caption_mode"].get(), "caption")
        self.add(data.get("items", []))
        self.loading = False
        self.persist()
        self.state_msg.set("项目自动保存   /   原图只读   /   优先使用本机打标")

    def itemname(self, i):
        it = self.items[i]
        name = Path(it["path"]).stem
        if len(name) > 15:
            name = name[:6] + "…" + name[-6:]
        if "region_no" in it:
            name = f"[{it['region_no']}] " + name
        group = it.get("outfit", "")
        if len(group) > 15:
            group = group[:14] + "…"
        return (
            ("  " if not core.missing_fields(it, self.v["caption_mode"].get()) else "  · ")
            + name
            + ("\n  " + group if group else "")
        )

    def add(self, items):
        last_path = None
        for it in items:
            i = len(self.items)
            self.items.append(it)
            try:
                if "region" in it:
                    if last_path != it["path"]:
                        full = core.photo(it["path"])
                        last_path = it["path"]
                    im = full.crop(it["region"])
                    im.thumbnail((52, 52))
                    icon = ImageTk.PhotoImage(im)
                else:
                    with Image.open(it["path"]) as im:
                        im.thumbnail((52, 52))
                        icon = ImageTk.PhotoImage(core.ImageOps.exif_transpose(im))
            except Exception:
                icon = ""
            self.thumb.append(icon)
            self.tree.insert("", "end", iid=str(i), text=self.itemname(i), image=icon)
        if self.idx < 0 and self.items:
            self.tree.selection_set("0")
            self.pick()
        if not self.loading and self.auto.get():
            self.recommend()
        self.stats()
        self.debounce()

    def pick(self, e=None):
        sel = self.tree.selection()
        focus = self.tree.focus()
        active = int(focus if focus in sel else sel[0]) if sel else self.idx
        if not sel or active == self.idx:
            self.refresh_looks(True)
            self.stats()
            return
        self.sync()
        if self.idx >= 0:
            self.tree.item(str(self.idx), text=self.itemname(self.idx))
        self.bgkey = None
        self.idx = active
        it = self.items[self.idx]
        self.ratio.set(it["ratio"])
        self.populate_caption()
        try:
            self.im = core.item_photo(it)
        except Exception as ex:
            self.im = None
            self.state_msg.set(str(ex))
        self.paint()
        self.refresh_looks(True)
        self.stats()

    def remove(self):
        if self.busy or self.idx < 0:
            return
        ids = {int(t) for t in self.tree.selection()}
        if not ids:
            return
        if len(ids) > 1 and not mb.askyesno(
            "移除图片", f"从项目移除选中的 {len(ids)} 张？原图不删除。", default="no"
        ):
            return
        self.sync()
        self.history_tags.clear()
        idx = min(ids)
        items = [it for i, it in enumerate(self.items) if i not in ids]
        self.items = []
        self.idx = -1
        self.im = None
        self.caption.delete("1.0", "end")
        self.tree.delete(*self.tree.get_children())
        self.thumb = []
        self.add(items)
        if items:
            self.tree.selection_set(str(min(idx, len(items) - 1)))
        self.paint()

    def choose(self):
        self.import_paths(
            fd.askopenfilenames(filetypes=[("图片", "*.jpg *.jpeg *.png *.webp *.bmp *.tiff *.tif")])
        )

    def folder(self):
        path = fd.askdirectory()
        if path:
            self.import_paths([path])

    def import_paths(self, paths, grouped=False):
        if self.busy or not paths:
            return
        kind = self.v["kind"].get()
        maps = copy.deepcopy(self.folder_maps)
        seen = {it["path"].lower() for it in self.items}

        def work():
            files = []
            errors = []
            out = []
            for src in paths:
                p = Path(src)
                mapping = maps.get(str(p.resolve()).casefold(), {}) if grouped else {}
                listing = (p.rglob("*") if grouped else p.iterdir()) if p.is_dir() else [p]
                for x in sorted(listing):
                    if x.suffix.lower() not in core.EXT or not x.is_file():
                        continue
                    k = str(x.resolve()).lower()
                    if k not in seen:
                        seen.add(k)
                        group, parts = core.folder_tags(p, x) if grouped and p.is_dir() else ("", [])
                        files.append((x, (mapping.get(group, group), parts)))
            for n, (p, (group, parts)) in enumerate(files, 1):
                if self.stop.is_set():
                    break
                try:
                    it = core.ingest(p, kind)
                    if grouped:
                        it.update(outfit=group, parts=parts)
                    out.append(it)
                except Exception as e:
                    errors.append(f"{p.name}: {e}")
                self.progress(n, len(files), f"分析构图   {n} / {len(files)}")
            self.jobs.put(("add", out))
            return f"导入 {len(out)} 张，跳过重复图片" + (
                f"，失败 {len(errors)} 张：" + errors[0] if errors else ""
            )

        self.spawn("导入", work)

    def paint(self, e=None):
        cv = self.canvas
        cv.delete("all")
        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 10 or H < 10:
            return
        if self.im is None:
            a = W // 2
            b = H // 2 - 55
            cv.create_rectangle(a - 22, b - 16, a + 22, b + 16, outline=M, width=2)
            cv.create_line(
                a - 19, b + 11, a - 6, b - 3, a + 3, b + 5, a + 10, b, a + 20, b + 10, fill=M, width=2
            )
            cv.create_oval(a + 5, b - 11, a + 10, b - 6, fill=A, outline="")
            cv.create_text(
                a,
                b + 48,
                text="拖入图片或文件夹" if self.idx < 0 else "找不到原图，移除后重新导入",
                fill=C,
                font=(FONT, 14, "bold"),
            )
            cv.create_text(
                a, b + 82, text="点击选图   /   自动读取同名 .txt", fill=M, font=(FONT, 10)
            )
            self.info.config(text="原图只读   ·   裁图与标注按项目存放")
            self.zoomtext.set("100%")
            return
        it = self.items[self.idx]
        w, h = self.im.size
        sc = min((W - 18) / w, (H - 18) / h)
        sc = max(sc, 0.001)
        self.sc = sc
        try:
            res = int(self.v["res"].get())
            assert 256 <= res <= 1536
        except (ValueError, AssertionError):
            return
        box, sz = core.geometry((w, h), it, res)
        self.box = box
        sw, sh = max(1, round(sc * w)), max(1, round(sc * h))
        ox, oy = (W - sw) // 2, (H - sh) // 2
        key = (id(self.im), sw, sh)
        if getattr(self, "bgkey", None) != key:
            self.small = self.im.resize((sw, sh), Image.Resampling.LANCZOS)
            self.dim = Image.blend(self.small, Image.new("RGB", (sw, sh), D), 0.69)
            self.bgkey = key
        xy = tuple(round(v * sc) for v in box)
        img = self.dim.copy()
        img.paste(self.small.crop(xy), xy[:2])
        self.art = ImageTk.PhotoImage(img)
        cv.create_image(ox, oy, anchor="nw", image=self.art)
        x, y, u, v = [a + b for a, b in zip(xy, (ox, oy, ox, oy))]
        cv.create_rectangle(x, y, u, v, outline=A)
        for a, dx in ((x, 1), (u, -1)):
            for b, dy in ((y, 1), (v, -1)):
                cv.create_line(a + dx * 13, b, a, b, a, b + dy * 13, fill="white", width=2)
        if self.drag:
            for i in (1, 2):
                cv.create_line(x + (u - x) * i / 3, y, x + (u - x) * i / 3, v, fill=M, dash=(3, 5))
                cv.create_line(x, y + (v - y) * i / 3, u, y + (v - y) * i / 3, fill=M, dash=(3, 5))
        self.zoomtext.set(f"{it['z']:.0%}")
        self.info.config(
            text=f"{w} × {h}   →   {sz[0]} × {sz[1]}    /    {it['via']}    /    拖框移动，滚轮缩放"
        )

    def press(self, e):
        if self.idx < 0:
            self.choose()
            return
        if self.im is None:
            return
        x, y, u, v = self.box
        self.drag = (e.x, e.y, (x + u) / 2, (y + v) / 2)
        self.canvas.bind("<ButtonRelease-1>", self.release)

    def release(self, e):
        self.drag = None
        self.paint()
        self.debounce()

    def motion(self, e):
        if not self.drag or self.im is None:
            return
        a, b, x, y = self.drag
        w, h = self.im.size
        it = self.items[self.idx]
        box = self.box
        vx = (box[2] - box[0]) / 2 / w
        vy = (box[3] - box[1]) / 2 / h
        it.update(
            x=max(vx, min(1 - vx, (x + (e.x - a) / self.sc) / w)),
            y=max(vy, min(1 - vy, (y + (e.y - b) / self.sc) / h)),
            via="手调",
        )
        self.paint()

    def zoom(self, f):
        if self.im is None:
            return
        it = self.items[self.idx]
        it.update(z=min(6, max(1, it["z"] * f)), via="手调")
        self.paint()
        self.debounce()

    def change_ratio(self):
        if self.im is not None:
            self.items[self.idx]["ratio"] = self.ratio.get()
            self.paint()
            self.debounce()

    def regions(self):
        if self.busy or self.idx < 0 or self.im is None:
            self.state_msg.set("请在任务结束后选择一张可用图片。")
            return
        self.sync()
        return RegionEditor(self)

    def refit(self):
        if self.im is None:
            return
        x, y, t = core.focus(self.im, self.v["kind"].get())
        self.items[self.idx].update(x=x, y=y, z=1.0, via=t)
        self.paint()
        self.debounce()

    def allfit(self):
        if self.busy or not self.items:
            return
        r = self.ratio.get()
        kind = self.v["kind"].get()
        if not mb.askyesno(
            "批量裁图",
            f"按「{kind} · {r}」重算所有图片的构图？会替换手调位置与缩放，保留标注和原图。",
        ):
            return
        items = copy.deepcopy(self.items)

        def work():
            results = []
            for n, it in enumerate(items, 1):
                if self.stop.is_set():
                    return "已取消重算"
                x, y, t = core.focus(core.item_photo(it), kind)
                results.append(dict(x=x, y=y, z=1.0, via=t, ratio=r))
                self.progress(n, len(items), "重算构图")
            self.jobs.put(("fit", results))
            return "裁图已更新，请复核标注"

        self.spawn("裁图", work)

    def outfit_terms_dialog(self):
        from lora_studio.core import flow_terms
        return flow_terms.edit(self)

    def outfit_notes_dialog(self):
        if self.busy:
            return
        cfg = self.caption_config()
        key = self.group_var.get()
        item = next((it for it in self.items if key and effective_outfit(it, cfg) == key), None)
        if item is None:
            return mb.showinfo("打标备注", "请先选择当前项目中已有图片的套装词。", parent=self)
        win = popup(self, "套装打标备注")
        win.geometry("510x285")
        win.minsize(420, 245)
        pane = frame(win)
        pane.pack(fill="both", expand=True, padx=10, pady=10)
        label(pane, f"套装：{key}", A, 11, True, wraplength=390, justify="left").pack(anchor="w")
        label(pane, "写下要核对的可见细节，或不应推断、混淆的内容。仅视觉 API 对本套装生效；保存不会重打。",
              M, 9, wraplength=390, justify="left").pack(anchor="w", pady=5)
        foot = row(pane)
        foot.pack_configure(side="bottom")

        def text_box(parent, value, locked=False):
            scroll = ttk.Scrollbar(parent)
            scroll.pack(side="right", fill="y")
            text = tk.Text(parent, bg=D, fg=C, insertbackground=C, font=(FONT, 10),
                           wrap="word", height=5, padx=7, pady=5, undo=not locked,
                           yscrollcommand=scroll.set)
            scroll.configure(command=text.yview)
            text.pack(fill="both", expand=True)
            text.insert("1.0", value)
            if locked:
                text.configure(state="disabled")
            return text

        note = self.outfit_notes.get(key, "")
        editor = text_box(pane, note if isinstance(note, str) else "")

        def draft():
            notes = self.outfit_notes.copy()
            value = editor.get("1.0", "end-1c")
            if value.strip():
                notes[key] = value
            else:
                notes.pop(key, None)
            return notes

        def save():
            old = self.outfit_notes
            self.outfit_notes = draft()
            try:
                self.persist()
            except OSError as exc:
                self.outfit_notes = old
                mb.showerror("无法保存备注", str(exc), parent=win)
                return
            win.destroy()
            self.state_msg.set(f"已保存 {key} 的打标备注，现有标注不变。")

        def preview():
            config = dict(cfg, outfit_notes=draft())
            prompt = caption_prompt(config, item, self.api, core.fields_for(config["caption_mode"]))
            view = popup(win, "最终请求预览 · 未发送")
            view.geometry("650x430")
            text_box(view, captions.preview(config["kind"], prompt), locked=True)
            view.bind("<Escape>", lambda e: view.destroy())
            view.bind("<Destroy>", lambda e: win.grab_set() if e.widget == view and win.winfo_exists() else None)
            view.grab_set()

        button(foot, "预览提示词", preview).pack(side="left")
        button(foot, "保存备注", save, True).pack(side="right")
        button(foot, "取消", win.destroy).pack(side="right", padx=6)
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        editor.focus_set()
        return win

    def api_dialog(self):
        self.sync()
        cfg = self.caption_config()
        item = self.items[self.idx] if self.idx >= 0 else {}
        win = popup(self, "视觉 API  /  提示词与连接")
        win.geometry("820x580")
        win.minsize(660, 540)
        p = frame(win)
        p.pack(fill="both", expand=True, padx=10, pady=10)
        vs = {}
        for k, title in [("url", "服务地址 /v1"), ("model", "视觉模型"), ("key", "密钥 · 仅本次")]:
            line = row(p, 3)
            label(line, title, M, 9, width=15).pack(side="left", padx=(12, 0))
            vs[k] = tk.StringVar(value=self.key if k == "key" else self.api[k])
            entry(line, vs[k], 28, "*" if k == "key" else "").pack(fill="x", expand=True, padx=(0,12), ipady=3)

        def contents(widget):
            return widget.get("1.0", "end-1c").strip()

        think = tk.BooleanVar(value=not self.api.get("think", True))

        def apply():
            url = vs["url"].get().strip()
            try:
                captions.endpoint(url)
                fresh = dict(url=url, model=vs["model"].get().strip(),
                             instruction=contents(custom), extra=contents(win.extra),
                             think=not think.get())
                core.save(self.home / "api.json", fresh)
            except (OSError, ValueError) as ex:
                mb.showerror("无法保存", str(ex), parent=win)
                return
            self.api = fresh
            self.key = vs["key"].get().strip()
            win.destroy()
            self.state_msg.set("视觉 API 配置已保存，下次打标生效。")

        foot = row(p, 7)
        foot.pack_configure(side="bottom", padx=12)
        win.save_button = button(foot, "保存配置", apply, True)
        win.save_button.pack(side="right")
        button(foot, "取消", win.destroy).pack(side="right", padx=6)
        win.think = tk.Checkbutton(
            foot, text="关思考 · 本机提速", variable=think, bg=P, fg=C, selectcolor=D,
            activebackground=P, activeforeground=A, font=(FONT, 10),
        )
        win.think.pack(side="right", padx=(0, 6))
        win.think_select = think
        label(foot, "追加指令可写 <assistant> 先验。预览不发图。", M, 9).pack(side="left")
        line = row(p, 5)
        line.pack_configure(padx=12)
        scope = f"第 {self.idx+1} 张" if self.idx >= 0 else "示例 · 无套装"
        label(line, f"{scope}  /  {cfg['kind']}  /  {cfg['policy']}  /  {cfg['caption_mode']}", A, 9).pack(side="left")
        missing = tk.BooleanVar(value=False)
        win.only_missing = ttk.Checkbutton(line, text="预览补全空白", variable=missing, command=lambda: refresh())
        win.only_missing.pack(side="right")
        left = frame(p)
        left.pack(side="left", fill="both", expand=True, padx=(12,5))
        right = frame(p)
        right.pack(side="left", fill="both", expand=True, padx=(5,12))

        def editor(parent, value="", locked=False):
            box = frame(parent)
            box.pack(fill="both", expand=True)
            text = tk.Text(box, height=2, width=16, font=(FONT,10), bg=D, fg=C,
                           insertbackground=C, wrap="word", relief="flat", padx=7, pady=5, undo=not locked)
            scroll = ttk.Scrollbar(box, command=text.yview)
            scroll.pack(side="right", fill="y")
            text.configure(yscrollcommand=scroll.set)
            text.pack(fill="both", expand=True)
            text.insert("1.0", value)
            text.edit_reset()
            text.edit_modified(False)
            if locked:
                text.configure(state="disabled")
            return text

        label(left, "追加指令 · 留空恢复原规则", A, 10).pack(anchor="w", pady=4)
        win.extra = editor(left, self.api.get("extra", ""))
        tabs = ttk.Notebook(left)
        tabs.pack(fill="both", expand=True, pady=(7,0))
        base_page, custom_page = frame(tabs), frame(tabs)
        tabs.add(base_page, text="基础指令 · 只读")
        tabs.add(custom_page, text="自定义替换")
        win.base = editor(base_page, locked=True)
        label(custom_page, "仅套装页选「自定义指令」时生效", M, 9).pack(anchor="w")
        custom = editor(custom_page, self.api["instruction"])
        label(right, "最终请求预览 · 仅文字", C, 10).pack(anchor="w", pady=4)
        win.preview = editor(right, locked=True)

        def refresh(event=None):
            if event is not None:
                if not event.widget.edit_modified():
                    return
                event.widget.edit_modified(False)
            settings = dict(instruction=contents(custom), extra=contents(win.extra))
            mode = cfg["caption_mode"]
            fields = core.missing_fields(item, mode) if missing.get() else core.fields_for(mode)
            if not fields:
                full = "当前图片所选档位都已填写，补全空白不会发送请求。"
            else:
                full = captions.preview(
                    cfg["kind"], caption_prompt(cfg, item, settings, fields)
                )
            for widget, value in [(win.base, caption_base(cfg, item, settings)), (win.preview, full)]:
                widget.configure(state="normal")
                widget.delete("1.0", "end")
                widget.insert("1.0", value)
                widget.configure(state="disabled")

        for widget in (custom, win.extra):
            widget.bind("<<Modified>>", refresh)
        refresh()
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        return win

    def caption_backup(self):
        self.persist()
        dest = (
            self.project.parent
            / "标注备份"
            / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            / "project.json"
        )
        dest.parent.mkdir(parents=True, exist_ok=False)
        shutil.copy2(self.project, dest)

    def review_text(self):
        if self.busy:
            return
        self.sync()
        cfg = self.values()
        changes = []
        skipped = 0
        if cfg["policy"] != "跟随类型" or cfg["kind"] not in ("角色", "服装"):
            return mb.showinfo("精简描述", "仅适用于角色或服装的「跟随类型」策略。", parent=self)
        for i in self.tree.selection():
            it = self.items[int(i)]
            old = it.get(self.slot, "")
            new = binding.clean(old, cfg, it)
            if not new:
                skipped += 1
            elif new != old:
                changes.append((int(i), old, new))
        if not changes:
            return mb.showinfo("精简描述", "没有可安全提取的变化，原描述未改。", parent=self)
        win = popup(self, "确认精简 / 仅提取可识别的英文短语")
        win.geometry("740x480")
        win.grab_set()
        label(
            win,
            f"将改 {len(changes)} 张，无法提取 {skipped} 张保留原文。请核对省略的内容，应用前自动备份。",
            A,
            10,
        ).pack(pady=8)
        foot = row(win)
        foot.pack_configure(side="bottom")
        text = tk.Text(
            win, bg=D, fg=C, font=(FONT, 10), padx=10, pady=8, wrap="word", width=30, height=8
        )
        sb = ttk.Scrollbar(win, command=text.yview)
        sb.pack(side="right", fill="y")
        text.configure(yscrollcommand=sb.set)
        text.pack(fill="both", expand=True)
        for i, old, new in changes:
            text.insert(
                "end", f'{i+1}   {Path(self.items[i]["path"]).name}\n原   {old}\n新   {new}\n\n'
            )
        text.configure(state="disabled")

        def apply():
            self.caption_backup()
            for i, old, new in changes:
                self.items[i][self.slot] = new
                if self.idx == i:
                    self.caption.delete("1.0", "end")
                    self.caption.insert("1.0", new)
            win.destroy()
            self.persist()
            self.state_msg.set(f"已精简 {len(changes)} 张。原项目已保存到「标注备份」。")

        button(foot, "应用精简", apply, True).pack(side="right", padx=10)
        button(foot, "取消", win.destroy).pack(side="right")

    def annotate(self, batch):
        if self.busy or (self.idx < 0 and batch != "outfit"):
            return
        self.sync()
        cfg = self.caption_config()
        outfit = self.group_var.get() if batch == "outfit" else ""
        ids = {int(x) for x in self.tree.selection()}
        mode = cfg["caption_mode"]
        fields = core.fields_for(mode)
        todo = [
            (i, copy.deepcopy(it), core.missing_fields(it, mode) if batch is True else fields)
            for i, it in enumerate(self.items)
            if batch == "all"
            or (outfit and effective_outfit(it, cfg) == outfit)
            or (batch == "selected" and i in ids)
            or (batch is True and core.missing_fields(it, mode))
            or (batch is False and i == self.idx)
        ]
        if not todo:
            if batch == "outfit":
                return mb.showinfo("仅重打当前皮肤", "请先选择当前项目中已有图片的套装词。", parent=self)
            self.state_msg.set("没有空白标注")
            return
        api = self.source.get() == "视觉 API"
        settings = self.api.copy()
        key = self.key
        kind = self.v["kind"].get()
        res = int(self.v["res"].get())
        if not api and cfg["policy"] == "自定义指令":
            return mb.showinfo(
                "自定义指令",
                "本机 BLIP 不支持指令。请选择视觉 API，或把策略改成跟随类型。",
                parent=self,
            )
        if not api and mode in ("混合", "长"):
            return mb.showinfo(
                "需手填或视觉 API",
                "本机 BLIP 只提供单条草稿，无法可靠生成长文或三种长度。可手填、切换视觉 API 或选中档。",
                parent=self,
            )
        if api and not settings["model"]:
            self.api_dialog()
            return
        overwritten = sum(bool(it.get(k, "")) for _, it, keys in todo for k in keys)
        if batch == "outfit":
            source = (f"将向 {settings['url']} 发送去除元数据的裁图（模型 {settings['model']}，可能收费）。"
                      if api else "将使用本机 BLIP（不读取打标备注）。")
            if not mb.askyesno(
                "仅重打当前皮肤",
                f"仅处理套装「{outfit}」的 {len(todo)} 张图，替换其中 {overwritten} 条已有描述。\n"
                f"会先备份项目。{source}\n继续吗？",
                default="no",
                parent=self,
            ):
                return
            self.caption_backup()
        elif api and not mb.askyesno(
            "确认发送",
            f"将向 {settings['url']} 发送 {len(todo)} 张去除元数据的裁图。模型 {settings['model']}。可能收费，继续吗？",
        ):
            return
        if batch != "outfit" and overwritten:
            if not mb.askyesno(
                "重新打标",
                f"将处理 {len(todo)} 张，替换其中 {overwritten} 条已有描述。会先备份项目，继续吗？",
                default="no",
                parent=self,
            ):
                return
            self.caption_backup()

        def work():
            empty = 0
            declined = []
            for j, (i, it, keys) in enumerate(todo):
                if self.stop.is_set():
                    break
                self.progress(
                    j,
                    len(todo),
                    f"打标   {j+1} / {len(todo)}  ·  " + ("视觉接口" if api else "本机 CPU"),
                )
                # 视觉 API 提高输出分辨率，不改变训练裁剪框。
                im = core.render(core.item_photo(it), it, res, output_res=max(res, 1024) if api else None)
                if api:
                    prompt = caption_prompt(cfg, it, settings, keys)
                    try:
                        raw = captions.remote(im, kind, dict(settings, instruction=prompt), key)
                        result = captions.unpack_lengths(raw, keys)
                        if mode == "混合":
                            core.training_lines(dict(it, **result), cfg)
                    except captions.Declined:
                        declined.append(str(i + 1))
                        continue
                    except ValueError as exc:
                        raise ValueError(
                            f"第 {i+1} 张：{exc} 当前图未改，修正后可用补全空白继续。"
                        ) from exc
                else:
                    raw = captions.local(im)
                    text = binding.clean(raw, cfg, it)
                    result = {keys[0]: text} if text else {}
                if not result:
                    empty += 1
                    continue
                if not self.stop.is_set():
                    self.jobs.put(("caption", (i, it, result, cfg)))
            if declined:
                ids = '、'.join(declined[:8]) + ('等' if len(declined) > 8 else '')
                return f'拒答跳过 {len(declined)} 张（第 {ids} 张），保留原文或空白。其他无效 {empty} 张。'
            return f"打标完成，{empty} 张未提取到有效描述，保留原文或空白。已跳过期间手改的图。"

        self.spawn("打标", work)

    def spawn(self, task, work):
        if self.busy:
            return
        self.busy = task
        self.go.config(state="disabled")
        self.cancel.config(state="normal")
        self.stop.clear()
        self.state_msg.set(task + "中…")
        self.prog["value"] = 0

        def run():
            try:
                self.jobs.put(("done", work()))
            except Exception as ex:
                self.jobs.put(("error", str(ex)))

        threading.Thread(target=run, daemon=True).start()

    def progress(self, n, total, text):
        self.jobs.put(("progress", (100 * n / max(1, total), text)))

    def pump(self):
        for _ in range(150):
            try:
                t, x = self.jobs.get_nowait()
            except queue.Empty:
                break
            if t == "progress":
                self.prog["value"] = x[0]
                self.state_msg.set(x[1])
            elif t == "add":
                self.add(x)
            elif t == "fit":
                for it, values in zip(self.items, x):
                    it.update(values)
                self.ratio.set(self.items[self.idx]["ratio"])
                self.persist()
            elif t == "caption":
                self.sync()
                i, old, result, cfg = x
                if self.items[i] == old and all(
                    cfg[k] == self.v[k].get()
                    for k in ("kind", "role_mode", "garment_mode", "policy", "res")
                ):
                    self.items[i].update(result)
                    self.tree.item(str(i), text=self.itemname(i))
                    if self.idx == i and self.slot in result:
                        self.populate_caption()
                    self.persist()
            elif t in ("done", "error"):
                self.busy = ""
                self.proc = None
                self.go.config(state="normal")
                self.cancel.config(state="disabled")
                self.persist()
                if self.stop.is_set():
                    self.state_msg.set("已停止，已写出的文件保留")
                    self.prog["value"] = 0
                elif t == "error":
                    self.state_msg.set("未完成  ·  " + x[:80])
                    mb.showerror("未完成", x[:850], parent=self)
                else:
                    self.prog["value"] = 100
                    self.state_msg.set(x)
        self.after(100, self.pump)

    def abort(self):
        if not self.busy or not mb.askyesno(
            "停止任务", "停止当前任务？会保留已完成的版本，正在写入的文件可能不完整。"
        ):
            return
        self.stop.set()
        self.state_msg.set("正在停止…")
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def close(self):
        if self.busy:
            mb.showinfo("任务进行中", "请先停止任务或等待完成。")
            return
        self.persist()
        self.destroy()

    def start(self, export=False):
        if self.busy:
            return
        self.persist()
        try:
            c = core.validate(self.values())
            if not self.items:
                raise ValueError("先拖入一组图片")
            for n, item in enumerate(self.items):
                try:
                    core.training_lines(item, c)
                except ValueError as exc:
                    self.tree.selection_set(str(n))
                    self.tree.see(str(n))
                    self.pick()
                    raise ValueError(f"第 {n+1} 张：{exc}") from exc
            if c["weights"]:
                expected = core.weight_info(c["weights"])
                if any(c[k] != v for k, v in expected.items()):
                    raise ValueError("底模、Rank 或 Alpha 不匹配，请在高级页重新选择旧 LoRA。")
            state = None
            if c["resume"]:
                state = core.state_info(c["resume"])
                for k in ("base", "rank", "alpha"):
                    if state[k] is not None and c[k] != state[k]:
                        raise ValueError("底模、Rank 或 Alpha 不匹配，请在高级页重新选择训练状态。")
            count = c["steps"] // c["every"] + 1
            est = count * c["rank"] * 8.9 / 1024
            est += (min(count, 2) + 1) * c["rank"] * 8.9 / 1024
            if not export and shutil.disk_usage(self.home).free / 2**30 < est + 1:
                raise ValueError("预计剩余空间不足，增大保存间隔或降低 Rank。")
            if not export:
                free = int(
                    subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                        creationflags=subprocess.CREATE_NO_WINDOW,
                        timeout=5,
                    ).splitlines()[0]
                )
                n = (c["steps"] + c["every"] - 1) // c["every"]
                text = (
                    f"{c['base']}  /  {c['kind']}  /  {len(self.items)} 张\n{c['steps']} 步，每 {c['every']} 步保存，另存最终版。\n权重与优化器状态约 {est:.2f} GiB，另需图片和缓存空间。\n"
                    + (
                        f"每版 {len(core.variants(c, self.items)) or 1} 张，共 {n*(len(core.variants(c, self.items)) or 1)} 张预览。\n"
                        if c["preview"]
                        else ""
                    )
                    + (
                        f"从第 {state['step']} 步训练状态续跑：保留优化器、权重与随机状态，本轮再加 {c['steps']} 步，累计目标 {state['step'] + c['steps']} 步。\n"
                        if state
                        else (
                            f"从 {c['weights']} 继续，步数为新增步数。\n只继承权重，优化器重置。\n"
                            if c["weights"]
                            else "从底模重新训练。\n"
                        )
                    )
                    + "每版同时保存优化器状态（留最近两份与最终一份），之后可选「选择续训状态」接着跑。\n"
                    + f"当前空闲显存 {free} MiB。"
                )
                notes = core.audit(self.items, c)
                if notes:
                    text += "\n数据检查：\n" + "\n".join("· " + n for n in notes) + "\n"
                if free < 7600:
                    text += "\n显存偏紧，建议先等其他任务结束。"
                text += "\n\n" + self.flow_report(self.items, c)
                if not self.confirm_plan(text):
                    return
        except Exception as ex:
            mb.showerror("无法开始", str(ex))
            return
        items = copy.deepcopy(self.items)
        run = self.project.parent / "runs" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.last = run
        self.spawn("导出" if export else "训练", lambda: self.train(run, items, c, export))

    def train(self, run, items, c, export):
        self.progress(0, 1, "正在写入独立训练集…")
        cmd = core.prepare(run, items, c, self.stop)
        core.save(run / "command.json", cmd)
        if export:
            return "已导出   /   高级 → 打开项目目录 → runs → " + run.name
        if self.stop.is_set():
            return ""
        self.progress(0, 1, "正在加载模型与缓存标注…")
        step = 0
        loss = ""
        base = core.state_info(c["resume"])["step"] if c.get("resume") else 0
        with (run / "train.log").open("w", encoding="utf8") as out:
            proc = subprocess.Popen(
                cmd,
                cwd=core.SD,
                env=core.env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.proc = proc
            if self.stop.is_set():
                proc.terminate()
            for line in proc.stdout:
                out.write(line)
                out.flush()
                m = re.search(r"^\s*steps:.*?\|\s*(\d+)/(\d+)", line)
                if m:
                    step = int(m[1])
                    v = re.search(r"avr_loss=([^\]\s,]+)", line)
                    if v:
                        loss = "    loss  " + v[1]
                    total = max(1, int(m[2]))
                    self.progress(min(step, total), total, f"训练   {step} / {total}" + loss)
                elif "Denoising steps:" in line or "Generating sample images" in line:
                    self.progress(min(step, max(1, c["steps"])), c["steps"], f"第 {step} 步  ·  正在生成版本预览")
                elif "saving checkpoint:" in line:
                    self.progress(min(step, max(1, c["steps"])), c["steps"], "正在保存权重…")
            exitcode = proc.wait()
        if self.stop.is_set():
            return ""
        if exitcode:
            raise RuntimeError(
                f"训练退出码 {exitcode}。点「训练日志」查看详情。\n"
                + (run / "train.log").read_text(encoding="utf8")[-650:]
            )
        rows = core.version_files(run)
        final = run / (c["name"] + ".safetensors")

        expected = set(core.versions(c["steps"], c["every"]))
        if {s for s, _, _ in rows} != expected or not final.exists():
            raise RuntimeError("版本数量不符，请查看日志。")
        for s, p, image in rows:
            from safetensors import safe_open

            with safe_open(p, framework="numpy") as f:
                if not f.keys() or int(f.metadata()["ss_steps"]) != s:
                    raise RuntimeError("权重校验失败：" + p.name)
        for s in sorted(expected):
            core.verify_previews(run, c, s)
        return f"训练完成   ·   累计 {base + c['steps']} 步   /   {len(expected)} 个进度点   /   点「版本对比」查看"

    def runs(self):
        return sorted(
            [p.parent for p in (self.project.parent / "runs").glob("*/settings.json")], reverse=True
        )

    def logs(self):
        paths = [r / "train.log" for r in self.runs() if (r / "train.log").exists()]
        if not paths:
            mb.showinfo("训练日志", "当前项目还没有训练日志。")
            return
        w = popup(self, "训练日志  /  " + paths[0].parent.name)
        box = tk.Text(
            w,
            width=95,
            height=28,
            wrap="word",
            bg=D,
            fg=C,
            font=("Consolas", 10),
            relief="flat",
            padx=12,
            pady=12,
        )
        box.pack(fill="both", expand=True)
        button(w, "打开所在目录", lambda: os.startfile(paths[0].parent)).pack(pady=5)

        def refresh():
            if not w.winfo_exists():
                return
            with paths[0].open("rb") as f:
                f.seek(max(0, paths[0].stat().st_size - 16000))
                data = f.read().decode("utf8", "replace")
            box.config(state="normal")
            box.delete("1.0", "end")
            box.insert("end", data)
            box.see("end")
            box.config(state="disabled")
            if self.busy:
                w.after(1200, refresh)

        refresh()

    def gallery(self):
        runs = self.runs()
        if not runs:
            mb.showinfo("版本对比", "开始训练后，在这里查看各版本和同种子预览。")
            return
        win = popup(self, "版本对比  /  选择左右两版")
        head = row(win, 10)
        sel = tk.StringVar(value=runs[0].name)
        choices = {d.name: d for d in runs}
        sides = []
        note = tk.StringVar()

        def draw(i):
            cb, art, t = sides[i]
            idx = cb.current()
            art.config(image="", text="暂无版本")
            art.image = None
            if idx < 0 or not data:
                return
            step, p, img = data[idx]
            if len(pictures) > 1:
                index = max(0, variants[i].current())
                img = core.sample_file(p.parent, run_name[0], step, index)
            t.set(p.name)
            if img:
                try:
                    im = core.photo(img)
                    im.thumbnail((390, 390))
                    art.image = ImageTk.PhotoImage(im)
                    art.config(image=art.image, text="")
                except OSError:
                    art.config(text="样图写入中，稍后刷新")
            else:
                art.config(text="这版没有样图")

        data = []
        variants = []
        pictures = []
        run_name = [""]

        def refresh():
            path = choices[sel.get()]
            data[:] = core.version_files(path)
            cfg = json.loads((path / "settings.json").read_text(encoding="utf8"))
            note.set(
                f"{cfg['base']}    /    Rank {cfg['rank']}    /    学习率 {cfg['lr']}    /    训练种子 {cfg['seed']}"
            )
            run_name[0] = cfg["name"]
            pictures[:] = core.variants(cfg) if cfg.get("preview") else []
            for i, box in enumerate(variants):
                if len(pictures) > 1:
                    box["values"] = [f"{n+1} · {v}" for n, v in enumerate(pictures)]
                    box.current(i if len(data) == 1 else 0)

                    box.pack(pady=(0, 4))
                else:
                    box.pack_forget()
            unique = {s: (s, p, img) for s, p, img in data}
            data[:] = list(unique.values())
            for i, (cb, art, t) in enumerate(sides):
                cb.set("")
                cb["values"] = [
                    f"第 {n + int(cfg.get('resume_base', 0))} 步" + ("  ·  最终版" if p.stem == cfg["name"] else "") for n, p, _ in data
                ]
                t.set("")
                if data:
                    cb.current(len(data) - 1 if i else 0)
                draw(i)

        combo(head, sel, choices, 25, refresh).pack(side="left", padx=12)
        button(head, "刷新", refresh).pack(side="left")
        button(head, "打开输出目录", lambda: os.startfile(choices[sel.get()])).pack(
            side="right", padx=12
        )
        label(win, textvariable=note, fg=M).pack()
        pair = row(win, 10)
        for i in range(2):
            pane = frame(pair)
            pane.pack(side="left", padx=8)
            t = tk.StringVar()
            cb = combo(pane, t, (), 20, lambda i=i: draw(i))
            cb.pack(pady=6)
            frame_for_variant = frame(pane)
            frame_for_variant.pack()
            variant = combo(frame_for_variant, tk.StringVar(), (), 38, lambda i=i: draw(i))
            variants.append(variant)
            name = tk.StringVar()
            stage = frame(pane, D, width=400, height=400)
            stage.pack()
            stage.pack_propagate(False)
            art = label(stage, fg=M)
            art.config(anchor="center")
            art.pack(fill="both", expand=True)
            label(pane, textvariable=name, fg=M, size=9, wraplength=395).pack(pady=6)
            sides.append((cb, art, name))
        refresh()

    def report_callback_exception(self, typ, value, tb):
        (self.home / "error.log").write_text(
            "".join(traceback.format_exception(typ, value, tb)), encoding="utf8"
        )
        mb.showerror("操作失败", str(value)[:650])


def main():
    try:
        Studio().mainloop()
    except Exception:
        (ROOT / "startup.log").write_text(traceback.format_exc(), encoding="utf8")
        ctypes.windll.user32.MessageBoxW(0, "请查看 MossTrain 目录中的 startup.log", "启动失败", 16)
        raise
