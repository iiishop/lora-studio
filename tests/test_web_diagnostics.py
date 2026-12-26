"""Loopback API checks with synthetic images and explicitly controlled GPU data."""

import pytest
import requests
from PIL import Image
from test_web_crops import crop, put
from test_web_labels import framed, post, state
from test_web_projects import change, create, ok, picture, scan, write

from lora_studio.web.web_studio import create_app, serve

pytest_plugins = ["test_web_projects"]


@pytest.mark.parametrize(
    "profile,level",
    [
        ("none", "error"),
        ("6", "error"),
        ("8", "warning"),
        ("12", "ok"),
        ("busy12", "warning"),
        ("24", "ok"),
    ],
)
def test_advice(tmp_path, profile, level):
    with serve(create_app(projects=tmp_path, hardware_mock=profile)) as host:
        api = host + "/api/hardware"
        p = state(api + "/profile")
        assert p["mock"] and p["cpu_count"] and p["disk_free_mib"]
        body = {"model_id": "moss", "params": {}}
        a = ok(write(api, body, "/assess"))
        assert a["level"] == level
        if profile == "busy12":
            assert "ComfyUI" in str(a["reasons"])
            assert a["patch"]
            reduced = ok(write(api, dict(body, params=a["patch"]), "/assess"))
            assert reduced["required_mib"] < a["required_mib"]
        assert (
            ok(
                write(
                    api,
                    dict(body, params={"batch": 4, "res": 1024, "rank": 64}),
                    "/assess",
                )
            )["required_mib"]
            > a["required_mib"]
        )
        assert write(api, dict(body, model_id="unknown"), "/assess").status_code == 422
        assert write(api, dict(body, params={"res": -1}), "/assess").status_code == 422
        assert write(api, dict(body, hardware_mock="24"), "/assess").status_code == 422
        assert requests.post(api + "/assess", json=body).status_code == 403


def test_local_fallback(api, monkeypatch):
    monkeypatch.setenv("PATH", "")
    root = api.removesuffix("/projects") + "/hardware"
    p = state(root + "/profile")
    assert not p["mock"] and p["gpu"] is None and p["ram_mib"]
    assert requests.get(root + "/profile?project_id=missing").status_code == 404


def test_recheck_before_launch(tmp_path, monkeypatch):
    from lora_studio.core import studio_core as core
    from lora_studio.web import hardware, web_moss

    monkeypatch.setattr(core, "BASES", {"fixture": tmp_path / "file"})
    monkeypatch.setattr(web_moss, "dependencies", lambda cfg: {})
    monkeypatch.setattr(hardware, "gpu", lambda: hardware.simulated("24"))
    with serve(
        create_app(
            projects=tmp_path / "projects", hardware_mock="24", allow_dry_run=True
        )
    ) as host:
        url, *_ = framed(host + "/api/projects", tmp_path)
        data = state(url)
        for row in data["rows"]:
            data = ok(
                post(
                    url,
                    data,
                    "save",
                    edit={
                        "crop_id": row["crop_id"],
                        "crop_version": row["crop_version"],
                        "texts": {"中": "red, hat"},
                    },
                )
            )
        train = url.removesuffix("labels") + "training"
        snap = state(train)
        body = {
            "version": snap["version"],
            "params": snap["params"] | {"base": "fixture"},
            "dry_run": False,
        }
        plan = ok(write(train, body, "/preflight"))
        assert plan["token"], plan
        monkeypatch.setattr(hardware, "gpu", lambda: None)
        launch = {
            "version": snap["version"],
            "token": plan["token"],
            "acknowledge": True,
        }
        assert write(train, launch, "/start").status_code == 409
        assert not state(train)["runs"]
        assert not ok(write(train, body, "/preflight"))["token"]
        assert ok(write(train, dict(body, dry_run=True), "/preflight"))["token"]


