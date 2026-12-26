import json
import socket
from dataclasses import replace
from pathlib import Path

import pytest
import requests

from lora_studio.web.web_studio import create_app, parse_args, serve
from lora_studio.web.workbench import (
    ModelProfile,
    ModelRegistry,
    TaskTypeRegistry,
    VisionEndpointConfig,
    builtin_models,
    builtin_tasks,
)


def test_custom_registry():
    tasks = builtin_tasks()
    assert {task.id for task in tasks} == {"character", "style", "clothing", "object"}
    new = replace(tasks["style"], id="print", name="版画")
    tasks.register(new)
    assert tasks["print"] == new
    with pytest.raises(ValueError):
        tasks.register(new)
    models = ModelRegistry()
    template = ModelProfile("future", "Future")
    models.register(template)
    assert template.status == "template"
    with pytest.raises(ValueError):
        models.adapter("future")
    with pytest.raises(TypeError):
        TaskTypeRegistry().register(template)
    custom = replace(builtin_models()["moss"], id="custom", name="Custom")
    models.register(custom)
    assert models.adapter("custom") is custom.adapter


def test_moss_export(tmp_path, training_files, monkeypatch):
    from lora_studio.core import studio_core as core

    root = training_files
    for key, path in {
        "BASES": {"example": root / "base"},
        "TE": root / "te",
        "VAE": root / "vae",
        "TOK": root,
        "SD": root,
        "PY": Path(core.__file__),
    }.items():
        monkeypatch.setattr(core, key, path)
    adapter = builtin_models().adapter("moss")
    tasks = builtin_tasks()
    cfg = adapter.preset(tasks["character"], 100)
    assert cfg == core.preset("角色", 100)
    assert (cfg["rank"], cfg["alpha"], cfg["steps"]) == (32, 32, 1500)
    assert adapter.preset(tasks["style"], 1)["lr"] == "5e-5"
    item = core.ingest(root / "data/smoke/b_window_portrait.png", cfg["kind"])
    cmd = adapter.prepare(tmp_path / "run", [item], cfg)
    assert Path(cmd[2]) == Path(core.__file__).with_name("train_entry.py")
    assert "--network_dim=32" in cmd


def test_vision():
    cfg = VisionEndpointConfig(
        base_url="http://127.0.0.1:11434/v1", model="demo", api_key="synthetic-private", timeout=600
    )
    assert cfg.api_key.get_secret_value() == "synthetic-private"
    assert "synthetic-private" not in repr(cfg) + cfg.model_dump_json()
    assert "api_key" not in cfg.model_dump()
    assert VisionEndpointConfig(backend="blip").backend == "blip"
    assert VisionEndpointConfig(base_url="https://example.org/v1", model="demo").timeout == 90
    for change in (
        {"model": " "},
        {"timeout": 0},
        {"base_url": "http://example.org"},
        {"base_url": "https://example.org/?key=synthetic-private"},
    ):
        with pytest.raises(ValueError) as exc:
            VisionEndpointConfig(
                **(
                    {"base_url": cfg.base_url, "model": "demo", "api_key": "synthetic-private"}
                    | change
                )
            )
        assert "synthetic-private" not in str(exc.value)


