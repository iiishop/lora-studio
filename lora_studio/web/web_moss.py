"""MOSS-specific web training schema and trusted local trainer settings."""

import sys
from pathlib import Path

from lora_studio.core import studio_core as core


def fields():
    result = []

    def add(key, label, kind="integer", low=None, high=None, **extra):
        row = dict(
            key=key, label=label, type=kind, group=group, advanced=advanced, **extra
        )
        if low is not None:
            row.update(min=low, max=high)
        result.append(row)

    advanced = False
    group = "数据与标注"
    if core.BASES:
        add("base", "底模权重", "select", options=list(core.BASES))
    add("res", "训练尺寸", "integer", 256, 1536, step=16, unit="px")
    add("caption_mode", "训练档位", "select", options=[*core.CAP_FIELDS, "混合"])
    add("label_line", "纯标签候选行", "boolean")
    group = "训练规模"
    add("lr", "学习率", "number", 1e-9, 0.1)
    add("steps", "目标总步数", "integer", 1, 1000000, unit="步")
    add("rank", "网络维度", "integer", 1, 256)
    add("every", "保存及采样间隔", "integer", 1, 1000000, unit="步")
    group = "输出"
    add("output", "输出目录", "directory")
    advanced = True
    group = "优化器与调度"
    add("optim", "优化器", "select", options=["AdamW", "AdamW8bit"])
    add("scheduler", "调度器", "select", options=["constant", "cosine", "linear"])
    group = "批量与显存"
    add("batch", "批量", "integer", 1, 8)
    add("accum", "梯度累积", "integer", 1, 128)
    add("swap", "换出层数", "integer", 0, 40)
    group = "网络"
    add("alpha", "Alpha", "number", 0.01, 256)
    group = "固定种子采样"
    add("preview", "生成样张", "boolean")
    add("seed", "种子", "integer", 0, 2**32 - 1)
    add("sample", "采样步数", "integer", 1, 150)
    add("side", "样张尺寸", "integer", 256, 1536, step=16, unit="px")
    add("cfg", "引导强度", "number", 1, 20)
    add("negative", "负面提示词", "text")
    return result


def dependencies(cfg):
    return {
        "训练 Python 环境": core.PY,
        "sd-scripts 训练器": core.SD / "moss_image_train_network.py",
        "底模权重": core.BASES.get(cfg["base"]),
        "文本编码器": core.TE,
        "VAE": core.VAE,
        "分词器": core.TOK / "tokenizer.json",
    }


def prepare(folder, items, cfg, renderer, stop, dry, state):
    cmd = core.prepare(folder, items, cfg, stop, renderer=renderer, dry_run=dry)
    if dry:
        return rehearsal(folder, state)
    core.save(folder / "command.json", cmd)
    return cmd


def rehearsal(folder, state):
    return [
        sys.executable,
        "-I",
        "-u",
        str(Path(__file__).with_name("web_rehearsal.py")),
        str(folder),
        str(state) if state else "",
    ]


def export(folder, items, cfg, renderer, stop):
    cmd = core.prepare(folder, items, cfg, stop, renderer=renderer, export_only=True)
    core.save(folder / "command.json", cmd)
    return [cmd]


def plan(folder, cfg):
    model = core.BASES.get(cfg["base"], core.ROOT / "models/moss/base.safetensors")
    return {"command.json": core.training_command(folder, cfg, model)}
