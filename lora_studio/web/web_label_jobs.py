"""One durable batch per project. No network I/O inside the project writer."""

import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, Thread
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from PIL import Image

from lora_studio.core import flow_terms
from lora_studio.core import studio_core as core
from lora_studio.web import web_crops as crops
from lora_studio.web.web_labels import (
    BatchSave, Cancel, Edit, Labels, Plan, Preview, Probe, Save, Start,
)
from lora_studio.web.web_vision import VisionError, generate


def lease(catalog, pid):
    # Process death releases SQLite's reserved lock, including on Windows.
    db = sqlite3.connect(
        catalog.root / f".labels-{pid}.sqlite", timeout=0, check_same_thread=False
    )
    try:
        db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        db.close()
        if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
            return None
        raise
    return db


def reconcile(catalog, labels):
    job = labels.job
    if not job or job["status"] not in ("running", "stopping"):
        return
    lock = lease(catalog, labels.project.id)
    if lock is not None:
        lock.close()
        job["status"] = "interrupted"
        for entry in job["entries"]:
            if entry["status"] == "queued":
                entry["status"] = "cancelled"
            elif entry["status"] == "running":
                entry["status"] = "unknown"


def fingerprint(labels, target):
    cid = target["crop_id"]
    slot = target["slot"]
    if cid not in labels.samples:
        return None
    asset, crop = labels.samples[cid]
    row = labels.rows[asset.id]
    gid = labels.group(cid)
    if slot == "terms":
        if cid not in labels.settings.groups[gid].refs:
            return None
        previous = None
    else:
        if gid in labels.blocked:
            return None
        previous = (
            row.get(core.CAP_FIELDS[slot], ""),
            row.get("web_label_versions", {}).get(slot),
        )
    return (
        asset.id,
        crop.crop_version,
        gid,
        asset.prefix,
        previous,
        labels.meta.get("binding"),
        labels.meta.get("endpoint"),
        labels.messages(cid, slot),
    )


class Batch:
    def __init__(self, labels, targets, transaction, lock, recovering):
        self.stopped = Event()
        self.lock = lock
        self.transaction = transaction
        self.targets = targets
        self.endpoint = labels.endpoint
        self.expected = [fingerprint(labels, t) for t in targets]
        self.id = uuid4().hex
        # Recovery actions can be performed in either order. Keep outstanding
        # slots separate from this batch's progress denominator.
        remaining = labels.recovery() if recovering else []
        selected = {(t["crop_id"], t["slot"]) for t in targets}
        labels.meta["pending"] = [
            e for e in remaining if (e["crop_id"], e["slot"]) not in selected
        ]
        entries = []
        for t in targets:
            entries.append(
                {k: v for k, v in t.items() if k != "messages"}
                | {"status": "queued", "error": ""}
            )
            if t["overwrite"]:
                row = labels.rows[labels.samples[t["crop_id"]][0].id]
                labels.meta.setdefault("backups", []).append(
                    {
                        "job_id": self.id,
                        "crop_id": t["crop_id"],
                        "crop_version": t["crop_version"],
                        "slot": t["slot"],
                        "text": row[core.CAP_FIELDS[t["slot"]]],
                    }
                )
        labels.meta["job"] = labels.job = {
            "id": self.id,
            "status": "running",
            "entries": entries,
        }

    def update(self, i, action):
        def apply(labels):
            job = labels.job
            if not job or job["id"] != self.id:
                return
            entry = job["entries"][i]
            if entry["status"] == "cancelled":
                self.stopped.set()
                return
            if entry["status"] == "queued" and job["status"] == "stopping":
                entry["status"] = "cancelled"
            elif fingerprint(labels, self.targets[i]) != self.expected[i]:
                entry.update(status="stale", error="stale_crop")
            else:
                return action(labels, entry)

        return self.transaction(apply, self.targets[i]["crop_id"])

    def process(self, i):
        if self.stopped.is_set():
            return
        target = self.targets[i]
        cid = target["crop_id"]
        slot = target["slot"]

        def prepare(labels, entry):
            try:
                image = crops.sample(
                    labels.rows,
                    labels.cfg,
                    cid,
                    target["crop_version"],
                    "blip" if self.endpoint.backend == "blip" else "vision",
                )
            except HTTPException:
                entry.update(status="stale", error="stale_crop")
                return
            entry["status"] = "running"
            return image

        image = self.update(i, prepare)
        if image is None:
            return
        try:
            result = generate(self.endpoint, image, target["messages"])
            if slot == "terms":
                result = flow_terms.counted(flow_terms.parse_terms(result))
        except (VisionError, ValueError) as exc:
            error = str(exc) if isinstance(exc, VisionError) else "invalid_response"
            self.update(
                i, lambda labels, entry: entry.update(status="failed", error=error)
            )
            return

        def accept(labels, entry):
            if slot == "terms":
                labels.meta.setdefault("found", {})[cid] = {
                    "group": target["group"],
                    "version": target["crop_version"],
                    "terms": result,
                }
            else:
                row = labels.rows[labels.samples[cid][0].id]
                field = core.CAP_FIELDS[slot]
                trial = row.copy()
                trial[field] = result
                labels.rows[labels.samples[cid][0].id] = trial
                review = labels.review(cid)
                if (
                    not result.strip()
                    or slot in review["errors"]
                    or (
                        "duplicate" in review["errors"].values()
                        and labels.settings.mode == "混合"
                    )
                ):
                    entry.update(status="failed", error="invalid_caption")
                    return
                labels.edit(
                    Edit(
                        crop_id=cid,
                        crop_version=target["crop_version"],
                        texts={slot: result},
                    ),
                    True,
                )
                row.update(trial)
            entry["status"] = "success"

        self.update(i, accept)

    def run(self):
        def finish(labels):
            if labels.job and labels.job["id"] == self.id:
                labels.job["status"] = (
                    "cancelled" if labels.job["status"] == "stopping" else "done"
                )

        try:
            workers = (
                1 if self.endpoint.backend == "blip" else self.endpoint.concurrency
            )
            # Bound outstanding work. Stop assigning slots on cancellation or storage failure.
            pending = iter(range(len(self.targets)))
            guard = Lock()

            def worker():
                while not self.stopped.is_set():
                    with guard:
                        i = next(pending, None)
                    if i is None:
                        return
                    try:
                        self.process(i)
                    except Exception:
                        self.stopped.set()
                        raise

            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(worker) for _ in range(workers)]
                for future in futures:
                    future.result()
            self.transaction(finish)
        except (
            HTTPException,
            OSError,
            sqlite3.Error,
            ValueError,
            KeyError,
            TypeError,
            RuntimeError,
        ) as exc:
            self.stopped.set()
            logging.getLogger(__name__).error(
                "Label job %s interrupted (%s)", self.id, type(exc).__name__
            )
            # Leave the journal intact. Once the lease closes readers can distinguish
            # unknown in-flight requests from slots that never left the queue.
            return
        finally:
            self.lock.close()


