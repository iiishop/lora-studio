"""Exercise training through loopback HTTP and the real crop/export path."""

from pathlib import Path
from time import monotonic, sleep

import requests
from PIL import Image

from test_web_labels import framed, post, state
from test_web_projects import change, create, ok, write
from web_studio import create_app, serve


def wait_for(url, ready):
    deadline = monotonic() + 15
    while monotonic() < deadline:
        run = state(url)["runs"][0]
        if ready(run):
            return run
        assert run["status"] in ("running", "stopping"), run
        sleep(0.05)
    raise AssertionError(run)


def errors(plan):
    return [c["key"] for c in plan["checks"] if c["level"] == "error"]


def test_gates(tmp_path):
    with serve(create_app(projects=tmp_path / "projects")) as host:
        api = host + "/api/projects"
        p = ok(create(api, tmp_path / "demo"))
        url = api + "/" + p["id"] + "/training"
        snap = state(url)
        assert not snap["dry_run_available"]
        payload = dict(version=p["version"], params=snap["params"], dry_run=True)
        assert "dry_run" in errors(ok(write(url, payload, "/preflight")))
        payload["dry_run"] = False
        assert "items" in errors(ok(write(url, payload, "/preflight")))
        p = ok(change(api, p, base_model="pony"))
        assert write(url, payload, "/preflight").status_code == 409
        assert state(url)["params"] == {}
        payload.update(version=p["version"], params={})
        assert "model" in errors(ok(write(url, payload, "/preflight")))


def test_export_stop_restart_resume(tmp_path):
    root = tmp_path / "projects"
    with serve(create_app(projects=root, allow_dry_run=True)) as host:
        labels, _, _, _, _ = framed(host + "/api/projects", tmp_path)
        url = labels.removesuffix("labels") + "training"
        snap = state(url)
        params = snap["params"] | dict(steps=40, every=10)
        payload = dict(version=snap["version"], params=params, dry_run=True)
        assert "caption_mode" in errors(ok(write(url, payload, "/preflight")))
        data = state(labels)
        for i, row in enumerate(data["rows"]):
            data = ok(
                post(
                    labels,
                    data,
                    "save",
                    edit=dict(
                        crop_id=row["crop_id"],
                        crop_version=row["crop_version"],
                        texts={"中": f"caption {i}"},
                    ),
                )
            )
        payload["version"] = data["project"]["version"]
        invalid = payload | {"params": params | {"rank": 0}}
        assert "rank" in errors(ok(write(url, invalid, "/preflight")))
        old = ok(write(url, payload, "/preflight"))
        project = ok(change(host + "/api/projects", data["project"], name="Renamed"))
        assert (
            write(
                url,
                dict(version=old["version"], token=old["token"], acknowledge=True),
                "/start",
            ).status_code
            == 409
        )
        payload["version"] = project["version"]
        plan = ok(write(url, payload, "/preflight"))
        assert not errors(plan), plan
        launch = dict(version=plan["version"], token=plan["token"], acknowledge=False)
        assert write(url, launch, "/start").status_code == 409
        launch["acknowledge"] = True
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(2) as pool:
            attempts = list(pool.map(lambda _: write(url, launch, "/start"), range(2)))
        assert sorted(r.status_code for r in attempts) == [200, 409]
        run = ok(next(r for r in attempts if r.ok))
        assert write(url, launch, "/start").status_code == 409
        assert write(url, dict(run_id="wrong"), "/stop").status_code == 409
        wait_for(url, lambda r: r["checkpoints"])
        ok(write(url, dict(run_id=run["run_id"]), "/stop"))
        stopped = wait_for(url, lambda r: r["status"] == "stopped")
        folder = Path(run["output_dir"])
        assert not list(folder.glob("*.safetensors"))
        pictures = sorted((folder / "data").rglob("*.png"))
        assert len(pictures) == 2
        for i, pic in enumerate(pictures):
            assert Image.open(pic).getpixel((0, 0)) == [(255, 0, 0), (0, 0, 255)][i]
            assert f"caption {i}" in pic.with_suffix(".txt").read_text()
        cp = stopped["checkpoints"][-1]
        assert cp["resumable"] and not cp["weight"]
        payload["resume"] = dict(run_id=run["run_id"], step=cp["step"])
    with serve(create_app(projects=root, allow_dry_run=True)) as new:
        url = url.replace(host, new)
        assert "resume" in errors(
            ok(write(url, payload | {"dry_run": False}, "/preflight"))
        )
        assert "resume" in errors(
            ok(
                write(
                    url,
                    payload | {"params": params | {"steps": cp["step"]}},
                    "/preflight",
                )
            )
        )
        plan = ok(write(url, payload, "/preflight"))
        assert not errors(plan), plan
        launch.update(token=plan["token"])
        assert write(url, launch, "/start").status_code == 409
        resumed = ok(write(url, launch, "/resume"))
        assert resumed["step"] == cp["step"] and resumed["run_id"] != run["run_id"]
        done = wait_for(url, lambda r: r["status"] == "completed")
        assert done["step"] == 40 and done["loss"] is not None
        sample = done["checkpoints"][-1]["samples"][0]
        assert requests.get(new + sample["url"], timeout=5).content.startswith(
            b"\x89PNG"
        )
        assert len(state(url)["runs"]) == 2
        (folder / f"dry-{cp['step']}.json").write_text("{}")
        assert "resume" in errors(ok(write(url, payload, "/preflight")))
        assert not state(url)["runs"][1]["checkpoints"][-1]["resumable"]


