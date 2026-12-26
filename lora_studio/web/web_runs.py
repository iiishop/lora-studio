"""Run journal, process ownership and verified artifacts for the local workbench."""

import hashlib
import json
import math
import os
import re
import signal
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from queue import Empty, Queue
from threading import Event, RLock, Thread
from time import monotonic
from urllib.parse import quote
from zipfile import ZipFile

from fastapi import HTTPException
from PIL import Image

from lora_studio.core import studio_core as core
from lora_studio.web.web_label_jobs import lease

ACTIVE = {"running", "stopping"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def log(run, message):
    run["log_count"] += 1
    run["logs"] = (run["logs"] + [now() + " " + message])[-200:]


def progress(run, line):
    offset = (run["resume"] or {}).get("step", 0)
    match = re.search(r"^\s*steps:.*?(\d+)\s*/\s*(\d+)", line)
    if (
        match
        and int(match[2]) == run["total"] - offset
        and int(match[1]) <= int(match[2])
    ):
        run["step"] = max(run["step"], offset + int(match[1]))
        run["stage"] = "保存与采样" if run["step"] == run["total"] else "训练"
    loss = re.search(r"(?:avr_|avg_)?loss[=: ]+([0-9.eE+-]+)", line, re.I)
    if loss:
        try:
            value = float(loss[1])
            if math.isfinite(value):
                run["loss"] = value
        except ValueError:
            pass
    # Do not persist untrusted raw trainer output (prompts, paths or environment).
    if match or loss:
        log(run, f"[trainer] {run['step']}/{run['total']} Loss {run['loss']}")
    elif line.strip():
        for phrase, text in (
            ("saving checkpoint", "正在保存权重"),
            ("generating sample images", "生成样张"),
            ("denoising steps", "生成样张"),
            ("loading", "加载资源"),
            ("caching", "缓存输入"),
            ("out of memory", "显存不足"),
            ("error", "训练器错误"),
            ("warning", "训练器警告"),
        ):
            if phrase in line.lower():
                if text in ("正在保存权重", "生成样张"):
                    run["stage"] = "保存与采样"
                log(run, "[trainer] " + text)
                break


def signature(path):
    if not path.is_file() or path.resolve() != path or not path.stat().st_size:
        raise ValueError
    st = path.stat()
    return cached_signature(path, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)


@lru_cache(maxsize=1024)
def cached_signature(path, *identity):
    if path.name in ("optimizer.bin", "scheduler.bin"):
        with ZipFile(path) as archive:
            if (
                not any(n.endswith("/data.pkl") for n in archive.namelist())
                or archive.testzip()
            ):
                raise ValueError
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checkpoint_digest(run, path, step):
    if path.parent != Path(run["output_dir"]) or path.resolve() != path:
        raise ValueError
    if run["dry_run"]:
        if json.loads(path.read_bytes()) != {"run": run["run_id"], "step": step}:
            raise ValueError
        return signature(path)
    info = core.state_info(path)
    if info["step"] != step or any(
        info[k] != run["params"][k] for k in ("base", "rank", "alpha")
    ):
        raise ValueError
    from safetensors import safe_open

    with safe_open(str(path / "model.safetensors"), framework="numpy") as f:
        if not f.keys():
            raise ValueError
    return {p.name: signature(p) for p in path.iterdir() if p.is_file()}


def restore(run, step):
    record = run["_states"].get(str(step))
    if record:
        path = Path(record["path"])
        try:
            if checkpoint_digest(run, path, step) == record["digest"]:
                return path
        except Exception:
            pass
    return None


def inspect_outputs(pid, run, questions, final):
    folder = Path(run["output_dir"])
    dry = run["dry_run"]
    offset = (run["resume"] or {}).get("step", 0)
    steps = {}

    def add(step):
        return steps.setdefault(
            step,
            dict(
                step=step,
                weight=False,
                resumable=False,
                reason="无可用断点",
                samples=[],
            ),
        )

    if not dry and (folder / "settings.json").is_file():
        for step, file, _ in core.version_files(folder):
            try:
                info = core.weight_info(file)
                if (
                    all(info[k] == run["params"][k] for k in info)
                    and file.resolve() == file
                ):
                    cp = add(run["total"] if file.stem == "studio" else step + offset)
                    cp.update(weight=True, reason="仅权重 · 无法恢复优化器")
            except (ValueError, OSError):
                continue
    for path in folder.glob("dry-*.json" if dry else "*-state"):
        try:
            step = (
                int(path.stem.split("-")[1]) if dry else core.state_info(path)["step"]
            )
            if not offset < step <= run["total"]:
                continue
            cp = add(step)
            record = run["_states"].get(str(step))
            if not record:
                record = dict(path=str(path), digest=checkpoint_digest(run, path, step))
                run["_states"][str(step)] = record
            if path == Path(record["path"]) and path.exists():
                cp.update(resumable=True, reason="")
        except Exception:
            continue
    for step, cp in sorted(steps.items()):
        for i, q in enumerate(questions):
            file = (
                folder / f"dry-{step}-{i}.png"
                if dry
                else core.sample_file(folder, "studio", step - offset, i)
            )
            if not file or not file.is_file() or file.resolve() != file:
                continue
            try:
                with Image.open(file) as im:
                    width, height = im.size
                    im.verify()
            except (OSError, ValueError, SyntaxError):
                continue
            key = f"{step}-{i}"
            run["_samples"][key] = str(file)
            params = run["params"]
            settings = json.dumps(
                {k: params.get(k) for k in ("base", "sample", "cfg", "negative")},
                ensure_ascii=False,
            )
            cp["samples"].append(
                dict(
                    subject_id=q["subject_id"],
                    subject=q["subject"],
                    question=q["question"],
                    prompt=q["prompt"],
                    seed=q["seed"],
                    width=width,
                    height=height,
                    settings=settings,
                    url=f"/api/projects/{quote(pid, safe='')}/training/{run['run_id']}/samples/{key}",
                )
            )
    run["checkpoints"] = [steps[k] for k in sorted(steps)]
    if steps:
        run["step"] = max(run["step"], max(steps))
    if final:
        for cp in run["checkpoints"]:
            if cp["resumable"] and not restore(run, cp["step"]):
                cp.update(resumable=False, reason="断点已损坏或缺失")


def terminate(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            timeout=15,
            check=True,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=10)


class Runs:
    def __init__(self, allow_dry_run):
        self.allow_dry_run = allow_dry_run
        self.guard = RLock()
        self.thread = None
        self.closing = False
        self.tickets = {}

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def shutdown(self):
        with self.guard:
            self.closing = True
            if self.busy():
                self.stop.set()
        if self.thread:
            self.thread.join()

    def db(self):
        db = sqlite3.connect(
            self.catalog.root / ".training.sqlite", isolation_level=None
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, pid TEXT, record TEXT)"
        )
        return db

    def save(self, pid, run):
        run["updated_at"] = now()
        with closing(self.db()) as db:
            db.execute(
                "INSERT INTO runs VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET record=excluded.record",
                (
                    run["run_id"],
                    pid,
                    json.dumps(run, ensure_ascii=False, allow_nan=False),
                ),
            )

    def history(self, pid):
        with closing(self.db()) as db:
            runs = [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT record FROM runs WHERE pid=? ORDER BY rowid DESC", (pid,)
                )
            ]
        for run in runs:
            if run["status"] in ACTIVE:
                lock = lease(self.catalog, "training")
                if lock:
                    with closing(lock), closing(self.db()) as db:
                        # Re-read under the lease. The worker may have finished between reads.
                        run.update(
                            json.loads(
                                db.execute(
                                    "SELECT record FROM runs WHERE id=?",
                                    (run["run_id"],),
                                ).fetchone()[0]
                            )
                        )
                        if run["status"] in ACTIVE:
                            run.update(
                                status="failed",
                                message="服务中断，请核对训练进程与产物",
                            )
                            self.save(pid, run)
        return runs

    def start(self, pid, run, prepare, questions):
        with self.guard:
            if self.busy() or self.closing:
                raise HTTPException(409, "training_active")
            lock = lease(self.catalog, "training")
            if not lock:
                raise HTTPException(409, "training_active")
            try:
                self.stop = Event()
                self.current = (pid, run["run_id"])
                self.save(pid, run)
                self.thread = Thread(
                    target=self.execute, args=(pid, run, prepare, questions, lock)
                )
                self.thread.start()
            except Exception:
                lock.close()
                raise

    def cancel(self, pid, rid):
        with self.guard:
            if not self.busy() or self.current != (pid, rid):
                raise HTTPException(409, "inactive_run")
            self.stop.set()
            current = self.history(pid)[0]
            if current["status"] in ACTIVE:
                current["status"] = "stopping"
            return current

    def execute(self, pid, run, prepare, questions, lock):
        process = None

        def update(stage=None):
            if stage and stage != run["stage"]:
                run["stage"] = stage
                log(run, "[studio] " + stage)
            if self.stop.is_set():
                run["status"] = "stopping"
            self.save(pid, run)

        try:
            cmd = prepare(self.stop)
            update("生成配置")
            if self.stop.is_set():
                raise InterruptedError
            update("启动进程")
            process = subprocess.Popen(
                cmd,
                cwd=core.ROOT if run["dry_run"] else core.SD,
                env=core.env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf8",
                errors="replace",
                start_new_session=os.name != "nt",
            )
            # Drain pipes independently while a single writer owns the journal.
            output = Queue()

            def consume():
                try:
                    with process.stdout as stream:
                        for line in stream:
                            output.put(line)
                finally:
                    output.put(None)

            reader = Thread(target=consume)
            reader.start()
            next_scan = 0
            eof = False
            while not eof or process.poll() is None:
                if self.stop.is_set() and process.poll() is None:
                    update()
                    terminate(process)
                try:
                    line = output.get(timeout=0.1)
                    if line is None:
                        eof = True
                    else:
                        progress(run, line)
                except Empty:
                    pass
                if monotonic() >= next_scan:
                    inspect_outputs(pid, run, questions, False)
                    update()
                    next_scan = monotonic() + (0.25 if run["dry_run"] else 5)
            reader.join()
            inspect_outputs(pid, run, questions, True)
            last = next(
                (c for c in run["checkpoints"] if c["step"] == run["total"]), None
            )
            if self.stop.is_set():
                raise InterruptedError
            if process.returncode:
                run.update(
                    status="failed", message=f"训练进程退出码 {process.returncode}"
                )
            elif not last or not last["resumable" if run["dry_run"] else "weight"]:
                run.update(status="unverified", message="产物待核对")
            else:
                run.update(
                    status="completed",
                    stage="完成",
                    message="完成"
                    if len(last["samples"]) == len(questions)
                    else "采样不完整，请检查输出",
                )
        except InterruptedError:
            run.update(status="stopped", message="已停止")
        except Exception as error:
            run.update(
                status="failed",
                message=f"{run['stage']}失败，请检查输入与输出目录 ({type(error).__name__})",
            )
        finally:
            try:
                if process is not None:
                    terminate(process)
                log(run, "[studio] " + run["message"])
                self.save(pid, run)
            finally:
                lock.close()