def test_http(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("demo")
    projects = tmp_path / "projects"
    models = builtin_models()
    models.register(ModelProfile("future", "Future"))
    with serve(create_app(dist=dist, projects=projects, models=models)) as url:
        assert url.startswith("http://127.0.0.1:")

        def get(path, **kwargs):
            return requests.get(url + path, timeout=3, **kwargs)

        assert get("/").text == "demo"
        assert get("/api/health").json() == {"status": "ok"}
        assert get("/api/health", headers={"Host": "example.org"}).status_code == 400
        rows = {m["id"]: m for m in get("/api/registry/models").json()["items"]}
        assert rows["future"]["status"] == "template"
        assert rows["moss"]["status"] == "executable"
        assert rows["moss"]["defaults"]["rank"] == 32
        assert "base" not in rows["moss"]["defaults"]
        assert all(t["steps"] for t in get("/api/registry/task-types").json()["items"])
        assert get("/api/projects").json() == {"items": []}
        project = projects / "example"
        project.mkdir(parents=True)
        (project / "project.json").write_text(
            json.dumps({"config": {"name": "Demo"}, "items": [{"path": "private"}]})
        )
        assert get("/api/projects").json() == {"items": [{"id": "example", "name": "Demo"}]}
        (project / "project.json").write_text("{")
        assert get("/api/projects").status_code == 503
        assert get("/projects/example/project.json").status_code == 404
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", int(url.split(":")[-1])), timeout=1)


def test_cli():
    assert parse_args(["--dev"]).port == 0
    assert parse_args(["--browser", "--port", "8000"]).port == 8000
    for args in (["--host", "0.0.0.0"], ["--port", "-1"], ["--port", "65536"]):
        with pytest.raises(SystemExit):
            parse_args(args)


def test_api_without_dist(tmp_path):
    with serve(create_app(dist=tmp_path / "missing", projects=tmp_path)) as url:
        assert requests.get(url + "/", timeout=3).status_code == 404
        assert requests.get(url + "/api/health", timeout=3).json() == {"status": "ok"}
        with pytest.raises(OSError), serve(create_app(), int(url.split(":")[-1])):
            pytest.fail("Port was already allocated")


def test_bridge(monkeypatch):
    from threading import Event as Signal

    import webview
    from webview.event import Event
    from webview.util import js_bridge_call

    from lora_studio.web import web_studio

    url = "http://127.0.0.1:9000"
    calls = []

    class Window:
        current = url + "/"

        def get_current_url(self):
            return self.current

        def create_file_dialog(self, dialog):
            calls.append(dialog)
            return ("sample",) if dialog == webview.FileDialog.OPEN else None

        def expose(self, choose_directory, choose_file, enable_close_guard, confirm_close):
            self.events = type("Events", (), {"closing": Event(self, True)})()
            dispatched = Signal()

            def dispatch(script):
                calls.append(script)
                dispatched.set()

            self.run_js = dispatch

            replying, release, closed = Signal(), Signal(), Signal()

            def reply(script):
                calls.append(script)
                replying.set()
                release.wait(3)

            self._functions = {"confirm_close": confirm_close}
            self.evaluate_js = reply
            self.destroy = closed.set
            enable_close_guard()
            assert self.events.closing.set()
            assert dispatched.wait(2)
            assert "studio-close-request" in calls.pop()
            # Exercise pywebview's actual return path with a slow renderer.
            js_bridge_call(self, "confirm_close", [], "test")
            try:
                assert replying.wait(2)
                assert "confirm_close" in calls.pop()
                assert not closed.is_set()
                assert self.events.closing.set()
            finally:
                release.set()
            assert closed.wait(2)
            assert not self.events.closing.set()
            assert choose_directory() is None
            assert choose_file() == "sample"
            self.current = "https://example.org/"
            with pytest.raises(PermissionError):
                choose_file()

    monkeypatch.setattr(webview, "create_window", lambda *args, **kwargs: Window())
    monkeypatch.setattr(webview, "start", lambda: None)
    web_studio.desktop(url)
    assert calls == [webview.FileDialog.FOLDER, webview.FileDialog.OPEN]


def test_source_checkout_paths(tmp_path):
    import os
    import shutil
    import subprocess
    import sys

    from lora_studio.core import auto_retrain, captions, studio, studio_core
    from lora_studio.web import web_studio

    root = Path(__file__).resolve().parents[1]
    assert studio.ROOT == studio_core.ROOT == captions.ROOT == web_studio.ROOT == root
    assert auto_retrain.API == root / "projects/api.json"
    assert web_studio.DIST == root / "frontend/dist"
    assert studio_core.SD == root / "sd-scripts"
    assert studio_core.PY == root / ".venv/Scripts/python.exe"

    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    for script in ("web_studio.py", "lora_studio/core/auto_retrain.py", "lora_studio/core/flow_terms.py"):
        subprocess.run(
            [sys.executable, root / script, "--help"], cwd=tmp_path, env=env, check=True, timeout=30
        )

    # Keep the synthetic trainer separate from any installed sd-scripts.
    checkout = tmp_path / "source tree"
    entry = checkout / "lora_studio/core/train_entry.py"
    entry.parent.mkdir(parents=True)
    shutil.copyfile(root / entry.relative_to(checkout), entry)
    trainer = checkout / "sd-scripts/moss_image_train_network.py"
    trainer.parent.mkdir()
    trainer.write_text(
        "import argparse\nclass MossImageNetworkTrainer: pass\n"
        "def setup_parser(): return argparse.ArgumentParser(description='synthetic trainer')\n",
        encoding="utf8",
    )
    result = subprocess.run(
        [sys.executable, entry, "--help"], cwd=tmp_path, env=env,
        check=True, capture_output=True, timeout=30,
    )
    assert b"synthetic trainer" in result.stdout
