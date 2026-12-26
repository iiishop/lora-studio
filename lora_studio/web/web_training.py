"""Version-bound training plans. Only server-issued run and artifact IDs cross HTTP."""

import math
from pathlib import Path
from tempfile import TemporaryFile
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from lora_studio.core import flow_exam
from lora_studio.core import studio_core as core
from lora_studio.web import hardware
from lora_studio.web import web_crops as crops
from lora_studio.web.models import recommend
from lora_studio.web.web_labels import Input, Labels, slots
from lora_studio.web.web_runs import ACTIVE, log, now, restore


class Source(Input):
    run_id: str
    step: int


class Export(Input):
    version: str
    params: dict[str, str | int | float | bool]


class Plan(Export):
    dry_run: bool
    resume: Source | None = None


class Launch(Input):
    version: str
    token: str
    acknowledge: bool


class Stop(Input):
    run_id: str


def fields(model):
    training = getattr(model.adapter, "training", None)
    return training.fields() if training else []


def public(run):
    return {k: v for k, v in run.items() if not k.startswith("_")}


def normalize(field, value):
    kind = field["type"]
    if kind in ("integer", "number"):
        v = (int if kind == "integer" else float)(str(value))
        if not field["min"] <= v <= field["max"] or (
            "step" in field and v % field["step"]
        ):
            raise ValueError
        return v
    if kind == "boolean":
        if type(value) != bool:
            raise ValueError
    elif (
        not isinstance(value, str)
        or len(value) > 4096
        or "\0" in value
        or value not in field.get("options", [value])
    ):
        raise ValueError
    return value


