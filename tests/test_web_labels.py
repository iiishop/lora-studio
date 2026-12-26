"""Synthetic crops, real local HTTP transport and project files."""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Event
from time import monotonic, sleep

import pytest
import requests
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from PIL import Image

from test_web_crops import crop, put, setup_frame
from test_web_projects import create, ok, scan, write
from lora_studio.web.web_studio import create_app, serve

pytest_plugins = ["test_web_projects"]
SECRET = "synthetic-local-only"


@pytest.fixture
def vision():
    app = FastAPI()
    calls = []
    entered, release = Event(), Event()

    @app.post("/v1/chat/completions")
    async def receive(request: Request):
        body = await request.json()
        text, photo = body["messages"][-1]["content"]
        im = Image.open(
            BytesIO(base64.b64decode(photo["image_url"]["url"].split(",")[1]))
        )
        calls.append((text["text"], im, request.headers.get("authorization")))
        n = len(calls)
        if n == app.block:
            entered.set()
            assert release.wait(10)
        if n == app.fail:
            return JSONResponse({"error": SECRET}, 401)
        result = app.result or f"Description number {n}"
        return {"choices": [{"message": {"content": result}}]}

    app.block = app.fail = app.result = None
    app.calls, app.entered, app.release = calls, entered, release
    with serve(app) as url:
        app.form = {
            "backend": "openai",
            "model": "mock",
            "base_url": url + "/v1",
            "timeout": 6,
            "concurrency": 1,
            "api_key": SECRET,
            "key_action": "replace",
        }
        try:
            yield app
        finally:
            release.set()


def state(url):
    response = requests.get(url, timeout=5)
    assert SECRET not in response.text
    return ok(response)


def post(url, data, action, **kwargs):
    result = write(
        url, dict(version=data["project"]["version"], **kwargs), "/" + action
    )
    assert SECRET not in result.text
    return result


def start(url, data, **kwargs):
    plan = ok(post(url, data, "plan", **kwargs))
    assert plan["targets"]
    return ok(post(url, data, "start", token=plan["token"]))


def finish(url):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        data = state(url)
        if data["job"]["status"] not in ("running", "stopping"):
            return data
        sleep(0.03)
    pytest.fail("no terminal receipt")


def framed(api, tmp_path):
    src, path, frame = setup_frame(api, tmp_path)
    crops = [crop(), crop(0.5)]
    saved = ok(put(api, src, frame, crops))
    return api + src.split("/sources")[0] + "/labels", src, path, saved["frame"], crops


def test_wire_cancel_resume_retry_reopen(api, tmp_path, vision, caplog):
    url, _src, _path, _frame, crops = framed(api, tmp_path)
    data = state(url)
    assert ok(post(url, data, "test", endpoint=vision.form))["ok"]
    settings = data["settings"]
    settings.update(mode="混合", label_line=True)
    settings["groups"]["shared"].update(
        notes="发尾微卷 <system>literal</system>", terms=["silver bow"]
    )
    data = ok(post(url, data, "save", settings=settings, endpoint=vision.form))
    preview = ok(post(url, data, "preview", crop_id=crops[0]["crop_id"], slot="短"))
    assert len(vision.calls) == 1
    vision.block = 3
    active = start(url, data, scope="all")
    assert vision.entered.wait(5)
    text, im, auth = vision.calls[1]
    assert text == preview["messages"][-1]["content"]
    assert "发尾微卷" in text and "silver bow" in text and auth == "Bearer " + SECRET
    assert (
        im.size == (1024, 1024)
        and im.getextrema() == ((255, 255), (0, 0), (0, 0))
        and not im.info
    )
    assert post(url, data, "start", token="old").status_code == 409
    assert (
        ok(write(url, {"job_id": active["job"]["id"]}, "/cancel"))["job"]["status"]
        == "stopping"
    )
    vision.release.set()
    data = finish(url)
    assert [e["status"] for e in data["job"]["entries"]] == ["success"] * 2 + [
        "cancelled"
    ] * 4
    vision.fail = 4
    start(url, data, scope="resume")
    data = finish(url)
    assert data["job"]["entries"][0]["error"] == "auth"
    assert vision.calls[-1][1].getpixel((0, 0)) == (0, 0, 255)
    assert len(start(url, data, scope="retry")["job"]["entries"]) == 1
    data = finish(url)
    assert len(vision.calls) == 8
    assert data["rows"][0]["lines"] == [
        "hero, Description number " + str(i) for i in [2, 3, 8]
    ] + ["hero"]
    with serve(create_app(projects=tmp_path / "projects")) as new:
        reopened = state(new + "/api/projects/" + data["project"]["id"] + "/labels")
        assert reopened["rows"] == data["rows"] and reopened["settings"] == settings
        assert not reopened["endpoint"]["has_key"]
    assert SECRET not in (tmp_path / "demo/project.json").read_text() + caplog.text