def label_routes(catalog, read, view, index_rows, profiles, commit):
    router = APIRouter(prefix="/{pid}/labels")
    keys = {}
    plans = {}
    plans_lock = Lock()

    def load(pid, expected=None, refresh=None):
        file = catalog.file(pid)
        raw, data = read(file)
        project = view(file, raw, data)
        if expected is not None and project.version != expected:
            raise HTTPException(409, "stale_version")
        task, _ = profiles(data)
        labels = Labels(
            project,
            data,
            index_rows(data, pid),
            bool({"skin", "outfit"}.intersection(task.triggers)),
            keys,
            refresh,
        )
        reconcile(catalog, labels)

        def persist():
            labels.project = commit(file, data, raw)

        return labels, persist

    @router.get("")
    def get(pid: str):
        labels, _ = load(pid)
        return labels.state()

    @router.post("/test")
    def test(pid: str, body: Probe):
        labels, _ = load(pid, body.version)
        ep = body.endpoint.resolve(labels.endpoint)
        try:
            generate(
                ep,
                Image.new("RGB", (64, 64), "blue"),
                [{"role": "user", "content": "Name the visible color."}],
            )
            return {"ok": True, "error": ""}
        except VisionError as exc:
            return {"ok": False, "error": str(exc)}

    @router.post("/preview")
    def preview(pid: str, body: Preview):
        labels, _ = load(pid, body.version)
        labels.apply(body, False)
        return {
            "state": labels.state(),
            "messages": labels.messages(body.crop_id, body.slot)
            if body.crop_id
            else [],
        }

    @router.post("/save")
    def save(pid: str, body: Save | BatchSave):
        with catalog.writer():
            if isinstance(body, BatchSave):
                labels, persist = load(
                    pid, body.version, refresh={edit.crop_id for edit in body.edits}
                )
                for edit in body.edits:
                    labels.edit(edit, saving=True)
                persist()
                return labels.state()

            labels, persist = load(
                pid, body.version, refresh=body.edit.crop_id if body.edit else None
            )
            labels.apply(body, True)
            if body.endpoint:
                ep = body.endpoint.resolve(labels.endpoint)
                labels.meta.update(endpoint=ep.model_dump(), binding=uuid4().hex)
                labels.endpoint = ep
            persist()
            if body.endpoint:
                keys[pid] = (labels.meta["binding"], ep.base_url, ep.api_key)
            return labels.state()

    @router.post("/plan")
    def plan(pid: str, body: Plan):
        labels, _ = load(pid, body.version, refresh="*")
        targets = labels.targets(body)
        token = uuid4().hex
        with plans_lock:
            if len(plans) >= 128:
                plans.pop(next(iter(plans)), None)
            plans[token] = (pid, body, targets, labels.meta.get("binding"))
        return {"token": token, "targets": targets}

    @router.post("/start")
    def start(pid: str, body: Start):
        with catalog.writer():
            labels, persist = load(pid, body.version, refresh="*")
            if labels.job and labels.job["status"] in ("running", "stopping"):
                raise HTTPException(409, "job_active")
            with plans_lock:
                record = plans.pop(body.token, None)
            if (
                not record
                or record[0] != pid
                or record[1].version != body.version
                or record[3] != labels.meta.get("binding")
            ):
                raise HTTPException(409, "stale_plan")
            targets = labels.targets(record[1])
            if targets != record[2]:
                raise HTTPException(409, "stale_plan")
            if not targets:
                raise HTTPException(422, "empty_plan")

            def transaction(action, refresh=None):
                with catalog.writer():
                    current, write = load(pid, refresh=refresh)
                    result = action(current)
                    write()
                    return result

            lock = lease(catalog, pid)
            if lock is None:
                raise HTTPException(409, "job_active")
            try:
                batch = Batch(
                    labels,
                    targets,
                    transaction,
                    lock,
                    record[1].scope in ("retry", "resume"),
                )
                persist()
                response = labels.state()
                Thread(target=batch.run, daemon=True).start()
            except Exception:
                lock.close()
                raise
            return response

    @router.post("/cancel")
    def cancel(pid: str, body: Cancel):
        with catalog.writer():
            labels, persist = load(pid)
            if not labels.job or labels.job["id"] != body.job_id:
                raise HTTPException(409, "stale_plan")
            if labels.job["status"] == "running":
                labels.job["status"] = "stopping"
                for entry in labels.job["entries"]:
                    if entry["status"] == "queued":
                        entry["status"] = "cancelled"
                persist()
            return labels.state()

    return router
