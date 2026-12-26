"""Trusted training bindings and declarative recipe metadata."""

import os
from dataclasses import dataclass
from pathlib import Path

import toml

from lora_studio.core import studio_core as core
from lora_studio.web import web_moss

SD_VERSION = "88ff6b5391e89822d0463df8769591273d0d28b1"
XL = (512, 768, 768, 1024, 1024)
TIERS = (6, 8, 12, 16, 24)


@dataclass(frozen=True)
class Recipe:
    id: str
    name: str
    architecture: str
    script: str
    network: str
    caption: str
    sizes: tuple
    vram: int
    components: tuple = ("pretrained_model_name_or_path",)
    engine: str = "sd-scripts"
    version: str = SD_VERSION
    rank: int = 16
    lr: float = 0.0001
    res: int = 1024


MUSUBI = "musubi-tuner"
MUSUBI_VERSION = "f8a1b03794a49239a3539015075f5123d6c07d66"
HEAVY = (0, 0, 0, 0, 512)
BASE = "pretrained_model_name_or_path"
RECIPES = [
    Recipe(
        "sdxl",
        "SDXL",
        "SDXL",
        "sdxl",
        "networks.lora",
        "短标签或自然描述，触发词置前",
        XL,
        8192,
    ),
    Recipe(
        "pony",
        "Pony",
        "SDXL · Pony",
        "sdxl",
        "networks.lora",
        "全局词 + 变体词，再加质量标签与内容标签。仅用于已核实 XL 架构、双编码器、预测类型与许可的权重",
        XL,
        8192,
        lr=0.00008,
    ),
    Recipe(
        "flux",
        "FLUX.1",
        "FLUX.1 dev",
        "flux",
        "networks.lora_flux",
        "触发词后用完整长句描述主体和背景",
        (0, 512, 512, 768, 768),
        12288,
        (BASE, "clip_l", "t5xxl", "ae"),
        res=768,
    ),
    Recipe(
        "anima",
        "Anima",
        "Anima",
        "anima",
        "networks.lora_anima",
        "触发词与主体标签，补充自然描述",
        (0, 512, 768, 1024, 1024),
        10240,
        (BASE, "qwen3", "vae"),
    ),
    Recipe(
        "qwen",
        "Qwen-Image",
        "Qwen-Image original",
        "qwen_image",
        "networks.lora_qwen_image",
        "自然语言描述画面、位置与文字",
        HEAVY,
        24576,
        ("dit", "text_encoder", "vae"),
        MUSUBI,
        MUSUBI_VERSION,
        8,
        0.00005,
        512,
    ),
    Recipe(
        "krea2",
        "Krea 2",
        "Krea 2 RAW",
        "krea2",
        "networks.lora_krea2",
        "长句描述布局和细节，训练请选择 RAW 权重",
        HEAVY,
        24576,
        ("dit", "text_encoder", "vae"),
        MUSUBI,
        MUSUBI_VERSION,
        8,
        0.0001,
        512,
    ),
]


def model_dir(recipe):
    return (
        Path(os.environ.get("LORA_WEIGHTS", core.ROOT / "models")).absolute()
        / recipe.id
    )