def training_routes(catalog, read, view, index_rows, profiles, manager):
    manager.catalog = catalog
    router = APIRouter(prefix="/{pid}/training")

    planning_device = hardware.planning_probe()

    def load(pid, expected=None):
        file = catalog.file(pid)
        raw, data = read(file)
        project = view(file, raw, data)
        if expected is not None and project.version != expected:
            raise HTTPException(409, "stale_version")
        task, model = profiles(data)
        active = [a for a in project.items if not a.excluded]
        counts = dict(
            sources=len({a.source_id for a in active}),
            included=sum(bool(a.crop_id) for a in active),
            excluded=len(project.items) - len(active),
        )
        return project, data, task, model, counts

    def resolve(project, data, task, refresh=None):
        return Labels(
            project,
            data,
            index_rows(data, project.id),
            bool({"skin", "outfit"}.intersection(task.triggers)),
            {},
            refresh,
        )

    @router.get("")
    def snapshot(pid: str):
        project, data, task, model, counts = load(pid)
        history = manager.history(pid)
        params, recommended = {}, {}
        recommendation = None
        if fields(model):
            mock = manager.hardware_mock
            device = hardware.simulated(mock) if mock else planning_device()
            defaults, recommendation = recommend(
                model, task, len(resolve(project, data, task).samples), device
            )
            recommendation["mock"] = bool(mock)
            defaults["output"] = str(Path(project.directory) / "runs")
            recommended = {f["key"]: defaults[f["key"]] for f in fields(model)}
            params = recommended | {
                k: data["config"][k] for k in recommended if k in data["config"]
            }
            for field in fields(model):
                key = field["key"]
                try:
                    normalize(field, params[key])
                except (TypeError, ValueError, OverflowError):
                    params[key] = recommended[key]
            last = next(
                (
                    r
                    for r in history
                    if r["model_id"] == model.id and r["version"] == project.version
                ),
                None,
            )
            if last:
                params = recommended | {
                    k: v for k, v in last["params"].items() if k in recommended
                }
        for run in history:
            for cp in run["checkpoints"]:
                if cp["resumable"] and not restore(run, cp["step"]):
                    cp.update(resumable=False, reason="断点已损坏或缺失")
        return dict(
            version=project.version,
            model_id=model.id,
            dry_run_available=manager.allow_dry_run,
            params=params,
            recommended=recommended,
            recommendation=recommendation,
            runs=list(map(public, history)),
            **counts,
        )

    def check(pid, body, rid, exporting=False):
        project, data, task, model, counts = load(pid, body.version)
        checks = []
        result = dict(
            version=project.version,
            token="",
            checks=checks,
            output_dir="",
            included=counts["included"],
            excluded=counts["excluded"],
            sample_count=0,
        )

        def add(key, message, level="error"):
            checks.append(dict(key=key, message=message, level=level))

        if not fields(model):
            add("model", "此模型尚无训练适配器")
            return result, None
        if body.dry_run and not exporting and not manager.allow_dry_run:
            add("dry_run", "本服务未启用演练")
        params = {}
        for field in fields(model):
            key = field["key"]
            try:
                params[key] = normalize(field, body.params.get(key))
            except (TypeError, ValueError, OverflowError):
                add(key, field["label"] + " 无效，请核对范围及格式")
        if body.params.keys() - params.keys() and not checks:
            add("params", "存在未声明参数")
        if checks:
            return result, None
        root = Path(params["output"])
        try:
            if (
                not root.is_absolute()
                or root.resolve() != root
                or not root.is_dir()
                and (root != Path(project.directory) / "runs" or root.is_symlink())
            ):
                raise ValueError
            folder = (
                root
                / ("export" if exporting else "dry_run" if body.dry_run else "train")
                / rid
            )
            if folder.exists() or folder.is_symlink() or folder.resolve() != folder:
                raise ValueError
            parent = next(p for p in folder.parents if p.exists())
            with TemporaryFile(dir=parent):
                pass
            result["output_dir"] = str(folder)
            add("output", str(folder), "ok")
        except (OSError, ValueError, RuntimeError):
            add("output", "请选择已存在、可写的绝对目录")
            return result, None
        cfg = data["config"]
        labels = resolve(project, data, task, "*")
        samples = labels.samples
        result["included"] = len(samples)
        invalid = sum(reason != "excluded" for reason in labels.skipped.values())
        if invalid or not samples:
            add("items", f"有效裁切 {len(samples)}，未就绪 {invalid}，请检查源图与选框")
        else:
            add(
                "items",
                f"{counts['sources']} 张源图 · 纳入 {len(samples)} · 排除 {counts['excluded']}",
                "ok",
            )
        if len(samples) < 10:
            add("items", "样本偏少，请确认实验规模", "warning")
        if any(labels.group(cid) in labels.blocked for cid in samples):
            add("conflict", "参与训练的分组有未解决的专属词冲突")
        original_cfg = cfg.copy()
        training = model.adapter.training
        if hasattr(training, "recipe"):
            cfg.update(preview=False, side=512, label_line=False)
            if not body.dry_run:
                add("model", "仅支持导出与演练，实训请使用独立训练环境")
        cfg.update(params)
        cfg.update(name="studio", weights="", resume="", trigger=project.trigger)
        cfg.setdefault("kind", model.adapter.preset(task, len(samples))["kind"])
        cfg.setdefault("base", "")
        cfg["workflow"].pop("web_labels", None)
        cfg["workflow"].pop("label_percent", None)
        cfg["workflow"]["exam"] = dict(enabled=True, seeds=[params["seed"]])
        items = []
        bad = 0
        for cid, (asset, crop) in samples.items():
            grouped = labels.grouped and not asset.shared
            item = dict(
                labels.rows[asset.id],
                outfit=asset.word if grouped else "",
                parts=asset.parts if grouped else [],
                training_item=asset.id,
                training_crop=cid,
                training_version=crop.crop_version,
            )
            items.append(item)
            try:
                lines = core.training_lines(item, cfg)
                stamps = item.get("web_label_versions", {})
                issues = labels.review(cid)["errors"]
                if (
                    any(
                        slot in issues
                        or slot in stamps
                        and stamps[slot][0] != crop.crop_version
                        for slot in slots(cfg["caption_mode"])
                    )
                    or not lines
                ):
                    raise ValueError
            except ValueError:
                bad += 1
        if bad:
            add("caption_mode", f"{bad} 个选区缺少有效标注或裁切已变更，请返回审阅")
        if hasattr(training, "plan") and exporting:
            result["preview"] = training.plan(folder, cfg)
        if exporting:
            for name, path in training.dependencies(cfg).items():
                if not path or not path.is_file():
                    add("dependency", f"外部训练前请配置 {name}", "warning")
        elif body.dry_run:
            for name in ["GPU", *training.dependencies(cfg)]:
                add("dry_run", f"演练未检查{name}", "skipped")
        else:
            for title, path in training.dependencies(cfg).items():
                if not path or not path.is_file():
                    add("base", f"缺少{title}，请配置 {path or '模型目录并重启工作台'}")
            advice = hardware.advise(
                model, params, hardware.gpu(), hardware.disk(parent)
            )
            add("gpu", " · ".join(advice["reasons"]), advice["level"])
        offset = 0
        history = manager.history(pid)
        if any(r["status"] in ACTIVE for r in history):
            add("run", "项目有活跃训练")
        if body.resume:
            src = next((r for r in history if r["run_id"] == body.resume.run_id), None)
            offset = body.resume.step
            if (
                not src
                or src["dry_run"] != body.dry_run
                or src["version"] != project.version
                or src["model_id"] != model.id
                or params["steps"] <= offset
                or any(
                    src["params"].get(k) != v
                    for k, v in params.items()
                    if k not in ("steps", "output")
                )
                or not (state := restore(src, offset))
            ):
                add("resume", "断点缺失、损坏、模式或数据配置不符，或目标未超过断点")
            elif not body.dry_run:
                cfg["resume"] = str(state)
        if offset < cfg["steps"]:
            cfg["steps"] -= offset
        if not any(c["level"] == "error" for c in checks):
            try:
                core.validate(cfg, dry_run=body.dry_run)
            except ValueError:
                add("params", "项目训练设置有误，请检查模型及词库")
        questions = []
        if cfg["preview"] and items:
            try:
                questions = flow_exam.questions(items, cfg)
                result["sample_count"] = len(questions) * math.ceil(
                    cfg["steps"] / cfg["every"]
                )
            except ValueError:
                add("preview", "请检查触发词及固定题目")
        if (
            math.ceil(cfg["steps"] / cfg["every"]) > 500
            or result["sample_count"] > 5000
        ):
            add("every", "保存点或样张较多，请确认时间及剩余空间", "warning")
        if any(c["level"] == "error" for c in checks):
            return result, None

        def render(item):
            aid = item["training_item"]
            return crops.sample(
                {aid: item},
                original_cfg,
                item["training_crop"],
                item["training_version"],
                "train",
                output_res=params["res"],
            )

        if exporting:
            return result, lambda: training.export(folder, items, cfg, render, None)

        def prepare(stop):
            if body.resume and not restore(src, offset):
                raise ValueError("Invalid checkpoint")
            return training.prepare(
                folder,
                items,
                cfg,
                render,
                stop,
                body.dry_run,
                state if body.resume else None,
            )

        run = dict(
            run_id=rid,
            version=project.version,
            model_id=model.id,
            dry_run=body.dry_run,
            status="running",
            stage="导出数据集",
            step=offset,
            total=params["steps"],
            loss=None,
            created_at=now(),
            updated_at=now(),
            params=params,
            output_dir=str(folder),
            resume=body.resume.model_dump() if body.resume else None,
            logs=[],
            log_count=0,
            checkpoints=[],
            message="",
            _states={},
            _samples={},
            _crops=[it["training_version"] for it in items],
        )
        if body.resume and src["_crops"] != run["_crops"]:
            add("resume", "源图或选框已变化")
            return result, None
        log(
            run,
            ("演练 · 不生成真实权重" if body.dry_run else "真实训练") + " · 导出数据集",
        )
        return result, (run, prepare, questions)

    @router.post("/preview")
    def preview(pid: str, body: Export):
        result, _ = check(
            pid, Plan(**body.model_dump(), dry_run=True), uuid4().hex, True
        )
        return result

    @router.post("/export")
    def export(pid: str, body: Export):
        with catalog.writer():
            result, write = check(
                pid, Plan(**body.model_dump(), dry_run=True), uuid4().hex, True
            )
            result["exported"] = False
            if write:
                try:
                    result["commands"] = write()
                    result["exported"] = True
                except (OSError, ValueError):
                    result["checks"].append(
                        dict(
                            key="output",
                            level="error",
                            message="导出未完成，请检查目录空间与源图，清理本次输出目录后重试",
                        )
                    )
            return result

    @router.post("/preflight")
    def preflight(pid: str, body: Plan):
        rid = uuid4().hex
        result, prepared = check(pid, body, rid)
        if prepared:
            token = uuid4().hex
            result["token"] = token
            with manager.guard:
                if len(manager.tickets) >= 128:
                    manager.tickets.pop(next(iter(manager.tickets)))
                manager.tickets[token] = (
                    pid,
                    body,
                    rid,
                    prepared[0]["_crops"],
                    result["output_dir"],
                )
        return result

    def launch(pid, body, resume):
        with catalog.writer():
            with manager.guard:
                ticket = manager.tickets.get(body.token)
            if (
                not ticket
                or ticket[0] != pid
                or ticket[1].version != body.version
                or bool(ticket[1].resume) != resume
            ):
                raise HTTPException(409, "stale_preflight")
            _, plan, rid, versions, output = ticket
            result, prepared = check(pid, plan, rid)
            if (
                not prepared
                or prepared[0]["_crops"] != versions
                or result["output_dir"] != output
            ):
                raise HTTPException(409, "stale_preflight")
            if not body.acknowledge and any(
                c["level"] == "warning" for c in result["checks"]
            ):
                raise HTTPException(409, "warning_confirmation_required")
            manager.start(pid, *prepared)
            with manager.guard:
                manager.tickets.clear()
            return public(manager.history(pid)[0])

    @router.post("/start")
    def start(pid: str, body: Launch):
        return launch(pid, body, False)

    @router.post("/resume")
    def resume(pid: str, body: Launch):
        return launch(pid, body, True)

    @router.post("/stop")
    def stop(pid: str, body: Stop):
        return public(manager.cancel(pid, body.run_id))

    @router.get("/{rid}/samples/{key}")
    def sample(pid: str, rid: str, key: str):
        catalog.file(pid)
        for run in manager.history(pid):
            if run["run_id"] == rid and key in run["_samples"]:
                file = Path(run["_samples"][key])
                if (
                    file.resolve() == file
                    and file.is_relative_to(run["output_dir"])
                    and file.is_file()
                ):
                    return FileResponse(
                        file,
                        media_type="image/png",
                        headers={"Cache-Control": "no-store"},
                    )
        raise HTTPException(404, "sample_unavailable")

    return router
