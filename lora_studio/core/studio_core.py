from lora_studio.core import binding
from pathlib import Path
import math, os, sys, re, json, datetime, subprocess, shutil
import cv2, numpy as np, toml
from PIL import Image, ImageOps

from lora_studio import ROOT
RATIOS = ("自动", "原比例", "1:1", "3:4", "2:3", "9:16", "4:3", "3:2", "16:9")
KINDS = ("角色", "画风", "服装", "物件")
EXT = {".png", ".jpeg", ".jpg", ".webp", ".bmp", ".tif", ".tiff"}


def photo(p):
    with Image.open(p) as im:
        im = ImageOps.exif_transpose(im)
        if "A" in im.getbands() or "transparency" in im.info:
            rgba = im.convert("RGBA")
            im = Image.new("RGB", im.size, "white")
            im.paste(rgba, mask=rgba.getchannel("A"))
        result = im.convert("RGB")
        result.info.clear()
        return result


def focus(im, kind):
    if kind == "画风":
        return 0.5, 0.5, "原图中心"
    im = im.copy()
    im.thumbnail((512, 512))
    w, h = im.size
    g = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY)
    if kind == "角色":
        for file in (
            ROOT / "models/animeface.xml",
            Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml",
        ):
            if not file.exists():
                continue
            det = cv2.CascadeClassifier(str(file))
            if det.empty():
                continue
            faces = det.detectMultiScale(cv2.equalizeHist(g), 1.1, 5, minSize=(26, 26))
            if len(faces):
                x, y, a, b = map(int, max(faces, key=lambda r: r[2] * r[3]))
                return (x + a * 0.5) / w, min(0.5, (y + b * 1.15) / h), "人脸优先"
    energy = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
    m = cv2.moments(energy)
    if not m["m00"]:
        return 0.5, 0.5, "居中"
    x, y = (m[k] / m["m00"] / l for k, l in [("m10", w), ("m01", h)])
    return x, (0.65 * y + 0.35 * 0.55 if kind == "服装" else y), "轮廓重心"


def ingest(path, kind):
    p = Path(path).resolve()
    im = photo(p)
    x, y, via = focus(im, kind)
    t = p.with_suffix(".txt")
    return dict(
        path=str(p),
        x=x,
        y=y,
        z=1.0,
        via=via,
        ratio="原比例" if kind == "画风" else "自动",
        caption=t.read_text(encoding="utf-8-sig").strip() if t.is_file() else "",
    )


def item_photo(item):
    return item_region(item, photo(item["path"]))


def item_region(item, image):
    if "region" not in item:
        return image
    l, t, r, b = item["region"]
    if not (0 <= l < r <= image.width and 0 <= t < b <= image.height):
        raise ValueError("裁剪区域超出原图，请重新设置：" + item["path"])
    return image.crop((l, t, r, b))


def geometry(size, item, res):
    w, h = size
    r = item["ratio"]
    f = lambda a: int(a.split(":")[0]) / int(a.split(":")[1])
    asp = max(0.333333, min(3, w / h))
    if r == "自动":
        asp = min([0.5, 2] + [f(k) for k in RATIOS[2:]], key=lambda a: abs(math.log(asp / a)))
    elif r != "原比例":
        asp = f(r)
    # Nearest legal size at the configured pixel budget.
    tw, th = [max(16, round(res * math.sqrt(a) / 16) * 16) for a in (asp, 1 / asp)]
    z = max(1.0, item["z"])
    cw = min(w, h * tw / th) / z
    ch = min(h, w * th / tw) / z
    x = min(max(item["x"] * w - cw / 2, 0), w - cw)
    y = min(max(item["y"] * h - ch / 2, 0), h - ch)
    return (x, y, min(w, x + cw), min(h, y + ch)), (tw, th)


