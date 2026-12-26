"""Source-scoped framing and the shared, versioned image input for Web consumers."""

import hashlib
import json
import os
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from lora_studio.core import studio_core as core

Target = Literal["vision", "train", "blip"]
CropId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Box = Annotated[list[Unit], Field(min_length=4, max_length=4)]


class Selection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    crop_id: CropId
    box: Box
    ratio: str
    res: int = Field(ge=256, le=1536, multiple_of=16)
    from_id: CropId | None = None


class Replace(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    version: str
    source_version: str
    crops: list[Selection]
    legacy_action: Literal["keep", "replace"] | None = None
    confirm_delete: bool = False


class Crop(BaseModel):
    crop_id: str
    item_id: str
    crop_version: str
    box: Box
    effective_box: Box
    ratio: str
    res: int
    vision: tuple[int, int]
    train: tuple[int, int]
    legacy_full: bool
    has_results: bool
    excluded: bool


class Frame(BaseModel):
    source_id: str
    version: str
    source_version: str
    width: int
    height: int
    crops: list[Crop]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def source_id(pid, row):
    return digest(f"{pid}:{os.path.normcase(os.path.normpath(row['path']))}")


def identity(aid, row):
    pending = row.get("web_pending") and "region" not in row
    return {
        "crop_id": None if pending else row.get("web_crop_id") or str(UUID(aid[:32])),
        "legacy_full": not pending and "region" not in row,
        "has_results": any(row.get(k) for k in core.CAP_FIELDS.values()),
    }


def registered(row):
    path = Path(row["path"])
    if (
        not path.is_absolute()
        or ".." in path.parts
        or path.suffix.lower() not in core.EXT
        or path.resolve() != path
        or not path.is_file()
    ):
        raise HTTPException(404, "source_unavailable")
    return path


def load_image(row, expected=None):
    try:
        raw = registered(row).read_bytes()
        token = hashlib.sha256(raw).hexdigest()
        if expected is not None and token != expected:
            raise HTTPException(409, "stale_source")
        return core.photo(BytesIO(raw)), token
    except (OSError, RuntimeError, ValueError, Image.DecompressionBombError):
        raise HTTPException(404, "source_unavailable") from None


def response(image, thumb=False):
    buf = BytesIO()
    if thumb:
        image.thumbnail((320, 320))
    image.save(buf, "JPEG" if thumb else "PNG")
    return Response(
        buf.getvalue(),
        media_type="image/jpeg" if thumb else "image/png",
        headers={"Cache-Control": "no-store"},
    )


def pixels(box, size):
    l, t, r, b = [round(x * n) for x, n in zip(box, size * 2)]
    if not (0 <= l < r <= size[0] and 0 <= t < b <= size[1]):
        raise HTTPException(422, "invalid_box")
    return [l, t, r, b]


def normalized(rect, size):
    return [x / n for x, n in zip(rect, size * 2)]


def describe(aid, row, size, token, default_res):
    rect = row.get("region", [0, 0, *size])
    l, t, r, b = rect
    box = normalized(rect, size)
    pixels(box, size)
    res = row.get("web_res", default_res)
    if type(res) is not int or not 256 <= res <= 1536 or res % 16:
        raise HTTPException(422, "invalid_resolution")
    item = {"x": 0.5, "y": 0.5, "z": 1.0, "ratio": "原比例"} | row
    if item["ratio"] not in core.RATIOS:
        raise HTTPException(422, "invalid_ratio")
    (x, y, right, bottom), train = core.geometry((r - l, b - t), item, res)
    # Keep every pixel for explicit original-aspect selections, even for panoramas.
    # Quantize before resampling so Lanczos cannot sample beyond the bright border.
    effective = (
        rect
        if item["ratio"] == "原比例" and item["z"] == 1
        else [l + round(x), t + round(y), l + round(right), t + round(bottom)]
    )
    effective_box = normalized(effective, size)
    pixels(effective_box, size)
    vision = tuple(round(n * max(1024, res) / res) for n in train)
    fields = identity(aid, row)
    revision = digest(
        json.dumps(
            [
                aid,
                token,
                rect,
                effective,
                item["ratio"],
                res,
                train,
                row.get("web_crop_revision"),
            ]
        )
    )
    return Crop(
        **fields,
        item_id=aid,
        crop_version=revision,
        box=box,
        effective_box=effective_box,
        ratio=item["ratio"],
        res=res,
        vision=vision,
        train=train,
        excluded=row.get("web_excluded", False),
    )


def source_rows(rows, pid, sid):
    group = {aid: row for aid, row in rows.items() if source_id(pid, row) == sid}
    if not group:
        raise HTTPException(404, "source_not_found")
    return group


def frame(group, sid, version, size, token, cfg):
    crops = [
        describe(aid, row, size, token, cfg.get("res", 512))
        for aid, row in group.items()
        if identity(aid, row)["crop_id"]
    ]
    return Frame(
        source_id=sid,
        version=version,
        source_version=token,
        width=size[0],
        height=size[1],
        crops=crops,
    )


def sample(rows, cfg, crop_id, crop_version, target: Target, *, output_res=None):
    """The sole Web sample resolver. Never substitute an original or thumbnail."""
    if target not in ("vision", "blip", "train"):
        raise HTTPException(422, "invalid_target")
    for aid, row in rows.items():
        if not crop_id or identity(aid, row)["crop_id"] != crop_id:
            continue
        if row.get("web_excluded"):
            raise HTTPException(409, "crop_excluded")
        image, token = load_image(row)
        crop = describe(aid, row, image.size, token, cfg.get("res", 512))
        if crop.crop_version != crop_version:
            raise HTTPException(409, "stale_crop")
        dims = crop.vision if target == "vision" else crop.train
        if output_res is not None and output_res != crop.res:
            dims = tuple(max(16, round(n * output_res / crop.res / 16) * 16) for n in dims)
        return image.crop(pixels(crop.effective_box, image.size)).resize(
            dims, Image.Resampling.LANCZOS
        )
    raise HTTPException(404, "crop_not_found")


def assignment(row):
    # Copies and undo may inherit group membership, never labels or row identity.
    return {
        k: deepcopy(row[k])
        for k in (
            "outfit",
            "parts",
            "web_root",
            "web_word",
            "web_parts",
            "web_shared",
            "web_manual",
            "web_excluded",
        )
        if k in row
    }


def resolve_assignments(selections, old, deleted, base, source):
    """Validate every edge, including retained provenance on already saved rows."""
    graph = {c.crop_id: (c.from_id,) if c.from_id else () for c in selections}
    origins = dict(old)
    try:
        for key in TopologicalSorter(graph).static_order():
            if key in old:
                continue
            if key in deleted:
                # A removed parent can supply assignment without being restored.
                # Only replace() consumes records for explicitly submitted rows.
                saved = deleted[key]
                if saved["source"] != source:
                    detail = "invalid_crop_id" if key in graph else "invalid_origin_crop"
                    raise HTTPException(422, detail)
                origins[key] = saved["assignment"]
            elif key not in graph:
                raise HTTPException(422, "invalid_origin_crop")
            elif graph[key]:
                origins[key] = origins[graph[key][0]]
            else:
                origins[key] = base
    except CycleError:
        raise HTTPException(422, "invalid_origin_crop") from None
    return origins


def replace(data, rows, group, body, size):
    old = {identity(aid, row)["crop_id"]: row for aid, row in group.items()}
    ids = {c.crop_id for c in body.crops}
    elsewhere = {
        identity(aid, row)["crop_id"] for aid, row in rows.items() if aid not in group
    }
    if len(ids) != len(body.crops) or ids & elsewhere:
        raise HTTPException(422, "invalid_crop_id")
    full = {key for key, row in old.items() if key and "region" not in row}
    if (
        full
        and ids - old.keys()
        and body.legacy_action != ("keep" if full & ids else "replace")
    ):
        raise HTTPException(422, "legacy_choice_required")
    if not body.confirm_delete and any(
        key and key not in ids and any(row.get(k) for k in core.CAP_FIELDS.values())
        for key, row in old.items()
    ):
        raise HTTPException(422, "confirm_delete_required")

    base = next(iter(group.values()))
    # Tk preserves workflow across saves. Keep undo metadata in the same atomic
    # commit as the rows, scoped to the registered source within this project.
    meta = data["config"].setdefault("workflow", {}).setdefault("workbench", {})
    deleted = meta.setdefault("deleted_crops", {})
    source = source_id("", base)
    origins = resolve_assignments(body.crops, old, deleted, base, source)
    pending = old.get(None)
    for key, previous_row in old.items():
        if key and key not in ids:
            deleted[key] = {"source": source, "assignment": assignment(previous_row)}

    result = []
    for n, c in enumerate(body.crops, 1):
        if c.ratio not in core.RATIOS:
            raise HTTPException(422, "invalid_ratio")
        rect = pixels(c.box, size)
        existing = old.get(c.crop_id)
        if existing is not None:
            row = deepcopy(existing)
        elif pending is not None and not c.from_id and c.crop_id not in deleted:
            row = deepcopy(pending)
            pending = None
        else:
            row = assignment(origins[c.crop_id])
            row.update(path=base["path"], web_id=uuid4().hex, caption="")
            deleted.pop(c.crop_id, None)
        previous = row.get("region", [0, 0, *size])
        if (
            existing is None
            or previous != rect
            or row.get("ratio", "原比例") != c.ratio
        ):
            row.update(x=0.5, y=0.5, z=1.0, via="区域", region=rect, ratio=c.ratio)
            row["web_crop_revision"] = uuid4().hex
        elif row.get("web_res", data["config"].get("res", 512)) != c.res:
            row["web_crop_revision"] = uuid4().hex
        row.setdefault("ratio", c.ratio)
        if "region" in row:
            row["region_no"] = n
        row.pop("web_pending", None)
        row.update(web_crop_id=c.crop_id, web_res=c.res)
        result.append(row)
    if not result:
        row = deepcopy(base)
        if None not in old:
            for key in (
                "region",
                "region_no",
                "web_crop_id",
                "web_crop_revision",
                "web_res",
                *core.CAP_FIELDS.values(),
            ):
                row.pop(key, None)
            row.update(
                x=0.5, y=0.5, z=1.0, ratio="原比例", caption="", web_pending=True
            )
        result.append(row)
    items = data["items"]
    first = next(i for i, item in enumerate(items) if item is base)
    data["items"] = (
        items[:first]
        + result
        + [row for aid, row in list(rows.items())[first:] if aid not in group]
    )