class Binding:
    def __init__(self, recipe):
        self.recipe = recipe

    def fields(self):
        rows = [
            f
            for f in web_moss.fields()
            if f["key"]
            not in {
                "swap",
                "base",
                "label_line",
                "preview",
                "negative",
                "cfg",
                "sample",
                "side",
            }
        ]
        for f in rows:
            if f["key"] == "caption_mode":
                f["options"] = list(core.CAP_FIELDS)
            if f["key"] == "res":
                f.update(step=64, min=512)
            if f["key"] == "every":
                f["label"] = "保存间隔"
        for key, label in [
            ("cache_latents", "缓存潜变量"),
            ("cache_text_encoder_outputs", "缓存文本编码"),
        ]:
            rows.append(
                dict(
                    key=key,
                    label=label,
                    type="boolean",
                    group="批量与显存",
                    advanced=True,
                )
            )
        if self.recipe.engine == MUSUBI:
            rows = [f for f in rows if not f["key"].startswith("cache_")]
        if self.recipe.script == "flux" or self.recipe.engine == MUSUBI:
            rows.append(
                dict(
                    key="fp8_base",
                    label="FP8 底模",
                    type="boolean",
                    group="批量与显存",
                    advanced=True,
                )
            )
        return rows

    def weights(self):
        return {
            k: str(model_dir(self.recipe) / (k + ".safetensors"))
            for k in self.recipe.components
        }

    def scripts(self):
        prefix = self.recipe.script
        if self.recipe.engine == MUSUBI:
            return [
                f"src/musubi_tuner/{prefix}_{stage}.py"
                for stage in (
                    "cache_latents",
                    "cache_text_encoder_outputs",
                    "train_network",
                )
            ]
        return [prefix + "_train_network.py"]

    def dependencies(self, cfg):
        r = self.recipe
        root = Path(
            os.environ.get(
                "LORA_MUSUBI" if r.engine == MUSUBI else "LORA_SD_SCRIPTS",
                core.ROOT / r.engine,
            )
        ).absolute()
        py = (
            root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        return {
            "训练 Python 环境": py,
            **{script: root / script for script in self.scripts()},
            **{k: Path(v) for k, v in self.weights().items()},
        }

    def plan(self, folder, cfg):
        r = self.recipe
        settings = dict(
            network_module=r.network,
            network_dim=cfg["rank"],
            network_alpha=float(cfg["alpha"]),
            learning_rate=float(cfg["lr"]),
            gradient_accumulation_steps=cfg["accum"],
            optimizer_type=cfg["optim"],
            lr_scheduler=cfg["scheduler"],
            mixed_precision="bf16",
            gradient_checkpointing=True,
            max_train_steps=cfg["steps"],
            save_every_n_steps=cfg["every"],
            output_dir=str(folder / "weights"),
            output_name="studio",
            seed=cfg["seed"],
        )
        settings.update(self.weights())
        if (r.engine == MUSUBI or r.script == "flux") and cfg.get("fp8_base"):
            settings["fp8_base"] = True
        ds = dict(
            resolution=[cfg["res"]] * 2, batch_size=cfg["batch"], enable_bucket=True
        )
        dataset = dict(datasets=[ds])
        scripts = self.scripts()
        data = ["--dataset_config", str(folder / "dataset.toml")]
        commands = []
        if r.engine == MUSUBI:
            ds.update(
                image_directory=str(folder / "data"),
                cache_directory=str(folder / "cache"),
                num_repeats=1,
                caption_extension=".txt",
            )
            variant = []
            if r.script == "qwen_image":
                variant = ["--model_version", "original"]
                settings.update(model_version="original")
            commands.append(
                ["python", scripts[0], *data, "--vae", settings["vae"], *variant]
            )
            commands.append(
                [
                    "python",
                    scripts[1],
                    *data,
                    "--text_encoder",
                    settings["text_encoder"],
                    "--batch_size",
                    "1",
                    *variant,
                ]
            )
            settings.update(
                sdpa=True,
                timestep_sampling="shift",
                weighting_scheme="none",
                discrete_flow_shift=2.2 if variant else 2.5,
            )
            if cfg["fp8_base"]:
                settings["fp8_scaled"] = True
        else:
            ds.update(
                bucket_reso_steps=64,
                min_bucket_reso=256,
                max_bucket_reso=cfg["res"] * 2,
                subsets=[
                    dict(
                        image_dir=str(folder / "data"),
                        caption_extension=".txt",
                        num_repeats=1,
                    )
                ],
            )
            settings.update(save_model_as="safetensors", network_train_unet_only=True)
            if r.script == "flux":
                settings.update(
                    sdpa=True,
                    timestep_sampling="flux_shift",
                    model_prediction_type="raw",
                    guidance_scale=1.0,
                )
            elif r.script == "anima":
                settings.update(timestep_sampling="sigmoid", discrete_flow_shift=1.0)
            for key in ("cache_latents", "cache_text_encoder_outputs"):
                if cfg[key]:
                    settings[key] = settings[key + "_to_disk"] = True
        commands.append(
            [
                "accelerate",
                "launch",
                "--mixed_precision",
                "bf16",
                scripts[-1],
                "--config_file",
                str(folder / "run.toml"),
                *data,
            ]
        )
        return {
            "run.toml": toml.dumps(settings),
            "dataset.toml": toml.dumps(dataset),
            "commands.json": commands,
        }

    def export(self, folder, items, cfg, renderer, stop, dry=False):
        files = self.plan(folder, cfg)
        folder.mkdir(parents=True, exist_ok=False)
        data = folder / "data"
        data.mkdir()
        for index, item in enumerate(items):
            if stop and stop.is_set():
                raise InterruptedError
            image = (
                renderer(item)
                if renderer
                else core.render(core.item_photo(item), item, cfg["res"])
            )
            pic = data / f"{index:05}.png"
            image.save(pic)
            line = core.training_lines(item, cfg)[0]
            pic.with_suffix(".txt").write_text(
                " ".join(line.splitlines()), encoding="utf8"
            )
        manifest = [
            {
                k: item.get(k, "")
                for k in (
                    "training_item",
                    "training_crop",
                    "training_version",
                    "outfit",
                )
            }
            | {"file": f"data/{i:05}.png"}
            for i, item in enumerate(items)
        ]
        core.save(folder / "images.json", manifest)
        settings = {f["key"]: cfg[f["key"]] for f in self.fields() if f["key"] in cfg}
        core.save(
            folder / "settings.json",
            dict(
                settings,
                side=512,
                dry_run=dry,
                model_id=self.recipe.id,
                engine_version=self.recipe.version,
            ),
        )
        for name, value in files.items():
            if name.endswith(".json"):
                core.save(folder / name, value)
            else:
                (folder / name).write_text(value, encoding="utf8")
        return files["commands.json"]

    def prepare(self, folder, items, cfg, renderer, stop, dry, state):
        if not dry:
            raise ValueError("External training only")
        self.export(folder, items, cfg, renderer, stop, True)
        return web_moss.rehearsal(folder, state)


class Adapter:
    def __init__(self, recipe):
        self.training = Binding(recipe)

    def defaults(self):
        r = self.training.recipe
        cfg = dict(
            res=r.res,
            rank=r.rank,
            alpha=r.rank,
            lr=r.lr,
            steps=15,
            every=3,
            optim="AdamW8bit",
            scheduler="constant",
            batch=1,
            accum=1,
            seed=42,
            caption_mode="中",
            cache_latents=True,
            cache_text_encoder_outputs=True,
        )

        if r.engine == MUSUBI:
            del cfg["cache_latents"], cfg["cache_text_encoder_outputs"]
        if r.engine == MUSUBI or r.script == "flux":
            cfg["fp8_base"] = True
        return cfg

    def preset(self, task, count):
        kind = {
            "character": "角色",
            "style": "画风",
            "clothing": "服装",
            "object": "物件",
        }[task.id]
        steps = min(
            1000000,
            max(count, 1)
            * {"character": 15, "style": 30, "clothing": 40, "object": 40}[task.id],
        )
        cfg = self.defaults()
        return dict(
            cfg,
            kind=kind,
            steps=steps,
            every=max(1, steps // 5),
            lr=cfg["lr"] / 2 if task.id == "style" else cfg["lr"],
            preview=False,
            side=512,
            trigger="",
            label_line=False,
        )

    def prepare(self, run, items, config):
        return self.training.export(run, items, config, None, None)[-1]


def memory_plan(model, cfg, device):
    """Use the assessment estimator for both model cards and final presets."""
    from lora_studio.web.hardware import estimate

    recipe = getattr(model.adapter.training, "recipe", None)
    res, rank = cfg["res"], cfg["rank"]
    budget = None
    level = "unknown"
    if device:
        total = device["total_mib"]
        budget = max(0, device["free_mib"] - max(1024, (total * 12 + 99) // 100))
        sizes = recipe.sizes if recipe else (0, 0, 512, 512, 768)
        tiers = {min(res, s) for t, s in zip(TIERS, sizes) if s and total >= t * 1024 - 256}
        if recipe:
            if total < 12032 or not tiers:
                rank = min(rank, 8)
            # Preserve rank while trying smaller buckets, then reduce rank at 512.
            for res in sorted(tiers | {512}, reverse=True):
                if estimate(model, dict(cfg, res=res, rank=rank)) <= budget:
                    break
            else:
                rank = min(rank, 8)
        required = estimate(model, dict(cfg, res=res, rank=rank))
        level = "trial" if tiers and required <= budget else "avoid"
    else:
        required = estimate(model, cfg)
    return dict(level=level, budget_mib=budget, required_mib=required, res=res, rank=rank)


def recommend(model, task, count, device):
    r = getattr(model.adapter.training, "recipe", None)
    cfg = model.adapter.preset(task, count)
    plan = memory_plan(model, cfg, device)
    reasons = [
        f"{task.name} · 有效裁切 {count} 张 · 目标 {cfg['steps']} 步 · 学习率 {cfg['lr']}"
    ]
    if device:
        if plan["res"] < cfg["res"] or plan["rank"] < cfg["rank"]:
            reasons.append("按显存档位和剩余预算降低训练尺寸或网络维度")
        cfg.update(res=plan["res"], rank=plan["rank"], alpha=min(cfg["alpha"], plan["rank"]))
        reasons.append(
            f"预计需要 {plan['required_mib']} MiB，预留余量后可用 {plan['budget_mib']} MiB，"
            + ("不建议本机尝试" if plan["level"] == "avoid" else "仅供试跑")
        )
    else:
        reasons.append("未获得显存读数，使用基础配方")
    if r:
        reasons.append(
            "固定裁切和标注，缓存潜变量与文本编码。"
            + ("FP8 底模需核实内核支持，计算仍用 bf16。" if cfg.get("fp8_base") else "")
        )
    reasons.append(
        f"{cfg['res']} px · Rank {cfg['rank']} · bf16 · "
        + ("实验起点，未校准峰值" if r else "保留 MOSS 原配方")
    )
    return cfg, dict(
        count=count,
        **plan,
        reasons=reasons,
        epochs=round(cfg["steps"] / count, 2) if count else None,
    )


def describe(model):
    trainer = getattr(model.adapter, "training", None)
    r = getattr(trainer, "recipe", None)
    moss = trainer is web_moss
    return dict(
        architecture=r.architecture if r else model.name,
        engine_ref=dict(
            id=r.engine if r else "sd-scripts", version=r.version if r else "local"
        )
        if trainer
        else {},
        capabilities=dict(
            export=bool(r or moss),
            dry_run=bool(trainer),
            train=moss,
            sample=moss,
            resume=moss,
            precision=["bf16"] if trainer else [],
            cache="required"
            if r and r.engine == MUSUBI
            else "optional"
            if r
            else "fixed",
        ),
        caption_advice=r.caption if r else "全局词 + 变体词，按档位审阅",
        memory=dict(
            vram_mib=model.vram_mib,
            tiers=dict(zip(TIERS, r.sizes if r else (0, 0, 512, 512, 768)))
            if trainer
            else {},
            evidence="未校准",
        ),
        exports=["dataset.toml", "run.toml", "commands.json"]
        if r
        else ["dataset.toml", "command.json"]
        if moss
        else [],
        dependencies=list(trainer.dependencies(model.adapter.defaults() | {"base": ""}))
        if trainer
        else [],
    )
