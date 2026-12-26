"""Startup-only user recipes. All argv, paths and capabilities come from code."""

import json
import os
import re
import tomllib
from dataclasses import replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from lora_studio import ROOT

from . import RECIPES


class Extension(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")
    name: str = Field(min_length=1, max_length=64, pattern=r"^[^\x00-\x1f]+$")
    template: str = Field(pattern="^(" + "|".join(r.id for r in RECIPES) + ")$")
    vram_mib: int = Field(default=8192, ge=1024, le=262144)
    res: int = Field(default=1024, ge=512, le=1536, multiple_of=64)
    rank: int = Field(default=16, ge=1, le=256)
    lr: float = Field(default=0.0001, ge=2e-9, le=0.1)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        value.encode("utf8")
        if not value.strip():
            raise ValueError("empty name")
        return value.strip()

    @field_validator("id")
    @classmethod
    def valid_id(cls, value):
        if re.fullmatch("con|prn|aux|nul|com[1-9]|lpt[1-9]", value):
            raise ValueError("reserved id")
        return value


def load(directory, registry, profile):
    root = Path(directory or os.environ.get("LORA_PROFILES", ROOT / "local-profiles"))
    if not root.is_dir():
        return
    for file in sorted(root.iterdir()):
        if file.suffix not in {".json", ".toml"}:
            continue
        try:
            if file.is_symlink() or not file.is_file() or file.stat().st_size > 65536:
                raise ValueError
            raw = file.read_text(encoding="utf-8-sig")
            data = json.loads(raw) if file.suffix == ".json" else tomllib.loads(raw)
            ext = Extension.model_validate(data)
            base = next(r for r in RECIPES if r.id == ext.template)
            options = ext.model_dump(
                exclude_unset=True, exclude={"template", "vram_mib"}
            )
            recipe = replace(base, **options, vram=data.get("vram_mib", base.vram))
            registry.register(profile(recipe))
        except (OSError, ValueError, RecursionError, OverflowError):
            registry.errors.append(
                f"{file.name} 加载失败，请检查格式、模板、参数范围和重复 ID"
            )