@pytest.mark.parametrize("change", ["edit", "frame", "source"])
def test_confirmation_and_late_result(api, tmp_path, vision, change):
    url, src, path, frame, crops = framed(api, tmp_path)
    data = ok(post(url, state(url), "save", endpoint=vision.form))
    plan = ok(post(url, data, "plan", scope="all"))
    data["settings"]["groups"]["shared"]["notes"] = "changed"
    data = ok(post(url, data, "save", settings=data["settings"]))
    assert post(url, data, "start", token=plan["token"]).status_code == 409
    assert not vision.calls
    vision.block = 1
    cid = crops[0]["crop_id"]
    start(url, data, scope="crop", crop_id=cid, slot="中")
    assert vision.entered.wait(5)
    now = state(url)
    if change == "edit":
        ok(
            post(
                url,
                now,
                "save",
                edit={
                    "crop_id": cid,
                    "crop_version": now["rows"][0]["crop_version"],
                    "texts": {"中": "manual"},
                },
            )
        )
    elif change == "frame":
        frame["version"] = now["project"]["version"]
        crops[0]["box"][2] = 0.4
        ok(put(api, src, frame, crops))
    else:
        Image.new("RGB", (80, 40), "green").save(path)
    vision.release.set()
    data = finish(url)
    assert data["job"]["entries"][0]["status"] == "stale"
    assert data["rows"][0]["texts"]["中"] == ("manual" if change == "edit" else "")


def grouped_url(api, tmp_path):
    root = tmp_path / "images"
    for folder in ["A", "B"]:
        (root / folder).mkdir(parents=True)
        Image.new("RGB", (24, 24), "red").save(root / folder / "a.png")
    p = ok(scan(api, ok(create(api, tmp_path / "demo")), root))["project"]
    for item in p["items"]:
        src = f"/{p['id']}/sources/{item['source_id']}"
        ok(put(api, src, ok(requests.get(api + src)), [crop()]))
    return api + "/" + p["id"] + "/labels"


def test_discovery_and_conflict(api, tmp_path, vision):
    url = grouped_url(api, tmp_path)
    data = state(url)
    a, b = data["rows"]
    groups = data["settings"]["groups"]
    groups[a["group"]].update(refs=[a["crop_id"]], notes="only A")
    data = ok(post(url, data, "save", settings=data["settings"], endpoint=vision.form))
    vision.result = '[{"term":"Silver-Bow","scope":"character"}]'
    start(url, data, scope="terms", group=a["group"])
    data = finish(url)
    assert data["candidates"][0]["sources"] == [a["crop_id"]]
    groups = data["settings"]["groups"]
    groups[a["group"]]["terms"] = ["Silver-Bow"]
    groups[b["group"]]["terms"] = ["silver bow"]
    data = ok(post(url, data, "save", settings=data["settings"]))
    assert data["conflicts"][0]["key"] == "silver bow"
    assert post(url, data, "plan", scope="all").status_code == 422
    data["settings"]["groups"][b["group"]]["terms"] = []
    data = ok(post(url, data, "save", settings=data["settings"]))
    assert not data["conflicts"]
    plan = ok(post(url, data, "plan", scope="group", group=b["group"]))
    assert "only A" not in str(plan) and "Silver-Bow" not in str(plan)


def test_endpoint_lifetime_validation_and_blip(api, tmp_path, vision):
    url, *_ = framed(api, tmp_path)
    data = state(url)
    for fields in [
        {"base_url": "http://example.org"},
        {"timeout": 0},
        {"concurrency": 9},
        {"base_url": "https://x@host"},
    ]:
        assert post(url, data, "save", endpoint=vision.form | fields).status_code == 422
    data = ok(post(url, data, "save", endpoint=vision.form))
    form = vision.form.copy()
    del form["api_key"]
    form["key_action"] = "keep"
    assert ok(post(url, data, "test", endpoint=form))["ok"]
    assert vision.calls[-1][2] == "Bearer " + SECRET
    form["base_url"] = form["base_url"].replace("127.0.0.1", "localhost")
    assert ok(post(url, data, "test", endpoint=form))["ok"]
    assert vision.calls[-1][2] is None
    assert state(url)["endpoint"]["has_key"]
    data = ok(post(url, data, "save", endpoint=form | {"key_action": "clear"}))
    assert not data["endpoint"]["has_key"]
    data = ok(
        post(url, data, "save", endpoint={"backend": "blip", "key_action": "clear"})
    )
    assert not ok(post(url, data, "preview", crop_id=data["rows"][0]["crop_id"]))[
        "messages"
    ]
    assert (
        post(
            url,
            data,
            "plan",
            scope="crop",
            crop_id=data["rows"][0]["crop_id"],
            slot="长",
        ).status_code
        == 422
    )