def test_duplicates_and_exclusion(api, tmp_path):
    url, src, path, _frame, _ = framed(api, tmp_path)
    report = url.removesuffix("labels") + "diagnostics"
    initial = state(report)
    assert initial["summary"]["missing"] == 2
    assert not any("duplicate" in i["code"] for i in initial["issues"])
    Image.new("RGB", (80, 40), "red").save(path)
    before = path.read_bytes()
    result = state(report)
    pair = next(i for i in result["issues"] if i["code"] == "duplicate")
    assert pair["similarity"] == 1 and len(pair["targets"]) == 2
    p = state(url)["project"]
    edits = [{"id": pair["targets"][0]["item_id"], "excluded": True}]
    ok(change(api, p, items=edits))
    assert change(api, p, items=edits).status_code == 409
    after = state(report)
    assert after["summary"]["crops"] == 1 and after["summary"]["missing"] == 1
    assert path.read_bytes() == before and len(state(api + src)["crops"]) == 2
    assert not any("duplicate" in i["code"] for i in after["issues"])


def test_health(api, tmp_path):
    root = tmp_path / "images"
    bad = picture(root / "_base" / "bad.png")
    for name in ["A", "B"]:
        picture(root / name / "a.png")
    Image.new("RGB", (64, 64), (1, 0, 254)).save(root / "B/a.png")
    p = ok(scan(api, ok(create(api, tmp_path / "demo")), root))["project"]
    bad.write_bytes(b"bad")
    for item in p["items"]:
        if not item["shared"]:
            src = f"/{p['id']}/sources/{item['source_id']}"
            ok(put(api, src, state(api + src), [crop()]))
    url = api + "/" + p["id"] + "/labels"
    data = state(url)
    a, b = data["rows"]
    groups = data["settings"]["groups"]
    groups[a["group"]]["terms"] = ["Silver-Bow"]
    groups[b["group"]]["terms"] = ["silver bow"]
    data = ok(post(url, data, "save", settings=data["settings"]))
    data = ok(
        post(
            url,
            data,
            "save",
            edit={
                "crop_id": a["crop_id"],
                "crop_version": a["crop_version"],
                "texts": {"中": "red, hat, hat"},
            },
        )
    )
    result = state(url.removesuffix("labels") + "diagnostics")
    assert result["version"] == data["project"]["version"]
    issues = {i["code"]: i for i in result["issues"]}
    assert {
        "unreadable",
        "near_duplicate",
        "small_group",
        "low_resolution",
        "missing",
    } <= issues.keys()
    assert issues["conflict"]["key"] == "silver bow"
    assert issues["missing"]["targets"][0]["crop_id"] == b["crop_id"]
    assert len(result["groups"]) == 3
    assert {"tag": "hat", "count": 1} in result["tags"]
    s = result["summary"]
    assert s["skin_coverage"] == s["global_coverage"] == s["empty_ratio"] == 0.5


def test_disk_baselines_and_options(tmp_path, monkeypatch):
    from lora_studio.web import hardware

    with serve(create_app(projects=tmp_path, hardware_mock="24")) as host:

        def assess(model="moss", **params):
            return ok(
                write(
                    host + "/api/hardware",
                    {"model_id": model, "params": params},
                    "/assess",
                )
            )

        normal = assess()
        assert assess("qwen")["required_mib"] > normal["required_mib"]
        assert assess(mixed_precision="fp32")["required_mib"] > normal["required_mib"]
        assert assess(cache_latents=False)["required_mib"] > normal["required_mib"]
        monkeypatch.setattr(hardware, "disk", lambda path: 4095)
        blocked = assess()
        assert blocked["level"] == "error" and "缺 1 MiB" in str(blocked["reasons"])


def test_driver_output(monkeypatch):
    from lora_studio.web import hardware

    replies = iter(
        [
            "Demo, 555, 12288, 6144, 6144",
            "CUDA version : 12.5",
            r"C:\local\ComfyUI\python.exe, 6044" + "\n/usr/bin/python, [N/A]",
            "N/A",
        ]
    )
    monkeypatch.setattr(hardware, "smi", lambda *args: next(replies))
    device = hardware.gpu()
    assert device["cuda"] == "12.5"
    assert device["processes"] == [
        {"name": "ComfyUI", "used_mib": 6044},
        {"name": "python", "used_mib": None},
    ]
    assert hardware.gpu() is None


