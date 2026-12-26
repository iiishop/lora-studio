"""Project storage for the local workbench. project.json remains authoritative."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from lora_studio.core import binding
from lora_studio.core import studio_core as core
from lora_studio.web import web_crops as crops
from lora_studio.web.web_label_jobs import label_routes
from lora_studio.web.workbench import MossAdapter

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)
]
Word = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=256, pattern=r"^[^,，\r\n]*$"),
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Directory(Input):
    directory: Text


class Create(Directory):
    name: Text
    trigger: Word
    task_type: Text
    base_model: Text


class Import(Directory):
    version: Text


class Edit(Input):
    id: Text
    word: Word | None = None
    shared: bool | None = None
    excluded: bool | None = None


class GroupEdit(Input):
    id: Text
    word: Word


class ComparisonTarget(Input):
    source_id: Text
    source_version: Text
    item_id: Text
    crop_id: Text | None
    crop_version: Text | None


class Patch(Input):
    comparison: list[ComparisonTarget] | None = Field(default=None, min_length=2)
    groups: list[GroupEdit] = Field(default_factory=list)
    version: Text
    name: Text | None = None
    trigger: Word | None = None
    task_type: Text | None = None
    base_model: Text | None = None
    items: list[Edit] = Field(default_factory=list)


class Asset(BaseModel):
    source_id: str
    crop_id: str | None
    legacy_full: bool
    has_results: bool
    id: str
    filename: str
    group: str
    group_id: str | None
    group_word: str
    source_group: str
    word: str
    parts: list[str]
    shared: bool
    excluded: bool
    prefix: str
    region: tuple[int, int, int, int] | None


class Project(BaseModel):
    id: str
    version: str
    directory: str
    name: str
    trigger: str
    task_type: str
    base_model: str
    defaults: dict
    last_root: str
    items: list[Asset]


class SavedFrame(BaseModel):
    project: Project
    frame: crops.Frame


class Report(BaseModel):
    project: Project
    added: int
    duplicates: int
    warnings: list[str]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def directory(value):
    path = Path(value)
    if not path.is_absolute() or "\0" in value:
        raise HTTPException(422, "absolute_directory_required")
    return path.resolve()


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def read(file):
    if linked(file) or not file.is_file():
        raise HTTPException(404, "project_not_found")
    raw = file.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("config"), dict)
        or not isinstance(data.get("items"), list)
    ):
        raise HTTPException(422, "invalid_project")
    # Reconcile only the working copy. Version checks still use the exact file bytes.
    for row in data["items"]:
        if not isinstance(row, dict):
            raise HTTPException(422, "invalid_project")
        reconcile_pause(row)
    return raw, data


def version(file, raw):
    return digest(os.path.normcase(str(file)) + hashlib.sha256(raw).hexdigest())


def save(file, raw, previous):
    path = None
    try:
        with NamedTemporaryFile(dir=file.parent, delete=False) as tmp:
            path = Path(tmp.name)
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
        if previous is None:
            try:
                os.link(path, file)
            except FileExistsError:
                raise HTTPException(409, "project_exists") from None
        else:
            if linked(file) or file.read_bytes() != previous:
                raise HTTPException(409, "stale_version")
            os.replace(path, file)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


def project_id(root, folder):
    if folder.parent == root and not folder.name.startswith("ext-"):
        return folder.name
    return "ext-" + digest(os.path.normcase(str(folder)))


class Catalog:
    """Serialize local writers across windows and server processes sharing this catalog."""

    def __init__(self, root):
        self.root = root.resolve()

    @contextmanager
    def writer(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.root / ".recent.sqlite")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS recent (path TEXT UNIQUE)")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def folders(self):
        if not self.root.exists():
            return {}
        result = {}
        if (self.root / ".recent.sqlite").exists():
            with closing(sqlite3.connect(self.root / ".recent.sqlite")) as db:
                for (name,) in db.execute(
                    "SELECT path FROM recent ORDER BY rowid DESC"
                ):
                    folder = Path(name)
                    if (
                        folder.resolve() == folder
                        and (folder / "project.json").is_file()
                    ):
                        result[project_id(self.root, folder)] = folder
        for folder in sorted(self.root.iterdir()):
            if not linked(folder) and (folder / "project.json").is_file():
                result[project_id(self.root, folder)] = folder
        return result

    def file(self, pid):
        folder = self.folders().get(pid)
        if folder is None:
            raise HTTPException(404, "project_not_found")
        return folder / "project.json"


def source(row, data):
    path = Path(row["path"])
    root = row.get("web_root", data.get("last_root"))
    if root and path.is_relative_to(root):
        return core.folder_tags(root, path)[0]
    return row.get("outfit", "")


def index_rows(data, pid):
    rows = {}
    for n, row in enumerate(data["items"]):
        key = row.setdefault("web_id", digest(f"{n}:{row['path']}"))
        aid = digest(f"{pid}:{key}")
        # Tk adds a region by deep-copying the original row, including web_id.
        while aid in rows:
            row.pop("web_crop_id", None)
            key = row["web_id"] = digest(f"{key}:{n}")
            aid = digest(f"{pid}:{key}")
        rows[aid] = row
    return rows


def mapping_key(row, data, pid):
    root = row.get("web_root", data.get("last_root", "")).casefold()
    name = source(row, data)
    if (
        not root
        or not name
        or not Path(row["path"]).is_relative_to(
            row.get("web_root") or data["last_root"]
        )
    ):
        return None, "", ""
    return digest(json.dumps([pid, root, name])), root, name


def disk_tags(row):
    return row.get("outfit", ""), row.get("parts", [])


def reconcile_pause(row):
    # Web always writes the same empty pair on pause, including legacy projects.
    # A later Tk change to either field supersedes the entire backup.
    if row.get("web_shared") and disk_tags(row) != ("", []):
        row.pop("web_word", None)
        row.pop("web_parts", None)
        row["web_manual"] = True


def item_tags(row):
    if row.get("web_shared") and disk_tags(row) == ("", []):
        return row.get("web_word", ""), row.get("web_parts", [])
    return disk_tags(row)


def automatic_shared(row, root, grouped_roots):
    if row.get("web_manual") or not root or root not in grouped_roots:
        return False
    path = Path(row["path"])
    if not path.is_relative_to(root):
        return False
    # The import root and original path reconstruct the directory defaults even
    # for old projects. No live directory scan or change of root on reimport.
    group, parts = core.folder_tags(root, path)
    return not group and disk_tags(row) == ("", parts)


def edit_groups(rows, data, pid, edits):
    groups = {}
    for row in rows:
        gid, root, name = mapping_key(row, data, pid)
        if gid:
            groups.setdefault(gid, []).append((root, name, row))
    for edit in edits:
        if edit.id not in groups:
            raise HTTPException(404, "group_not_found")
        if edit.word.casefold() == "_base":
            raise HTTPException(422, "invalid_word")
        root, name, _ = groups[edit.id][0]
        mapping = data.setdefault("folder_maps", {}).setdefault(root, {})
        old = mapping.get(name, name)
        mapping[name] = edit.word
        for _, _, row in groups[edit.id]:
            if row.get("web_manual") or item_tags(row)[0] != old:
                continue
            row["web_word" if row.get("web_shared") else "outfit"] = edit.word


def assets(data, task, pid):
    cfg = data["config"]
    grouped = bool({"skin", "outfit"}.intersection(task.triggers))

    def origin(row):
        return row.get("web_root", data.get("last_root"))

    grouped_roots = {
        root
        for row in data["items"]
        if (root := origin(row))
        and Path(row["path"]).is_relative_to(root)
        and source(row, data)
    }
    for aid, row in index_rows(data, pid).items():
        group = source(row, data)
        word, parts = item_tags(row)
        shared = row.get("web_shared")
        if shared is None:
            shared = automatic_shared(row, origin(row), grouped_roots)
        tags = {}
        if grouped and not shared:
            tags["outfit"] = word
            if "part" in task.triggers and binding.parts_on(cfg):
                tags["parts"] = parts
        gid, root, name = mapping_key(row, data, pid)
        group_word = data.get("folder_maps", {}).get(root, {}).get(name, name)
        yield Asset(
            source_id=crops.source_id(pid, row),
            **crops.identity(aid, row),
            group_id=gid,
            group_word=group_word,
            id=aid,
            filename=Path(row["path"]).name,
            source_group=group,
            group="shared" if shared else group or word or "main",
            word=word,
            parts=parts,
            shared=shared,
            excluded=row.get("web_excluded", False),
            prefix=core.caption_for(cfg.get("trigger", ""), tags),
            region=row.get("region"),
        )


def check_comparison(pid, body, rows, cfg):
    """Bind all previewed references to the current files under the project writer."""
    targets = body.comparison
    selected = {edit.id for edit in body.items}
    if (
        body.model_fields_set - {"version", "items", "comparison"}
        or not selected
        or len(selected) != len(body.items)
        or any(
            edit.model_fields_set != {"id", "excluded"} or not edit.excluded
            for edit in body.items
        )
    ):
        raise HTTPException(422, "invalid_comparison")

    by_crop = targets[0].crop_id is not None
    versions = {}
    compared = set()
    for ref in targets:
        key = ref.item_id if by_crop else ref.source_id
        if (
            key in compared
            or (ref.crop_id is not None) != by_crop
            or (ref.crop_version is not None) != by_crop
        ):
            raise HTTPException(422, "invalid_comparison")
        compared.add(key)
        row = rows.get(ref.item_id)
        if (
            not row
            or row.get("web_excluded")
            or crops.source_id(pid, row) != ref.source_id
        ):
            raise HTTPException(409, "stale_source")
        if ref.source_id not in versions:
            image, token = preview_source(row, ref.source_version)
            versions[ref.source_id] = image.size, token
        size, token = versions[ref.source_id]
        if token != ref.source_version:
            raise HTTPException(409, "stale_source")
        if by_crop:
            try:
                crop = crops.describe(
                    ref.item_id, row, size, token, cfg.get("res", 512)
                )
            except (HTTPException, ValueError, TypeError):
                raise HTTPException(409, "stale_crop") from None
            if crop.crop_id != ref.crop_id or crop.crop_version != ref.crop_version:
                raise HTTPException(409, "stale_crop")

    allowed = (
        compared
        if by_crop
        else {
            aid
            for aid, row in rows.items()
            if not row.get("web_excluded") and crops.source_id(pid, row) in compared
        }
    )
    if not selected < allowed:
        raise HTTPException(422, "invalid_comparison")


def preview_source(row, expected):
    try:
        return crops.load_image(row, expected)
    except HTTPException:
        if expected is None:
            raise
        raise HTTPException(409, "stale_source") from None


def edit_row(row, edit):
    if edit.excluded is not None:
        row["web_excluded"] = edit.excluded
    if edit.word is None and (
        edit.shared is None or edit.shared == row.get("web_shared")
    ):
        return
    word, parts = item_tags(row)
    if edit.word is not None:
        if edit.word.casefold() == "_base":
            raise HTTPException(422, "invalid_word")
        word = edit.word
        row["web_manual"] = True
    if edit.shared is not None:
        row["web_shared"] = edit.shared
    if row.get("web_shared"):
        row["web_word"], row["web_parts"] = word, parts
        row["outfit"], row["parts"] = "", []
    else:
        row["outfit"], row["parts"] = word, parts
        row.pop("web_word", None)
        row.pop("web_parts", None)


def scan(data, root):
    if not root.is_dir():
        raise HTTPException(422, "directory_not_found")
    seen = {}
    for row in data["items"]:
        seen.setdefault(Path(row["path"]).resolve(), []).append(row)
    if data.get("last_root"):
        for row in data["items"]:
            if Path(row["path"]).is_relative_to(data["last_root"]):
                row.setdefault("web_root", data["last_root"])
    mapping = data.get("folder_maps", {}).get(str(root).casefold(), {})
    warnings = set()
    added = duplicates = 0
    nonempty = False

    def fail(error):
        raise error

    for base, dirs, files in os.walk(root, onerror=fail):
        parent = Path(base)
        nonempty |= bool(dirs or files)
        dirs[:] = sorted(d for d in dirs if not linked(parent / d))
        for name in sorted(files):
            path = parent / name
            if (
                path.suffix.lower() not in core.EXT
                or linked(path)
                or not path.is_file()
            ):
                continue
            if len(path.relative_to(root).parts) > 3:
                warnings.add("deep")
            if path in seen:
                duplicates += 1
                for row in seen[path]:
                    row.setdefault("web_root", str(root))
                continue
            group, parts = core.folder_tags(root, path)
            try:
                if linked(path.with_suffix(".txt")):
                    raise ValueError
                row = core.ingest(path, data["config"].get("kind", "角色"))
            except (ValueError, OSError, Image.DecompressionBombError):
                raise HTTPException(422, "invalid_image_or_caption") from None
            row.update(
                web_root=str(root),
                web_id=uuid4().hex,
                web_pending=True,
                outfit=mapping.get(group, group) if group else "",
                parts=parts,
            )
            data["items"].append(row)
            added += 1
    if not added and not duplicates:
        raise HTTPException(
            422, "no_supported_images" if nonempty else "empty_directory"
        )
    data["last_root"] = str(root)
    return {"added": added, "duplicates": duplicates, "warnings": sorted(warnings)}


def project_routes(root, models, tasks, training):
    router = APIRouter(prefix="/api/projects")
    catalog = Catalog(root)

    def profiles(data):
        cfg = data["config"]
        meta = cfg.get("workflow", {}).get("workbench", {})
        legacy = {v: k for k, v in MossAdapter.kinds.items()}
        try:
            task = tasks[legacy.get(cfg.get("kind", "角色")) or meta["task_type"]]
            model = models[meta.get("base_model", "moss")]
        except KeyError:
            raise HTTPException(422, "unknown_profile") from None
        return task, model

    def preset(task, model):
        if model.adapter is None:
            return {}
        values = model.adapter.preset(task, 1)
        return {key: values[key] for key in model.adapter.defaults() if key in values}

    def configure(data, task_id, model_id):
        try:
            task, model = tasks[task_id], models[model_id]
        except KeyError:
            raise HTTPException(422, "unknown_profile") from None
        defaults = preset(task, model)
        cfg = data["config"]
        # Tk persists workflow verbatim but rebuilds the project envelope on load.
        meta = cfg.setdefault("workflow", {}).setdefault("workbench", {})
        previous = meta.get("defaults", {})
        meta.update(defaults=defaults, task_type=task_id, base_model=model_id)
        for key, value in defaults.items():
            if key not in cfg or (
                key in previous
                and cfg[key] == previous[key]
                and key not in {"name", "trigger"}
            ):
                cfg[key] = value
        cfg["kind"] = MossAdapter.kinds.get(task.id, task.name)

    def view(file, raw, data):
        pid = project_id(catalog.root, file.parent)
        cfg = data["config"]
        task, model = profiles(data)
        public = preset(task, model)
        meta = cfg.get("workflow", {}).get("workbench", {})
        snapshot = meta.get("defaults", {}) if meta.get("task_type") == task.id else {}
        return Project(
            id=pid,
            directory=str(file.parent),
            version=version(file, raw),
            name=cfg.get("name") or file.parent.name,
            trigger=cfg.get("trigger", ""),
            task_type=task.id,
            base_model=model.id,
            defaults={k: snapshot.get(k, v) for k, v in public.items()},
            last_root=data.get("last_root", ""),
            items=list(assets(data, task, pid)),
        )

    def commit(file, data, previous=None):
        index_rows(data, project_id(catalog.root, file.parent))
        raw = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode()
        if raw != previous:
            # An edit followed by undo must not make a stale window current again.
            data["web_revision"] = uuid4().hex
            raw = json.dumps(
                data, ensure_ascii=False, indent=2, allow_nan=False
            ).encode()
        result = view(file, raw, data)
        result.model_dump_json()
        if raw != previous:
            save(file, raw, previous)
        return result

    @router.get("")
    def projects() -> dict[str, list[dict[str, str]]]:
        entries = []
        for pid, folder in catalog.folders().items():
            file = folder / "project.json"
            if linked(file):
                continue
            cfg = json.loads(file.read_text(encoding="utf-8-sig")).get("config", {})
            entries.append({"id": pid, "name": cfg.get("name") or folder.name})
        return {"items": entries}

    @router.post("")
    def create(body: Create) -> Project:
        folder = directory(body.directory)
        data = {
            "config": {
                "name": body.name,
                "trigger": body.trigger,
                "role_mode": binding.ROLES[0],
                "garment_mode": binding.GARMENTS[0],
            },
            "items": [],
            "auto": True,
            "folder_maps": {},
            "last_root": "",
        }
        configure(data, body.task_type, body.base_model)
        file = folder / "project.json"
        with catalog.writer() as db:
            folder.mkdir(parents=True, exist_ok=True)
            db.execute("INSERT OR REPLACE INTO recent VALUES (?)", (str(folder),))
            return commit(file, data)

    @router.post("/open")
    def open_project(body: Directory) -> Project:
        folder = directory(body.directory)
        file = folder / "project.json"
        with catalog.writer() as db:
            result = view(file, *read(file))
            db.execute("INSERT OR REPLACE INTO recent VALUES (?)", (str(folder),))
            return result

    @router.get("/{pid}/diagnostics")
    def diagnostics(pid: str):
        from lora_studio.web.diagnostics import diagnose

        file = catalog.file(pid)
        raw, data = read(file)
        project = view(file, raw, data)
        task, _ = profiles(data)
        grouped = bool({"skin", "outfit"}.intersection(task.triggers))
        return diagnose(project, data, index_rows(data, pid), grouped)

    @router.get("/{pid}")
    def get(pid: str) -> Project:
        file = catalog.file(pid)
        return view(file, *read(file))

    def current(pid, expected):
        file = catalog.file(pid)
        raw, data = read(file)
        if version(file, raw) != expected:
            raise HTTPException(409, "stale_version")
        return file, raw, data

    @router.patch("/{pid}")
    def patch(pid: str, body: Patch) -> Project:
        with catalog.writer():
            file, raw, data = current(pid, body.version)
            rows = index_rows(data, pid)
            if body.comparison is not None:
                check_comparison(pid, body, rows, data["config"])
            for key in ("name", "trigger"):
                value = getattr(body, key)
                if value is not None:
                    data["config"][key] = value
            if body.task_type or body.base_model:
                task, model = profiles(data)
                configure(data, body.task_type or task.id, body.base_model or model.id)
            if body.groups:
                edit_groups(rows.values(), data, pid, body.groups)
            for edit in body.items:
                if edit.id not in rows:
                    raise HTTPException(404, "item_not_found")
                edit_row(rows[edit.id], edit)
            return commit(file, data, raw)

    @router.post("/{pid}/import")
    def import_images(pid: str, body: Import) -> Report:
        file, raw, data = current(pid, body.version)
        profiles(data)
        report = scan(data, directory(body.directory))
        with catalog.writer():
            current(pid, body.version)
            return Report(project=commit(file, data, raw), **report)

    @router.get("/{pid}/items/{aid}/thumbnail")
    def thumbnail(pid: str, aid: str, source_version: str | None = None):
        _, data = read(catalog.file(pid))
        row = index_rows(data, pid).get(aid)
        if row is None or Path(row["path"]).suffix.lower() not in core.EXT:
            raise HTTPException(404, "item_not_found")
        try:
            image, _ = preview_source(row, source_version)
            return crops.response(core.item_region(row, image), thumb=True)
        except (ValueError, OSError, Image.DecompressionBombError):
            raise HTTPException(404, "thumbnail_unavailable") from None

    def source_data(pid, sid):
        file = catalog.file(pid)
        raw, data = read(file)
        group = crops.source_rows(index_rows(data, pid), pid, sid)
        return group, version(file, raw), data["config"]

    @router.get("/{pid}/sources/{sid}")
    def framing(pid: str, sid: str) -> crops.Frame:
        group, rev, cfg = source_data(pid, sid)
        image, token = crops.load_image(next(iter(group.values())))
        return crops.frame(group, sid, rev, image.size, token, cfg)

    @router.get("/{pid}/sources/{sid}/image")
    def original(pid: str, sid: str, source_version: str):
        group, _, _ = source_data(pid, sid)
        image, _ = crops.load_image(next(iter(group.values())), source_version)
        return crops.response(image)

    @router.get("/{pid}/sources/{sid}/thumbnail")
    def source_thumb(pid: str, sid: str, source_version: str | None = None):
        group, _, _ = source_data(pid, sid)
        image, _ = preview_source(next(iter(group.values())), source_version)
        return crops.response(image, thumb=True)

    @router.put("/{pid}/sources/{sid}/crops")
    def save_frame(pid: str, sid: str, body: crops.Replace) -> SavedFrame:
        with catalog.writer():
            file, raw, data = current(pid, body.version)
            rows = index_rows(data, pid)
            group = crops.source_rows(rows, pid, sid)
            image, token = crops.load_image(
                next(iter(group.values())), body.source_version
            )
            crops.replace(data, rows, group, body, image.size)
            updated = crops.source_rows(index_rows(data, pid), pid, sid)
            frame = crops.frame(
                updated, sid, body.version, image.size, token, data["config"]
            )
            project = commit(file, data, raw)
            frame.version = project.version
            return SavedFrame(project=project, frame=frame)

    @router.get("/{pid}/crops/{crop_id}/image")
    def preview(pid: str, crop_id: str, crop_version: str, target: crops.Target):
        _, data = read(catalog.file(pid))
        image = crops.sample(
            index_rows(data, pid), data["config"], crop_id, crop_version, target
        )
        return crops.response(image)

    from lora_studio.web.web_training import training_routes
    router.include_router(training_routes(catalog, read, view, index_rows, profiles, training))
    router.include_router(label_routes(catalog, read, view, index_rows, profiles, commit))
    return router