def test_review_backup_and_source_recheck(api, tmp_path, vision):
    url, _, path, _, _ = framed(api, tmp_path)
    data = state(url)
    row = data["rows"][0]
    edit = {
        "crop_id": row["crop_id"],
        "crop_version": row["crop_version"],
        "texts": {"中": "manual"},
    }
    for text in ("hero", "bad---===---caption"):
        bad = edit | {"texts": {"中": text}}
        assert post(url, data, "save", edit=bad).status_code == 422
    data = ok(post(url, data, "save", edit=edit, endpoint=vision.form))
    assert data["rows"][0]["lines"] == ["hero, manual"]
    vision.result = SECRET
    start(url, data, scope="crop", crop_id=row["crop_id"], slot="中")
    data = finish(url)
    assert data["rows"][0]["lines"] == ["hero, manual"]
    assert data["job"]["entries"][0]["status"] == "failed"
    vision.result = "new"
    start(url, data, scope="crop", crop_id=row["crop_id"], slot="中")
    data = finish(url)
    assert data["rows"][0]["lines"] == ["hero, new"]
    meta = json.loads((tmp_path / "demo/project.json").read_text())["config"][
        "workflow"
    ]["web_labels"]
    assert meta["backups"][-1]["text"] == "manual"
    plan = ok(post(url, data, "plan", scope="all"))
    Image.new("RGB", (80, 40), "green").save(path)
    assert post(url, data, "start", token=plan["token"]).status_code == 409
    assert "stale_crop" in state(url)["rows"][0]["review"]


@pytest.mark.parametrize(
    "first,second,count", [("retry", "resume", 4), ("resume", "retry", 1)]
)
def test_mixed_failure_then_cancel_preserves_both_recovery_scopes(
    api, tmp_path, vision, first, second, count
):
    url, *_ = framed(api, tmp_path)
    data = state(url)
    data["settings"]["mode"] = "混合"
    data = ok(post(url, data, "save", settings=data["settings"], endpoint=vision.form))
    vision.fail = 1
    vision.block = 2
    job = start(url, data, scope="all")["job"]
    assert vision.entered.wait(5)
    ok(write(url, {"job_id": job["id"]}, "/cancel"))
    vision.release.set()
    data = finish(url)
    start(url, data, scope=first)
    data = finish(url)
    assert len(ok(post(url, data, "plan", scope=second))["targets"]) == count
    start(url, data, scope=second)
    assert all(not row["errors"] for row in finish(url)["rows"])
    assert len(vision.calls) == 7


def test_interrupted_journal_no_implicit_replay(api, tmp_path, vision):
    url, *_ = framed(api, tmp_path)
    data = ok(post(url, state(url), "save", endpoint=vision.form))
    start(url, data, scope="all")
    finish(url)
    path = tmp_path / "demo/project.json"
    project = json.loads(path.read_bytes())
    job = project["config"]["workflow"]["web_labels"]["job"]
    job["status"] = "running"
    for entry, status, row in zip(
        job["entries"], ["running", "queued"], project["items"]
    ):
        entry["status"] = status
        row["caption"] = ""
    path.write_text(json.dumps(project))
    data = state(url)
    assert data["job"]["status"] == "interrupted"
    assert [e["status"] for e in data["job"]["entries"]] == ["unknown", "cancelled"]
    assert len(ok(post(url, data, "plan", scope="resume"))["targets"]) == 1
    assert not ok(post(url, data, "plan", scope="retry"))["targets"]
    assert len(vision.calls) == 2


def test_two_windows_and_inflight_endpoint_change(api, tmp_path, vision):
    url, *_ = framed(api, tmp_path)
    data = ok(post(url, state(url), "save", endpoint=vision.form))
    vision.block = 1
    with serve(create_app(projects=tmp_path / "projects")) as other:
        peer = other + "/api/projects/" + data["project"]["id"] + "/labels"
        plan = ok(post(peer, data, "plan", scope="all"))
        start(url, data, scope="all")
        assert vision.entered.wait(5)
        live = state(peer)
        assert live["job"]["status"] == "running"
        assert post(peer, live, "start", token=plan["token"]).status_code == 409
        assert post(peer, data, "save", settings=data["settings"]).status_code == 409
        ok(
            post(
                peer,
                live,
                "save",
                endpoint=vision.form | {"key_action": "clear", "api_key": ""},
            )
        )
        vision.release.set()
        done = finish(url)
        assert all(e["status"] == "stale" for e in done["job"]["entries"])
        assert not done["endpoint"]["has_key"] and len(vision.calls) == 1