def test_repaired_project(api, tmp_path):
    root = tmp_path / "images"
    root.mkdir()
    Image.new("RGB", (1024, 512), "red").save(root / "image.png")
    p = ok(scan(api, ok(create(api, tmp_path / "demo")), root))["project"]
    src = f"/{p['id']}/sources/{p['items'][0]['source_id']}"
    ok(put(api, src, state(api + src), [crop()]))
    url = api + "/" + p["id"]
    before = state(url + "/diagnostics")
    assert before["summary"]["missing"] == 1
    ref = before["issues"][0]["targets"][0]
    labels = url + "/labels"
    ok(
        post(
            labels,
            state(labels),
            "save",
            edit={
                "crop_id": ref["crop_id"],
                "crop_version": ref["crop_version"],
                "texts": {"中": "hat"},
            },
        )
    )
    after = state(url + "/diagnostics")
    assert after["issues"] == [] and after["summary"]["passed"] == 1
    assert after["summary"]["global_coverage"] == 1


def test_uneven_groups_and_geometry(api, tmp_path):
    root = tmp_path / "images"
    picture(root / "A" / "one.png")
    picture(root / "B" / "two.png")
    Image.new("RGB", (1024, 64), "green").save(root / "A" / "one.png")
    p = ok(scan(api, ok(create(api, tmp_path / "demo")), root))["project"]
    for item in p["items"]:
        src = f"/{p['id']}/sources/{item['source_id']}"
        boxes = [crop()] if item["group"] == "A" else [crop(i / 8) for i in range(4)]
        ok(put(api, src, state(api + src), boxes))
    result = state(api + "/" + p["id"] + "/diagnostics")
    codes = {i["code"] for i in result["issues"]}
    assert {"imbalance", "aspect"} <= codes
    assert sorted(g["ratio"] for g in result["groups"]) == [0.2, 0.8]


def test_near_matches_form_one_group(api, tmp_path):
    root = tmp_path / "images"
    root.mkdir()
    for i in range(5):
        Image.new("RGB", (64, 64), (i, 0, 255)).save(root / f"{i}.png")
    p = ok(scan(api, ok(create(api, tmp_path / "demo")), root))["project"]
    report = state(api + "/" + p["id"] + "/diagnostics")
    near = [i for i in report["issues"] if i["code"] == "near_duplicate"]
    assert len(near) == 1 and len(near[0]["targets"]) == 5
    assert 0.9 < near[0]["similarity"] < 1
    targets = near[0]["targets"]
    assert len({t["source_version"] for t in targets}) == 5
    Image.new("RGB", (64, 64), "red").save(root / "4.png")
    edits = [{"id": targets[0]["item_id"], "excluded": True}]
    assert change(api, p, items=edits, comparison=targets).status_code == 409


def test_headroom_cannot_be_freed_beyond_capacity():
    from lora_studio.web.hardware import advise, simulated
    from lora_studio.web.workbench import builtin_models

    model = builtin_models()["moss"]
    result = advise(model, model.adapter.defaults(), simulated("8"), 8192)
    assert "建议再释放" not in str(result["reasons"])
    assert result["patch"]


@pytest.fixture
def comparison_project(api, tmp_path):
    root = tmp_path / "images"
    paths = {name: picture(root / name / "same.png") for name in "AB"}
    for path in paths.values():
        image = Image.new("RGB", (64, 64), "blue")
        image.paste("green", (32, 0, 64, 64))
        image.save(path)
    folder = tmp_path / "demo"
    p = ok(scan(api, ok(create(api, folder)), root))["project"]
    url = api + "/" + p["id"]
    for item in p["items"]:
        src = f"/{p['id']}/sources/{item['source_id']}"
        ok(put(api, src, state(api + src), [crop(), crop(0.5)]))
    pairs = [
        i["targets"]
        for i in state(url + "/diagnostics")["issues"]
        if i["code"] == "duplicate"
    ]
    assert len(pairs) == 3
    return state(url), paths, folder / "project.json", pairs


