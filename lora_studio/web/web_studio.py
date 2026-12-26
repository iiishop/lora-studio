"""Local HTTP workbench and optional desktop host."""

import argparse
import socket
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from threading import Event, Thread, current_thread
from time import monotonic

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from lora_studio.web import hardware
from lora_studio.web.web_projects import Catalog, project_routes, read
from lora_studio.web.web_runs import Runs
from lora_studio.web.web_training import fields
from lora_studio.web.workbench import (
    ModelRegistry,
    TaskTypeProfile,
    TaskTypeRegistry,
    builtin_models,
    builtin_tasks,
)

from lora_studio import ROOT
DIST = ROOT / "frontend/dist"
HOST = "127.0.0.1"


class Entry(BaseModel):
    id: str
    name: str


class ModelEntry(Entry):
    architecture: str
    engine_ref: dict
    capabilities: dict
    dry_run_available: bool
    caption_advice: str
    memory: dict
    exports: list[str]
    dependencies: list[str]
    status: str
    resolutions: tuple[int, ...]
    caption_modes: tuple[str, ...]
    defaults: dict
    fields: list[dict]


class ModelList(BaseModel):
    items: list[ModelEntry]
    errors: list[str]


def create_app(
    *,
    dist: Path = DIST,
    allow_dry_run: bool = False,
    projects: Path = ROOT / "projects",
    hardware_mock: str | None = None,
    profile_dir: Path | None = None,
    models: ModelRegistry | None = None,
    tasks: TaskTypeRegistry | None = None,
):
    models = models if models is not None else builtin_models(profile_dir)
    tasks = tasks if tasks is not None else builtin_tasks()
    training = Runs(allow_dry_run)
    training.hardware_mock = hardware_mock

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            training.shutdown()

    app = FastAPI(docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.training = training
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/registry/models")
    def model_list() -> ModelList:
        from .models import describe

        return {
            "errors": models.errors,
            "items": [
                ModelEntry(
                    **describe(m),
                    dry_run_available=allow_dry_run,
                    id=m.id,
                    fields=fields(m),
                    name=m.name,
                    status=m.status,
                    resolutions=m.resolutions,
                    caption_modes=m.caption_modes,
                    defaults=m.adapter.defaults() if m.adapter is not None else {},
                )
                for m in models
            ],
        }

    @app.get("/api/registry/profile-schema")
    def profile_schema():
        from .models.extensions import Extension

        return Extension.model_json_schema()

    @app.get("/api/registry/task-types")
    def task_list() -> dict[str, list[TaskTypeProfile]]:
        return {"items": list(tasks)}

    @app.middleware("http")
    async def check_origin(request: Request, call_next):
        if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            if request.headers.getlist("origin") != [
                "http://" + request.headers.get("host", "")
            ]:
                return JSONResponse({"detail": "invalid_origin"}, status_code=403)
            if (
                request.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                return JSONResponse({"detail": "json_required"}, status_code=415)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        if "/labels" not in request.url.path and "/training" not in request.url.path:
            return await request_validation_exception_handler(request, exc)
        # Never echo malformed credential forms.
        return JSONResponse({"detail": "invalid_input"}, status_code=422)

    async def storage_error(request, exc):
        return JSONResponse({"detail": "project_unavailable"}, status_code=503)

    for error in (
        OSError,
        ValueError,
        AttributeError,
        sqlite3.Error,
        KeyError,
        TypeError,
    ):
        app.add_exception_handler(error, storage_error)
    app.include_router(hardware.routes(Catalog(projects), models, read, hardware_mock))
    app.include_router(project_routes(projects, models, tasks, training))

    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app


@contextmanager
def serve(app: FastAPI, port: int = 0):
    # Keep the same bound socket from port allocation through Uvicorn startup.
    with socket.socket() as sock:
        sock.bind((HOST, port))
        url = f"http://{HOST}:{sock.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host=HOST,
                proxy_headers=False,
                access_log=False,
                log_level="warning",
            )
        )
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started:
                if not thread.is_alive() or monotonic() >= deadline:
                    raise RuntimeError("Local service failed to start")
                thread.join(0.02)
            yield url
        finally:
            if hasattr(app.state, "training"):
                app.state.training.shutdown()
            server.should_exit = True
            thread.join(5)
            if thread.is_alive():
                raise RuntimeError("Local service failed to stop")


def desktop(url: str, training=None):
    import webview

    window = webview.create_window("LoRA Studio", url, width=1200, height=800)

    def choose(dialog):
        if window.get_current_url() != url + "/":
            raise PermissionError("Local workbench only")
        paths = window.create_file_dialog(dialog)
        return paths[0] if paths else None

    def choose_directory():
        return choose(webview.FileDialog.FOLDER)

    def choose_file():
        return choose(webview.FileDialog.OPEN)

    guarded = Event()
    confirming = Event()

    def closing():
        if guarded.is_set():
            if confirming.is_set():
                return False
            # Edge waits for the UI loop to complete JS. Release FormClosing first.
            Thread(
                target=window.run_js,
                args=("window.dispatchEvent(new Event('studio-close-request'))",),
                daemon=True,
            ).start()
            return False
        return True

    def enable_close_guard():
        if window.get_current_url() != url + "/":
            raise PermissionError("Local workbench only")
        if not guarded.is_set():
            window.events.closing += closing
            guarded.set()

    def confirm_close():
        if window.get_current_url() != url + "/" or not guarded.is_set():
            raise PermissionError("Local workbench only")
        if training:
            with training.guard:
                if training.busy():
                    raise RuntimeError("Training active")
                training.closing = True
        # PyWebView calls exposed functions on a per-call thread. It still
        # needs the page after this function returns to resolve the JS promise.
        bridge = current_thread()
        confirming.set()

        def rollback():
            if training:
                with training.guard:
                    training.closing = False
            guarded.set()
            confirming.clear()

        def destroy_after_reply():
            bridge.join()
            guarded.clear()
            try:
                window.destroy()
            except Exception:
                rollback()
                raise

        try:
            Thread(target=destroy_after_reply, name="studio-close").start()
        except Exception:
            rollback()
            raise

    window.expose(choose_directory, choose_file, enable_close_guard, confirm_close)
    if training:

        def set_title(name, dirty):
            if window.get_current_url() != url + "/":
                raise PermissionError("Local workbench only")
            window.set_title(
                "LoRA Studio"
                + (" · " + str(name)[:100] if name else "")
                + (" *" if dirty else "")
            )

        window.expose(set_title)
    webview.start()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", type=int, default=0, help="0 selects a free loopback port"
    )
    parser.add_argument("--allow-dry-run", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dev", action="store_true", help="API for Vite, no build or GUI required"
    )
    mode.add_argument(
        "--browser", action="store_true", help="Serve frontend/dist without a desktop"
    )
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    return args


def main(argv=None):
    args = parse_args(argv)
    if not args.dev and not (DIST / "index.html").is_file():
        raise SystemExit("Build frontend first: cd frontend && npm ci && npm run build")
    app = create_app(allow_dry_run=args.allow_dry_run)
    with serve(app, args.port) as url:
        print(url, flush=True)
        if args.dev or args.browser:
            try:
                Event().wait()
            except KeyboardInterrupt:
                pass
        else:
            desktop(url, app.state.training)


if __name__ == "__main__":
    main()