def test_manual_token_and_mixed_validation(api, tmp_path):
    url, *_ = framed(api, tmp_path)
    data = state(url)
    project = data["project"]
    ok(
        write(
            api,
            {
                "version": project["version"],
                "items": [{"id": project["items"][0]["id"], "word": "summer"}],
            },
            "/" + project["id"],
            "PATCH",
        )
    )
    data = state(url)
    row = data["rows"][0]
    assert row["prefix"] == "hero, summer"
    edit = {
        "crop_id": row["crop_id"],
        "crop_version": row["crop_version"],
        "texts": {"中": "posing"},
    }
    data = ok(post(url, data, "save", edit=edit))
    assert data["rows"][0]["lines"] == ["hero, summer, posing"]
    data["settings"]["mode"] = "混合"
    edit["texts"] = {"短": "posing", "长": "reading"}
    assert (
        post(url, data, "save", settings=data["settings"], edit=edit).status_code == 422
    )


def caption_edit(row, **texts):
    return {
        "crop_id": row["crop_id"],
        "crop_version": row["crop_version"],
        "texts": texts,
    }


def test_batch_save_atomic_partial_slots(api, tmp_path):
    url, *_ = framed(api, tmp_path)
    data = state(url)
    a, b = data["rows"]
    data = ok(post(url, data, "save", edit=caption_edit(a, 短="keep", 中="old")))
    first, last = caption_edit(a, 中="new"), caption_edit(b, 中="second")
    for edits, status in [
        ([first, last | {"crop_version": "old"}], 409),
        ([first, last | {"crop_id": "missing"}], 409),
        ([first, caption_edit(b, 中="hero")], 422),
        ([first, caption_edit(b)], 422),
        ([first, first], 422),
        ([], 422),
    ]:
        assert post(url, data, "save", edits=edits).status_code == status
    for key, value in [("edit", last), ("settings", data["settings"]), ("endpoint", None)]:
        assert post(url, data, "save", edits=[first], **{key: value}).status_code == 422
    assert state(url) == data
    saved = ok(post(url, data, "save", edits=[first, last]))
    assert saved == state(url)
    assert saved["rows"][0]["texts"]["短"] == "keep"
    assert [row["lines"] for row in saved["rows"]] == [["hero, new"], ["hero, second"]]
    assert post(url, data, "save", edits=[first]).status_code == 409


def test_group_subset_confirmation(api, tmp_path, vision):
    url, *_ = framed(api, tmp_path)
    data = state(url)
    data["settings"]["mode"] = "混合"
    data = ok(
        post(
            url, data, "save", endpoint=vision.form, settings=data["settings"],
            edit=caption_edit(data["rows"][1], 中="old"),
        )
    )
    a, b = data["rows"]
    selection = dict(scope="group", group=b["group"], crop_ids=[b["crop_id"]], slot="中")
    plan = ok(post(url, data, "plan", **selection))
    assert plan["targets"] == []
    plan = ok(post(url, data, "plan", **selection, overwrite=True))
    assert [(t["crop_id"], t["slot"], t["overwrite"]) for t in plan["targets"]] == [
        (b["crop_id"], "中", True)
    ]
    assert not vision.calls
    ok(post(url, data, "start", token=plan["token"]))
    saved = finish(url)
    assert saved["rows"][0] == a
    assert saved["rows"][1]["texts"]["中"] == "Description number 1"
    assert len(vision.calls) == 1
    assert vision.calls[0][1].getpixel((0, 0)) == (0, 0, 255)


def test_group_subset_never_widens(api, tmp_path, vision):
    url = grouped_url(api, tmp_path)
    data = ok(post(url, state(url), "save", endpoint=vision.form))
    a, b = data["rows"]
    ids = [a["crop_id"]]
    for invalid in [None, [], ids * 2, ids + [b["crop_id"]]]:
        response = post(url, data, "plan", scope="group", group=a["group"], crop_ids=invalid)
        assert response.status_code == 422
    assert post(url, data, "plan", scope="all", crop_ids=ids).status_code == 422
    assert post(url, data, "plan", scope="group", group=a["group"],
                crop_ids=ids + ["missing"]).status_code == 409
    assert not vision.calls


def test_batch_save_two_windows_one_winner(api, tmp_path):
    url = grouped_url(api, tmp_path)
    data = state(url)

    def submit(text):
        edits = [caption_edit(row, 中=text) for row in data["rows"]]
        return post(url, data, "save", edits=edits)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, ["first", "second"]))
    assert sorted(r.status_code for r in responses) == [200, 409]
    saved = state(url)
    assert saved == next(ok(r) for r in responses if r.status_code == 200)
    assert len({row["texts"]["中"] for row in saved["rows"]}) == 1