def render(im, item, res, *, output_res=None):
    """Keep the training crop fixed when a caller needs more output pixels."""
    box, dims = geometry(im.size, item, res)
    if output_res is not None and output_res != res:
        dims = tuple(max(1, round(side * output_res / res)) for side in dims)
    return im.resize(dims, Image.Resampling.LANCZOS, box=box)


LIB = Path("F:/StableDiffusionLighter/models")
BASE_ALIASES = {
    "MiaoMiao Harem V1.1": LIB / "diffusion_models/MOSS/miaomiaoHaremMOSS_baseV11_int8.safetensors",
    "MOSS SFT": LIB / "diffusion_models/MOSS/moss_image_sft_int8_convrot.safetensors",
    "Kromoss": LIB / "diffusion_models/kromoss_int8_convrot.safetensors",
}
from scripts.tools.moss_scan import discover_bases

BASE_ROOTS = [
    LIB / "diffusion_models",
    LIB / "unet",
    LIB / "Stable-diffusion",
    Path("F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/models/diffusion_models"),
]
BASES, EXCLUDED = discover_bases(BASE_ROOTS, BASE_ALIASES)

TE = ROOT / "models/text_encoders/qwen3.5_9b_int8_convrot.safetensors"
VAE = LIB / "VAE/flux2-vae_small.safetensors"
TOK = ROOT / "models/tokenizer"
SD = ROOT / "sd-scripts"
PY = ROOT / ".venv/Scripts/python.exe"


def save(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def preset(kind, n):
    # 2026-12-25 按社区推荐配方调默认：角色约 15 步/张（≈15 epoch，见 mosstrain-studio 技能），不再按 50 步/张
    factor = {"角色": 15, "画风": 30, "服装": 40, "物件": 40}[kind]
    steps = max(200, min(3000, math.ceil(n * factor / 100) * 100))
    return dict(
        name="moss_lora",
        base=next(iter(BASES), ""),
        kind=kind,
        trigger="",
        weights="",
        resume="",
        preview_groups="",
        caption_mode="中",
        label_line=False,
        policy="跟随类型",
        role_mode="皮肤 + 可选组件",  # Direct callers may already supply explicit parts. GUI defaults to whole skins.
        garment_mode="本体 + 可选组件",
        part_bank="",
        outfit_bank="",
        lr="5e-5" if kind == "画风" else "1e-4",
        rank=32,
        alpha=32,
        steps=steps,
        every=100 * math.ceil(steps / 500),
        res=512,
        batch=1,
        accum=1,
        swap=20,
        seed=42,
        optim="AdamW8bit",
        scheduler="cosine",
        preview=True,
        prompt="",
        negative="bad anatomy, text, watermark, worst quality",
        sample=50,
        cfg=3.0,
        side=512,
    )


def _term_list(value, title):
    if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
        raise ValueError(title + "配置损坏，请检查项目文件")
    return value


def validate(c, *, dry_run=False):
    import copy
    workflow = c.get("workflow", {})
    if not isinstance(workflow, dict):
        raise ValueError("训练流程配置损坏，请检查项目文件")
    terms = c.get("outfit_terms", {})
    if not isinstance(terms, dict):
        raise ValueError("词组库配置损坏，请检查项目文件")
    for outfit, row in terms.items():
        if not isinstance(outfit, str) or not isinstance(row, dict):
            raise ValueError("词组库配置损坏，请检查项目文件")
        for layer in ("core", "extra"):
            if layer in row:
                _term_list(row[layer], "词组库")
    shared = _term_list(c.get("outfit_terms_shared", []), "共用词组")
    candidates = c.get("outfit_term_candidates", {})
    if not isinstance(candidates, dict):
        raise ValueError("词组候选配置损坏，请检查项目文件")
    for outfit, rows in candidates.items():
        if not isinstance(outfit, str) or not isinstance(rows, list):
            raise ValueError("词组候选配置损坏，请检查项目文件")
        for row in rows:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("term"), str)
                or row.get("scope") not in ("shared", "character", "scene")
                or type(row.get("count")) is not int
                or row["count"] < 1
            ):
                raise ValueError("词组候选配置损坏，请检查项目文件")
    c = {k: c.get(k, default) for k, default in preset("角色", 1).items()}
    if workflow:
        c["workflow"] = copy.deepcopy(workflow)
    if terms:
        c["outfit_terms"] = copy.deepcopy(terms)
    if shared:
        c["outfit_terms_shared"] = list(shared)
    if candidates:
        c["outfit_term_candidates"] = copy.deepcopy(candidates)
    if not re.fullmatch(r"[\w-]{1,48}", c["name"]) or re.fullmatch(
        "CON|AUX|PRN|NUL|COM[0-9]|LPT[0-9]", c["name"], re.I
    ):
        raise ValueError("输出名限 1 至 48 个汉字、字母、数字、下划线或短横线，避开系统保留名")
    for k, title, low, high in [
        ("steps", "总步数", 1, 1000000),
        ("every", "保存间隔", 1, 1000000),
        ("rank", "Rank", 1, 256),
        ("alpha", "Alpha", 0.01, 256),
        ("res", "训练尺寸", 256, 1536),
        ("batch", "批量", 1, 8),
        ("accum", "梯度累积", 1, 128),
        ("seed", "种子", 0, 2**32 - 1),
        ("swap", "换出层数", 0, 40),
        ("lr", "学习率", 1e-9, 0.1),
        ("sample", "采样步数", 1, 150),
        ("cfg", "CFG", 1, 20),
        ("side", "预览尺寸", 256, 1536),
    ]:
        try:
            v = (float if k in ("lr", "alpha", "cfg") else int)(str(c[k]))
        except ValueError:
            v = -1
        if not low <= v <= high:
            raise ValueError(f"{title} 请填 {low} 至 {high} 之间的有效数值")
        c[k] = v
    if c["res"] % 16 or c["side"] % 16:
        raise ValueError("尺寸须为 16 的倍数")
    if c["weights"] and c["resume"]:
        raise ValueError("旧 LoRA 权重和训练状态只能选一个")
    if (
        c["optim"] not in ("AdamW", "AdamW8bit")
        or c["scheduler"] not in ("constant", "cosine", "linear")
        or (not dry_run and c["base"] not in BASES)
        or c["kind"] not in KINDS
    ):
        raise ValueError("预设或底模不受支持")
    return c


