"""UI-independent profiles. Only trusted Python code registers training adapters."""

from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Generic, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from lora_studio.core import captions
from lora_studio.core import studio_core as core


@dataclass(frozen=True)
class TaskTypeProfile:
    id: str
    name: str
    layouts: tuple[str, ...]
    triggers: tuple[str, ...]
    term_scopes: tuple[str, ...]
    steps: tuple[str, ...] = ("import", "crop", "caption", "review", "train", "compare")


class TrainingAdapter(Protocol):
    def defaults(self) -> dict: ...
    def preset(self, task: TaskTypeProfile, count: int) -> dict: ...
    def prepare(self, run: Path, items: list[dict], config: dict) -> list[str]: ...


@dataclass(frozen=True)
class ModelProfile:
    id: str
    name: str
    resolutions: tuple[int, ...] = ()
    caption_modes: tuple[str, ...] = ()
    adapter: TrainingAdapter | None = None
    vram_mib: int = 7680

    @property
    def status(self) -> str:
        return "executable" if self.adapter is not None else "template"


Profile = TypeVar("Profile", TaskTypeProfile, ModelProfile)


class Registry(Generic[Profile]):
    profile_type: type[Profile]

    def __init__(self, *profiles: Profile):
        self.errors: list[str] = []
        self._entries: dict[str, Profile] = {}
        for profile in profiles:
            self.register(profile)

    def register(self, profile: Profile) -> None:
        if not isinstance(profile, self.profile_type):
            raise TypeError("Incorrect profile type")
        if not profile.id.strip() or not profile.name.strip() or profile.id in self._entries:
            raise ValueError("Profiles require a unique ID and a display name")
        self._entries[profile.id] = profile

    def __getitem__(self, key: str) -> Profile:
        return self._entries[key]

    def __iter__(self):
        return iter(self._entries.values())


class TaskTypeRegistry(Registry[TaskTypeProfile]):
    profile_type = TaskTypeProfile


class ModelRegistry(Registry[ModelProfile]):
    profile_type = ModelProfile

    def adapter(self, key: str) -> TrainingAdapter:
        adapter = self[key].adapter
        if adapter is None:
            raise ValueError("No training adapter registered")
        return adapter


class MossAdapter:
    from lora_studio.web import web_moss as training

    kinds: ClassVar = {"character": "角色", "style": "画风", "clothing": "服装", "object": "物件"}

    def defaults(self) -> dict:
        config = core.preset("角色", 1)
        # A discovered base label may be an absolute local path.
        del config["base"]
        return config

    def preset(self, task: TaskTypeProfile, count: int) -> dict:
        return core.preset(self.kinds[task.id], count)

    def prepare(self, run: Path, items: list[dict], config: dict) -> list[str]:
        return core.prepare(run, items, config)


def builtin_models(directory=None) -> ModelRegistry:
    from .models import RECIPES, Adapter
    from .models.extensions import load

    def profile(r):
        return ModelProfile(
            r.id,
            r.name,
            tuple(range(512, 1537, 64)),
            tuple(core.CAP_FIELDS),
            Adapter(r),
            r.vram,
        )

    registry = ModelRegistry(
        ModelProfile(
            "moss",
            "MOSS",
            tuple(range(256, 1537, 16)),
            (*core.CAP_FIELDS, "混合"),
            MossAdapter(),
        ),
        *(profile(r) for r in RECIPES),
    )
    load(directory, registry, profile)
    return registry


def builtin_tasks() -> TaskTypeRegistry:
    grouped = ("flat", "variants", "shared_base", "parts")
    return TaskTypeRegistry(
        TaskTypeProfile(
            "character", "人物", grouped, ("global", "skin", "part"), ("shared", "skin")
        ),
        TaskTypeProfile("style", "画风", ("flat",), ("global",), ("shared",)),
        TaskTypeProfile(
            "clothing", "服装", grouped, ("global", "outfit", "part"), ("shared", "outfit")
        ),
        TaskTypeProfile("object", "物件", ("flat",), ("global",), ("shared",)),
    )


class VisionEndpointConfig(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True, extra="forbid")
    backend: Literal["openai", "blip"] = "openai"
    base_url: str = ""
    model: str = ""
    timeout: float = Field(default=90, gt=0, allow_inf_nan=False)
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)

    @model_validator(mode="after")
    def validate_endpoint(self):
        if self.backend == "blip":
            if self.api_key or self.base_url or self.model:
                raise ValueError("BLIP uses local resources only")
        else:
            captions.endpoint(self.base_url)
            if not self.model.strip():
                raise ValueError("Missing vision model")
        return self
