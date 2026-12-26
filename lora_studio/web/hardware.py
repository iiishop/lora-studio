"""Local resource snapshots and conservative planning estimates (MiB)."""

import csv
import math
import os
import platform
import re
import shutil
import subprocess
from pathlib import PureWindowsPath

from fastapi import APIRouter, HTTPException

from lora_studio.web.web_labels import Input


class Assessment(Input):
    model_id: str
    params: dict[str, str | int | float | bool]
    project_id: str | None = None


def smi(*args):
    try:
        return subprocess.check_output(
            ["nvidia-smi", *args],
            text=True,
            errors="replace",
            timeout=2,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ""


def query(option, fields):
    result = smi(
        "--id=0", f"--query-{option}={fields}", "--format=csv,noheader,nounits"
    )
    return csv.reader(result.splitlines(), skipinitialspace=True)


def gpu():
    try:
        name, driver, total, used, free = next(
            query("gpu", "name,driver_version,memory.total,memory.used,memory.free")
        )
        total, used, free = map(int, (total, used, free))
        if not total or not 0 <= free <= total or not 0 <= used <= total:
            return None
    except (StopIteration, ValueError, csv.Error):
        return None
    version = re.search(
        r"CUDA (?:UMD )?version\s*:\s*([\d.]+)", smi("--version"), re.IGNORECASE
    )
    processes = []
    try:
        for row in query("compute-apps", "process_name,used_gpu_memory"):
            if len(row) != 2:
                continue
            path, amount = row
            label = PureWindowsPath(path).name
            if "comfyui" in path.casefold():
                label = "ComfyUI"
            processes.append(
                {"name": label, "used_mib": int(amount) if amount.isdecimal() else None}
            )
    except (ValueError, csv.Error):
        pass
    processes.sort(key=lambda p: p["used_mib"] or 0, reverse=True)
    return {
        "name": name,
        "driver": driver,
        "cuda": version[1] if version else None,
        "total_mib": total,
        "used_mib": used,
        "free_mib": free,
        "processes": processes,
    }


def planning_probe():
    """Bound nvidia-smi work during progress polling. Real starts always probe afresh."""
    from collections import deque
    from threading import Lock
    from time import monotonic

    samples = deque(maxlen=3)
    lock = Lock()

    def read():
        with lock:
            now = monotonic()
            if samples and now - samples[-1][0] < 2:
                return samples[-1][1]
            device = gpu()
            if not device:
                samples.clear()
                samples.append((monotonic(), None, 0))
                return None
            if samples:
                stamp, last, _ = samples[-1]
                if (
                    now - stamp > 10
                    or not last
                    or any(
                        last[k] != device[k] for k in ("name", "total_mib", "driver")
                    )
                ):
                    samples.clear()
            snapshot = device.copy()
            samples.append((monotonic(), snapshot, device["free_mib"]))
            snapshot["free_mib"] = min(s[2] for s in samples)
            return snapshot

    return read


def simulated(key):
    if key == "none":
        return None
    busy = key == "busy12"
    total = 1024 * (12 if busy else int(key))
    used = 6144 if busy else 256
    return {
        "name": f"模拟 GPU {total // 1024} GB",
        "driver": "模拟",
        "cuda": None,
        "total_mib": total,
        "used_mib": used,
        "free_mib": total - used,
        "processes": [{"name": "ComfyUI", "used_mib": used}] if busy else [],
    }


def ram():
    try:
        if os.name == "nt":
            import ctypes

            # MEMORYSTATUSEX starts with two DWORDs followed by seven DWORDLONGs.
            status = (ctypes.c_uint64 * 8)()
            status[0] = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status[1] // 2**20
        else:
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2**20
    except (AttributeError, ValueError, OSError):
        return None


def disk(path):
    try:
        return (
            shutil.disk_usage(next(p for p in (path, *path.parents) if p.exists())).free
            // 2**20
        )
    except (StopIteration, OSError):
        return None


def missing(model, params):
    trainer = getattr(model.adapter, "training", None)
    if not trainer:
        return ["训练适配器"]
    defaults = model.adapter.defaults()
    for field in trainer.fields():
        if field.get("options"):
            defaults.setdefault(field["key"], field["options"][0])
    defaults.setdefault("base", "")
    files = trainer.dependencies(defaults | params)
    return [title for title, path in files.items() if not path or not path.is_file()]


def estimate(model, p):
    # Baseline at 512px, batch 1, rank 32, 20 swapped blocks, cached bf16.
    pixels = (p.get("res", 512) / 512) ** 2 * p.get("batch", 1)
    cost = model.vram_mib + 1536 * (pixels - 1) + 16 * (p.get("rank", 32) - 32)
    cost += 96 * (20 - p.get("swap", 20))
    if p.get("optim") == "AdamW":
        cost += 512
    if p.get("mixed_precision") in ("no", "fp32"):
        cost *= 1.6
    if not p.get("cache_latents", True):
        cost += 1024
    return math.ceil(max(model.vram_mib * 0.5, cost))


def advise(model, params, device, free_disk):
    required = estimate(model, params)
    reasons = [f"{model.name} 预计需要 {required} MiB 显存（估算）"]
    level = "ok"
    patch = {}
    if not device:
        level = "error"
        reasons.append("未检测到可用 NVIDIA 显卡，请检查驱动或使用演练")
    else:
        free, total = device["free_mib"], device["total_mib"]
        if required > total:
            level = "error"
            reasons.append(f"总显存缺 {required - total} MiB，请降低配置或换用更大显存")
        elif free < required + 1024 or device["used_mib"] >= 5120:
            level = "warning"
            shortfall = required + 1024 - free
            if shortfall > device["used_mib"]:
                reasons.append(f"可用 {free} MiB，难以预留 1024 MiB，建议降低训练配置")
            elif shortfall > 0:
                reasons.append(
                    f"可用 {free} MiB，建议再释放 {shortfall} MiB 以保留余量"
                )
            else:
                reasons.append("显存占用较高")
        for proc in device["processes"]:
            if (proc["used_mib"] or 0) >= 1024 or (
                proc["used_mib"] is None and device["used_mib"] >= 5120
            ):
                reasons.append(f"请先释放 {proc['name']} 占用的显存")
                if level == "ok":
                    level = "warning"
        if level != "ok":
            caps = {"batch": 1, "rank": 16, "res": 512}
            for k, v in caps.items():
                if params.get(k, v) > v:
                    patch[k] = v
            if params.get("swap", 36) < 36:
                patch["swap"] = 36
    if free_disk is None:
        if level == "ok":
            level = "warning"
        reasons.append("无法检测可用磁盘空间，请检查输出目录")
    elif free_disk < 4096:
        level = "error"
        reasons.append(
            f"磁盘空间距最低预留 4096 MiB 还缺 {4096 - free_disk} MiB，请清理磁盘"
        )
    if level == "ok":
        reasons.append(
            f"显存余量充足，建议维持 {params.get('res', 512)} px · 批量 {params.get('batch', 1)} · Rank {params.get('rank', 32)}"
        )
    return {
        "level": level,
        "reasons": reasons,
        "patch": patch,
        "required_mib": required,
    }


def routes(catalog, models, read, mock):
    from lora_studio.web.models import memory_plan
    from lora_studio.web.web_training import fields, normalize

    router = APIRouter(prefix="/api/hardware")
    if mock not in (None, "none", "6", "8", "12", "busy12", "16", "24"):
        raise ValueError("unknown hardware profile")

    def context(pid):
        if pid is None:
            return catalog.root, {}
        file = catalog.file(pid)
        return file.parent, read(file)[1]["config"]

    def device():
        return simulated(mock) if mock else gpu()

    @router.get("/profile")
    def profile(project_id: str | None = None):
        path, cfg = context(project_id)
        mid = cfg.get("workflow", {}).get("workbench", {}).get("base_model")
        model = next(
            (m for m in models if m.id == mid or (not mid and m.adapter)), None
        )
        snapshot = device()
        return {
            "mock": bool(mock),
            "gpu": snapshot,
            "plans": {
                m.id: memory_plan(m, m.adapter.defaults(), snapshot)
                for m in models if fields(m)
            },
            "cpu_count": os.cpu_count(),
            "ram_mib": ram(),
            "disk_free_mib": disk(path),
            "python": platform.python_version(),
            "missing": missing(model, cfg) if model else ["训练适配器"],
        }

    @router.post("/assess")
    def assess(body: Assessment):
        path, _ = context(body.project_id)
        try:
            model = models[body.model_id]
        except KeyError:
            raise HTTPException(422, "unknown_profile") from None
        params = model.adapter.defaults() if model.adapter else {}
        # Optional what-if settings. The actual trainer retains its fixed
        # bf16/cache flags unless the adapter declares configurable fields.
        try:
            for field in [
                {
                    "key": "mixed_precision",
                    "type": "select",
                    "options": ["bf16", "fp16", "fp32", "no"],
                },
                {"key": "cache_latents", "type": "boolean"},
                *fields(model),
            ]:
                k = field["key"]
                if k in body.params:
                    params[k] = normalize(field, body.params[k])
        except (ValueError, TypeError, OverflowError):
            raise HTTPException(422, "invalid_params") from None
        result = advise(model, params, device(), disk(path))
        if model.adapter is None:
            result.update(level="error", patch={})
            result["reasons"].append("此模型尚无训练适配器")
        return result

    return router