def versions(steps, every):
    return [*range(every, steps, every), steps]


def audit(items, c):
    """训练前的数据体检：返回提醒文字列表，不阻止训练。"""
    notes = []
    guided = c.get("kind") == "角色" and c.get("policy", "跟随类型") == "跟随类型"
    if guided:
        bare = sum(1 for it in items if not (it.get("outfit") or "").strip())
        if bare:
            notes.append(f"{bare} 张没有皮肤词：前缀只挂触发词，会把别的皮肤混进触发词。")
        groups = {}
        for it in items:
            g = (it.get("outfit") or "").strip()
            if g:
                groups[g] = groups.get(g, 0) + 1
        for g, n in sorted(groups.items(), key=lambda kv: kv[1]):
            if n < 12:
                notes.append(f"皮肤词 {g} 只有 {n} 张，偏少。")
    seen = {}
    for it in items:
        p = it.get("path", "")
        if not p:
            continue
        if it.get("region"):
            tag = f"{Path(p).name} 区域{it.get('region_no', '')}"
        else:
            tag = Path(p).name
        key = (p, tuple(it.get("region") or ()))
        seen.setdefault(key, [tag, 0])[1] += 1
    dups = {tag: n for tag, n in seen.values() if n > 1}
    if dups:
        notes.append("同一原图同一裁剪出现多次：" + "、".join(f"{k}×{n}" for k, n in dups.items()))
    from lora_studio.core.flow_sampling import labels_on, stale
    expired = sum(stale(it, c) for it in items)
    if expired:
        notes.append(f"{expired} 条人工细节与当前裁剪不符，已排除，请重新确认。")
    if guided and not labels_on(c):
        notes.append("没开纯标签候选行：只想用「触发词+皮肤词」出图时，token 可能回想不稳。")
    return notes