@pytest.mark.parametrize("by_crop", [False, True])
@pytest.mark.parametrize("changed", ["A", "B", "removed"])
def test_comparison_rejects_changed_bytes(api, comparison_project, by_crop, changed):
    p, paths, file, pairs = comparison_project
    targets = next(t for t in pairs if bool(t[0]["crop_id"]) == by_crop)
    selected = next(
        x
        for x in p["items"]
        if x["group"] == "B" and x["id"] in {t["item_id"] for t in targets}
    )
    if changed == "removed":
        paths["A"].unlink()
    else:
        Image.new("RGB", (64, 64), "red").save(paths[changed])
        if changed == "B":
            assert (
                ok(scan(api, p, paths["B"].parents[1]))["project"]["version"]
                == p["version"]
            )
    before = file.read_bytes()
    result = change(
        api, p, items=[{"id": selected["id"], "excluded": True}], comparison=targets
    )
    assert result.status_code == 409, result.text
    assert result.json()["detail"] in {"stale_source", "stale_crop"}
    assert file.read_bytes() == before


@pytest.mark.parametrize("kind", ["items", "sources"])
def test_versioned_thumbnail(api, comparison_project, kind):
    from hashlib import sha256
    from io import BytesIO

    p, paths, _, pairs = comparison_project
    item = next(x for x in p["items"] if x["group"] == "B" and x["region"][0] == 32)
    key = item["id"] if kind == "items" else item["source_id"]
    url = f"{api}/{p['id']}/{kind}/{key}/thumbnail"
    version = sha256(paths["B"].read_bytes()).hexdigest()
    query = {"source_version": version}
    image = Image.open(BytesIO(requests.get(url, params=query, timeout=5).content))
    assert image.size == ((32, 64) if kind == "items" else (64, 64))
    Image.new("RGB", (64, 64), "red").save(paths["B"])
    assert requests.get(url, params=query, timeout=5).status_code == 409
    assert requests.get(url, timeout=5).status_code == 200
    assert all(t["source_version"] == version for pair in pairs for t in pair)


@pytest.mark.parametrize("by_crop", [False, True])
def test_comparison_scope(api, comparison_project, by_crop):
    p, paths, file, pairs = comparison_project
    before = file.read_bytes()
    originals = [path.read_bytes() for path in paths.values()]
    targets = next(t for t in pairs if bool(t[0]["crop_id"]) == by_crop)
    included = {t["item_id"] for t in targets}
    sibling = next(x["id"] for x in p["items"] if x["id"] not in included)
    chosen = targets[0]["item_id"] if by_crop else sibling
    edits = [{"id": chosen, "excluded": True}]
    if by_crop:
        outside = [{"id": sibling, "excluded": True}]
        assert change(api, p, comparison=targets, items=outside).status_code == 422
        stale = [targets[0], dict(targets[1], crop_version="outdated")]
        result = change(api, p, comparison=stale, items=edits)
        assert result.status_code == 409 and result.json()["detail"] == "stale_crop"
    all_items = [{"id": x["id"], "excluded": True} for x in p["items"]]
    assert change(api, p, comparison=targets, items=all_items).status_code == 422
    assert change(api, p, comparison=targets[:1], items=edits).status_code == 422
    assert (
        change(api, p, comparison=targets, items=edits, name="other").status_code == 422
    )
    assert file.read_bytes() == before
    updated = ok(change(api, p, comparison=targets, items=edits))
    assert len(updated["items"]) == 4
    assert [x["id"] for x in updated["items"] if x["excluded"]] == [chosen]
    assert [path.read_bytes() for path in paths.values()] == originals