def test_progress_and_logging():
    from web_runs import progress

    run = dict(resume={"step": 10}, total=30, step=10, loss=None, logs=[], log_count=0)
    progress(run, "Denoising steps: | 20/20")
    assert run["step"] == 10
    progress(run, "steps: 10%| 2/20 [avr_loss=1.3e-2]")
    assert run["step"] == 12 and run["loss"] == 0.013
    progress(run, "saving checkpoint: synthetic-local-only")
    assert "synthetic-local-only" not in str(run) and run["stage"] == "保存与采样"


def test_guard(monkeypatch):
    from threading import Event as Signal, Thread

    import pytest
    import webview
    from webview.event import Event

    import web_studio
    from web_runs import Runs

    class Window:
        def expose(self, *methods):
            for method in methods:
                setattr(self, "api_" + method.__name__, method)

        def get_current_url(self):
            return "http://127.0.0.1:8000/"

        def set_title(self, name):
            self.title = name

        def destroy(self):
            self.closed.set()

    window = Window()
    window.closed = Signal()
    window.events = type("Events", (), {"closing": Event(window, True)})()
    monkeypatch.setattr(webview, "create_window", lambda *a, **kw: window)
    monkeypatch.setattr(webview, "start", lambda: None)
    manager = Runs(True)
    web_studio.desktop("http://127.0.0.1:8000", manager)
    window.api_enable_close_guard()
    window.api_set_title("Demo", True)
    assert window.title == "LoRA Studio · Demo *"
    manager.busy = lambda: True
    with pytest.raises(RuntimeError):
        window.api_confirm_close()
    assert not manager.closing
    manager.busy = lambda: False
    Thread(target=window.api_confirm_close).start()
    assert window.closed.wait(2)


def test_real_weight_is_not_a_resume_state(tmp_path, monkeypatch, training_files):
    import shutil
    import studio_core as core
    from web_runs import inspect_outputs
    from test_resume import make_state

    monkeypatch.setattr(core, "BASES", {"example": training_files / "base"})
    state_dir = make_state(
        tmp_path, step=10, rank=4, alpha=1, base="example", name="studio"
    )
    shutil.copyfile(
        next(training_files.rglob("studio_check.safetensors")),
        tmp_path / "studio-step00000010.safetensors",
    )
    run = dict(
        dry_run=False,
        output_dir=str(tmp_path),
        step=0,
        total=20,
        resume=None,
        params=dict(rank=4, alpha=1, base="example"),
        _states={},
        _samples={},
    )
    inspect_outputs("demo", run, [], True)
    cp = run["checkpoints"][0]
    assert cp["weight"] and not cp["resumable"]
    assert "仅权重" in cp["reason"]
    (state_dir / "optimizer.bin").unlink()
    inspect_outputs("demo", run, [], True)
    assert not run["checkpoints"][0]["resumable"]