def tokens(*chunks):
    result = {}
    for chunk in chunks:
        for raw in re.split("[,，\\n]", chunk or ""):
            tag = " ".join(raw.split())
            if tag:
                result.setdefault(tag.casefold(), tag)
    return list(result.values())


def look(item):
    return ", ".join(tokens(item.get("outfit", ""), *item.get("parts", [])))


CAP_FIELDS = {"短": "caption_short", "中": "caption", "长": "caption_long"}
SEP = "---===---"


def fields_for(mode):
    return tuple(CAP_FIELDS.values()) if mode == "混合" else (CAP_FIELDS[mode],)


def missing_fields(item, mode):
    return [k for k in fields_for(mode) if not item.get(k, "").strip()]


def training_lines(item, cfg):
    from lora_studio.core.captions import reject_decline
    mode = cfg.get("caption_mode", "中")
    if missing_fields(item, mode):
        raise ValueError("所选长度有空白，先补全或改用其他长度。")
    lines = []
    for k in fields_for(mode):
        text = item[k].strip()
        reject_decline(text)
        if SEP in text:
            raise ValueError("单档描述不能包含候选分隔符 " + SEP)
        lines.append(caption_for(cfg["trigger"], dict(binding.effective(item, cfg), caption=text)))
    from lora_studio.core.flow_sampling import candidates, detail_for
    detail = detail_for(item, cfg)
    if detail:
        lines = [line + " " + detail for line in lines]
    label = ", ".join(tokens(cfg["trigger"], look(binding.effective(item, cfg))))
    if SEP in label:
        raise ValueError("标签不能包含候选分隔符 " + SEP)
    return candidates(lines, label, cfg)


def caption_for(trigger, item):
    prefix = tokens(trigger, look(item))
    raw = " ".join(item.get("caption", "").split())
    if not prefix:
        return raw
    keys = {v.casefold() for v in prefix}
    tail = [s.strip() for s in raw.split(",") if s.strip() and s.strip().casefold() not in keys]
    return ", ".join(prefix + tail)


def folder_tags(root, file):
    dirs = Path(file).relative_to(root).parent.parts
    group = dirs[0].strip() if dirs and dirs[0].lower() != "_base" else ""
    return group, tokens(*(d.replace("+", ",") for d in dirs[1:]))


def apply_tags(items, outfit, add, remove, replace=False):
    excluded = {x.casefold() for x in remove}
    for it in items:
        if outfit is not None:
            it["outfit"] = outfit.strip()
        existing = [] if replace else it.get("parts", [])
        it["parts"] = [s for s in tokens(*existing, *add) if s.casefold() not in excluded]


def variants(c, items=None):
    from lora_studio.core import flow_exam
    if flow_exam.active(c):
        rows = flow_exam.questions(items, c) if items is not None else c.get("exam_rows", [])
        return [q["label"] for q in rows]
    return list(
        dict.fromkeys(
            line.strip() for line in c.get("preview_groups", "").splitlines() if line.strip()
        )
    )


def sample_texts(items, c):
    from lora_studio.core import flow_exam
    if flow_exam.active(c):
        return [q["prompt"] for q in flow_exam.questions(items, c)]
    groups = variants(c)
    common = c["prompt"].strip()
    if not groups:
        return [
            caption_for(
                c["trigger"],
                (
                    {"caption": common}
                    if common
                    else dict(
                        binding.effective(items[0], c),
                        caption=items[0].get(CAP_FIELDS.get(c.get("caption_mode"), "caption"), ""),
                    )
                ),
            )
        ]
    return [
        caption_for(
            c["trigger"],
            {
                "outfit": "" if line == "_base" else line,
                "caption": common,
            },
        )
        for line in groups
    ]


def sample_file(run, name, step, index=0):
    return next(
        iter(sorted((run / "sample").glob(f"{name}_{step:06d}_{index:02d}_*.png"), reverse=True)),
        None,
    )


def verify_previews(run, cfg, step):
    if not cfg["preview"]:
        return
    if (run / "settings.json").is_file():
        saved = json.loads((run / "settings.json").read_text(encoding="utf8"))
        if "exam_rows" in saved:
            cfg = saved
    for index, group in enumerate(variants(cfg) or ["默认预览"]):
        image = sample_file(run, cfg["name"], step, index)
        context = f"第 {step} 步，第 {index+1} 组「{group}」"
        if not image:
            raise RuntimeError(context + "缺少样图，权重已保留")
        try:
            with Image.open(image) as im:
                im.verify()
        except (OSError, SyntaxError, ValueError) as exc:
            raise RuntimeError(context + "样图损坏，权重已保留") from exc


def weight_info(path):
    from safetensors import safe_open

    p = Path(path)
    if p.suffix.lower() != ".safetensors" or not p.is_file() or not p.is_absolute():
        raise ValueError("请选择本工作台已保存的 LoRA .safetensors 文件")
    try:
        with safe_open(str(p), framework="numpy") as f:
            m = f.metadata() or {}
            if (
                m.get("ss_base_model_version") != "moss_image"
                or m.get("ss_network_module") != "networks.lora_generic"
            ):
                raise ValueError("需要含训练信息的 MOSS lora_generic 权重")
            rank, alpha = int(m["ss_network_dim"]), float(m["ss_network_alpha"])
            matches = [k for k, v in BASES.items() if v.name == m.get("ss_sd_model_name")]
            base = matches[0] if len(matches) == 1 else None
            if not base or not 1 <= rank <= 256 or not 0.01 <= alpha <= 256:
                raise ValueError("无法确认原底模、Rank 或 Alpha")
            if len(f.keys()) != 42 * 6 * 3:
                raise ValueError("仅支持工作台原生 42 层完整 LoRA")
            dims = dict(
                q=(3072, 3072),
                k=(3072, 3072),
                v=(3072, 3072),
                o=(3072, 3072),
                ffn_down=(8192, 3072),
                ffn_up_gate=(3072, 16384),
            )
            for layer in range(42):
                for suffix, (inp, out) in dims.items():
                    key = f"lora_unet_layers_{layer}_proj_{suffix}."
                    if (
                        f.get_slice(key + "lora_down.weight").get_shape() != [rank, inp]
                        or f.get_slice(key + "lora_up.weight").get_shape() != [out, rank]
                        or not math.isclose(
                            float(f.get_tensor(key + "alpha").item()), alpha, rel_tol=0.005
                        )
                    ):
                        raise ValueError("旧权重的层尺寸或 Alpha 不一致")
        return dict(base=base, rank=rank, alpha=alpha)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("权重损坏、缺少训练信息或格式不兼容") from exc


def state_info(path):
    """校验工作台保存的训练状态文件夹（优化器 + 权重 + 步数），返回 {step, base, rank, alpha}。"""
    p = Path(path)
    if not p.is_dir():
        raise ValueError("请选择训练状态文件夹（runs 里名字以 -state 结尾的那个）")
    ts = p / "train_state.json"
    if not ts.is_file():
        raise ValueError("这个文件夹里没有 train_state.json，不是训练状态")
    try:
        data = json.loads(ts.read_text(encoding="utf8"))
        step = int(data["current_step"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("train_state.json 损坏，读不出步数") from exc
    if step <= 0:
        raise ValueError("这个状态记录的步数是 0，不能用")
    for name in ("model.safetensors", "optimizer.bin", "scheduler.bin"):
        if not (p / name).is_file():
            raise ValueError(f"状态文件夹缺少 {name}，不能恢复权重与优化器")
    info = dict(step=step, local_step=step, base=None, rank=None, alpha=None)
    s = p.parent / "settings.json"
    if s.is_file():
        try:
            cfg = json.loads(s.read_text(encoding="utf8"))
            info["step"] = step + max(0, int(cfg.get("resume_base", 0)))
            base = cfg.get("base") if cfg.get("base") in BASES else None
            rank = int(cfg.get("rank", 0))
            alpha = float(cfg.get("alpha", 0))
            if base and 1 <= rank <= 256 and 0.01 <= alpha <= 256:
                info.update(base=base, rank=rank, alpha=alpha)
        except (OSError, ValueError, TypeError):
            pass
    return info


def prepare(run, items, c, stop=None, *, renderer=None, dry_run=False, export_only=False):
    c = validate(c, dry_run=dry_run or export_only)
    model = BASES.get(c["base"], ROOT / "models/moss/base.safetensors") if export_only else (
        None if dry_run else BASES[c["base"]]
    )
    for p in [model, TE, VAE, TOK / "tokenizer.json", PY, SD / "moss_image_train_network.py"]:
        if not (dry_run or export_only) and not p.is_file():
            raise FileNotFoundError(p)
    if not items:
        raise ValueError("请先导入图片")
    from lora_studio.core.flow_sampling import labels_on, outfit, repeats
    counts = repeats(c)
    prepared = []
    for index, item in enumerate(items, 1):
        try:
            prepared.append(("\n" + SEP + "\n").join(training_lines(item, c)))
        except ValueError as exc:
            raise ValueError(f"第 {index} 张：{exc}") from exc
    if c["weights"]:
        expected = weight_info(c["weights"])
        if any(c[k] != v for k, v in expected.items()):
            raise ValueError("与旧 LoRA 的底模、Rank 或 Alpha 不符，请重新选择权重或切回从头训练")
    state = None
    if c["resume"]:
        state = state_info(c["resume"])
        for k in ("base", "rank", "alpha"):
            if state[k] is not None and c[k] != state[k]:
                raise ValueError("底模、Rank 或 Alpha 与所选训练状态不符，请重新选择状态")
        c["resume_base"] = state["step"]
    from lora_studio.core import flow_exam
    if dry_run:
        c["dry_run"] = True
    if flow_exam.active(c):
        c["exam_rows"] = flow_exam.questions(items, c)
    run.mkdir(parents=True, exist_ok=False)
    save(run / "settings.json", c)
    save(run / "images.json", items)

    groups = {}
    for j, it in enumerate(items):
        if stop and stop.is_set():
            raise InterruptedError("已取消导出")
        im = renderer(it) if renderer else render(item_photo(it), it, c["res"])
        w, h = im.size
        repeat = counts.get(outfit(it, c), 1)
        suffix = "" if repeat == 1 else f"_r{repeat}"
        subsets = groups.setdefault((w, h), {})
        d = subsets.setdefault(repeat, run / "data" / f"{w}x{h}{suffix}")
        d.mkdir(exist_ok=True, parents=True)
        im.save(d / f"{j:05}.png")
        (d / f"{j:05}.txt").write_text(prepared[j], encoding="utf8")
    ds = [
        dict(
            resolution=list(size),
            enable_bucket=False,
            batch_size=c["batch"],
            subsets=[
                dict(
                    image_dir=d.resolve().as_posix(),
                    num_repeats=repeat,
                    caption_extension=".txt",
                    enable_multiline_caption=c["caption_mode"] == "混合" or labels_on(c),
                    multiline_caption_separator=SEP,
                )
                for repeat, d in subsets.items()
            ],
        )
        for size, subsets in groups.items()
    ]
    (run / "dataset.toml").write_text(toml.dumps(dict(datasets=ds)), encoding="utf8")
    if dry_run:
        from lora_studio.core import flow_snapshot
        flow_snapshot.record(run, items, c, ["dry_run", f"--dataset_config={run / 'dataset.toml'}"])
        return []
    cmd = training_command(run, c, model, items)
    from lora_studio.core import flow_snapshot
    flow_snapshot.record(run, items, c, cmd)
    return cmd


def training_command(run, c, model, items=None):
    """Build the same argv for preview and execution. Only execution writes prompts."""
    kw = dict(
        pretrained_model_name_or_path=model,
        text_encoder=TE,
        vae=VAE,
        tokenizer_cache_dir=TOK,
        dataset_config=run / "dataset.toml",
        output_dir=run,
        output_name=c["name"],
        save_model_as="safetensors",
        network_module="networks.lora_generic",
        network_dim=c["rank"],
        network_alpha=c["alpha"],
        learning_rate=c["lr"],
        optimizer_type=c["optim"],
        lr_scheduler=c["scheduler"],
        gradient_accumulation_steps=c["accum"],
        timestep_sampling="truncated_logit_normal",
        logit_mean=-1.09,
        logit_std=0.95,
        discrete_flow_shift=1.0,
        max_train_steps=c["steps"],
        mixed_precision="bf16",
        text_encoder_blocks_to_swap=32,
        max_data_loader_n_workers=2,
        logging_dir=run / "logs",
        log_with="tensorboard",
        seed=c["seed"],
        save_every_n_steps=c["every"],
    )
    if c["resume"]:
        kw["resume"] = str(Path(c["resume"]))
        # Restore optimizer state but count just this segment; otherwise kohya skips whole epochs.
        kw["initial_step"] = 0
    elif c["weights"]:
        kw["network_weights"] = c["weights"]
    kw["save_last_n_steps_state"] = c["every"]
    if c["swap"]:
        kw["blocks_to_swap"] = c["swap"]
    if c["preview"] and items is not None:
        rows = c.get("exam_rows") or [dict(prompt=p, seed=c["seed"]) for p in sample_texts(items, c)]
        save(
            run / "prompts.json",
            [
                dict(
                    prompt=q["prompt"],
                    negative_prompt=c["negative"],
                    width=c["side"],
                    height=c["side"],
                    scale=c["cfg"],
                    seed=q["seed"],
                    sample_steps=c["sample"],
                )
                for q in rows
            ],
        )
    if c["preview"]:
        kw.update(sample_prompts=run / "prompts.json", sample_every_n_steps=c["every"])
    flags = "network_train_unet_only gradient_checkpointing cache_latents cache_latents_to_disk cache_text_encoder_outputs cache_text_encoder_outputs_to_disk save_state save_state_on_train_end persistent_data_loader_workers".split()
    cmd = (
        [str(PY), "-u", str(Path(__file__).resolve().with_name("train_entry.py"))]
        + [f"--{k}={v}" for k, v in kw.items()]
        + ["--" + k for k in flags]
    )
    return cmd


def env():
    e = os.environ.copy()
    e.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        TOKENIZERS_PARALLELISM="false",
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        PYTORCH_ALLOC_CONF="expandable_segments:True",
    )
    return e


def version_files(run):
    from safetensors import safe_open

    c = json.loads((run / "settings.json").read_text(encoding="utf8"))
    n = c["steps"]
    base = int(c.get("resume_base", 0))
    name = c["name"]
    result = []
    for p in run.glob("*.safetensors"):
        match = re.fullmatch(re.escape(name) + r"-step(\d+)", p.stem)
        if p.stem != name and not match:
            continue
        s = int(match[1]) if match else base + n
        try:
            with safe_open(str(p), framework="numpy") as f:
                meta = f.metadata() or {}
            if meta.get("ss_steps"):
                s = int(meta["ss_steps"])
        except Exception:
            pass
        image = sample_file(run, name, s)
        result.append((s, p, image))
    return sorted(result, key=lambda x: (x[0], x[1].stem == name))

