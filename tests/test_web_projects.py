import json
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests
from PIL import Image

from lora_studio.web.web_studio import create_app, serve


@pytest.fixture
def api(tmp_path):
    with serve(create_app(projects=tmp_path / "projects")) as url:
        yield url + "/api/projects"


def write(api, body, suffix="", method="POST"):
    return requests.request(
        method,
        api + suffix,
        json=body,
        headers={"Origin": api.split("/api/")[0]},
        timeout=10,
    )


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def create(api, folder, task="character"):
    return write(
        api,
        {
            "directory": str(folder),
            "name": "Demo",
            "task_type": task,
            "base_model": "moss",
            "trigger": "hero",
        },
    )


def change(api, p, **fields):
    return write(api, dict(version=p["version"], **fields), "/" + p["id"], "PATCH")


def scan(api, p, root):
    return write(
        api, {"version": p["version"], "directory": str(root)}, f"/{p['id']}/import"
    )


def picture(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), "blue").save(path)
    return path


def test_legacy_reopen_and_incremental(api, tmp_path):
    root = tmp_path / "source"
    img = picture(root / "red/a.png")
    old = tmp_path / "old"
    old.mkdir()
    file = old / "project.json"
    rows = [
        {
            "path": str(img),
            "region": [x, 0, x + 30, 40],
            "caption": "manual",
            "outfit": "custom",
            "extra": 42,
        }
        for x in (0, 30)
    ]
    data = {
        "config": {"kind": "角色", "trigger": "janus", "rank": 8, "private": "hidden"},
        "items": rows,
        "auto": False,
        "future": 1,
        "last_root": str(root),
        "folder_maps": {str(root).casefold(): {"red": "mapped"}},
    }
    file.write_text(json.dumps(data))
    p = ok(write(api, {"directory": str(old)}, "/open"))
    assert file.read_text() == json.dumps(data)
    assert "hidden" not in str(p)
    ids = [i["id"] for i in p["items"]]
    assert len(set(ids)) == 2
    picture(root / "red/b.png")
    result = ok(scan(api, p, root))
    assert (result["added"], result["duplicates"]) == (1, 1)
    with serve(create_app(projects=tmp_path / "projects")) as url:
        base = url + "/api/projects"
        assert ok(requests.get(base))["items"][0]["id"] == p["id"]
        fresh = ok(requests.get(base + "/" + p["id"]))
    assert fresh == result["project"]
    assert [i["id"] for i in fresh["items"][:2]] == ids
    assert [i["prefix"] for i in fresh["items"]] == ["janus, custom"] * 2 + [
        "janus, mapped"
    ]
    saved = json.loads(file.read_text())
    assert (
        saved["config"] == data["config"] and saved["future"] == 1 and not saved["auto"]
    )
    for row, original in zip(saved["items"], rows):
        assert row | original == row


@pytest.mark.parametrize("task", ["character", "style", "object", "clothing"])
def test_groups_and_edits(api, tmp_path, task):
    p = ok(create(api, tmp_path / "work", task))
    assert p["defaults"]["lr"] == ("5e-5" if task == "style" else "1e-4")
    root = tmp_path / "source"
    picture(root / "main.png")
    p = ok(scan(api, p, root))["project"]
    assert p["items"][0]["group"] == "main"
    picture(root / "_base/base.png")
    img = picture(root / "blue/hat+coat/deep/img.png")
    before = img.read_bytes()
    result = ok(scan(api, p, root))
    assert "deep" in result["warnings"]
    p = result["project"]
    assert [i["group"] for i in p["items"]] == ["shared", "shared", "blue"]
    item = p["items"][-1]
    assert item["parts"] == ["hat", "coat", "deep"]
    grouped = task in ("character", "clothing")
    assert item["prefix"] == ("hero, blue" if grouped else "hero")
    thumb = requests.get(api + f"/{p['id']}/items/{item['id']}/thumbnail")
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    p = ok(change(api, p, items=[{"id": item["id"], "shared": True, "excluded": True}]))
    picture(root / "blue/new.png")
    p = ok(scan(api, p, root))["project"]
    assert p["items"][2]["excluded"] and p["items"][2]["prefix"] == "hero"
    p = ok(change(api, p, items=[{"id": item["id"], "shared": False, "word": "sky"}]))
    assert p["items"][2]["prefix"] == ("hero, sky" if grouped else "hero")
    assert ok(scan(api, p, root))["project"]["items"] == p["items"]
    assert img.read_bytes() == before


def test_conflict_and_failure(api, tmp_path, monkeypatch):
    folder = tmp_path / "work"
    p = ok(create(api, folder))
    assert create(api, folder).status_code == 409
    assert requests.post(api, json={}).status_code == 403
    assert (
        requests.post(
            api, json={}, headers={"Origin": "http://localhost:1"}
        ).status_code
        == 403
    )
    root = tmp_path / "source"
    root.mkdir()
    assert scan(api, p, root).status_code == 422
    (root / "text.txt").touch()
    assert scan(api, p, root).status_code == 422
    picture(root / "red/a.png")
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: scan(api, p, root), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    p = ok(next(r for r in responses if r.ok))["project"]
    other = ok(create(api, tmp_path / "other"))
    assert (
        change(
            api, other, items=[{"id": p["items"][0]["id"], "excluded": True}]
        ).status_code
        == 404
    )
    file = folder / "project.json"
    before = file.read_bytes()
    (root / "bad.jpg").write_bytes(b"bad")
    assert scan(api, p, root).status_code == 422
    assert file.read_bytes() == before

    def fail(*args):
        raise OSError("unavailable")

    monkeypatch.setattr("os.replace", fail)
    assert change(api, p, name="new").status_code == 503
    assert file.read_bytes() == before


def test_group_mapping_and_metadata(api, tmp_path):
    p = ok(create(api, tmp_path / "work"))
    root = tmp_path / "source"
    picture(root / "blue/a.png")
    picture(root / "blue/b.png")
    p = ok(scan(api, p, root))["project"]
    a, b = p["items"]
    assert a["group_id"] == b["group_id"]
    p = ok(change(api, p, items=[{"id": a["id"], "word": "manual"}]))
    p = ok(change(api, p, groups=[{"id": b["group_id"], "word": "sky"}]))
    picture(root / "blue/c.png")
    p = ok(scan(api, p, root))["project"]
    assert [i["word"] for i in p["items"]] == ["manual", "sky", "sky"]
    p = ok(change(api, p, task_type="style", name="New", trigger="ink"))
    assert p["defaults"]["lr"] == "5e-5"
    assert {i["prefix"] for i in p["items"]} == {"ink"}
    assert ok(requests.get(api + "/" + p["id"])) == p
    assert change(api, p, base_model="missing").status_code == 422
    assert change(api, p, directory=str(root)).status_code == 422
    assert ok(change(api, p, base_model="sdxl"))["defaults"]["res"] == 1024


def test_external_edit_and_invalid_origin(api, tmp_path):
    folder = tmp_path / "work"
    p = ok(create(api, folder))
    file = folder / "project.json"
    raw = file.read_bytes() + b" "
    file.write_bytes(raw)
    assert change(api, p, trigger="new").status_code == 409
    assert file.read_bytes() == raw
    assert requests.post(api, json={}, headers={"Origin": "null"}).status_code == 403
    assert (
        requests.post(
            api, data="{}", headers={"Origin": api.split("/api/")[0]}
        ).status_code
        == 415
    )


def test_tk_duplicate_row_identity(api, tmp_path):
    folder = tmp_path / "work"
    p = ok(create(api, folder))
    picture(tmp_path / "src/a.png")
    p = ok(scan(api, p, tmp_path / "src"))["project"]
    file = folder / "project.json"
    data = json.loads(file.read_text())
    data["items"].append(dict(data["items"][0], region=[1, 2, 30, 40]))
    file.write_text(json.dumps(data))
    fresh = ok(requests.get(api + "/" + p["id"]))
    a, b = fresh["items"]
    assert a["id"] != b["id"]
    assert (
        ok(change(api, fresh, items=[{"id": b["id"], "excluded": True}]))["items"][0]
        == a
    )


def test_stale_after_undo_and_root_assignment(api, tmp_path):
    p = ok(create(api, tmp_path / "work"))
    root = tmp_path / "src"
    picture(root / "a.png")
    picture(root / "blue/b.png")
    p = ok(scan(api, p, root))["project"]
    a, _b = p["items"]
    assert a["shared"]
    assigned = ok(
        change(api, p, items=[{"id": a["id"], "shared": False, "word": "blue"}])
    )
    assert assigned["items"][0]["group"] == "blue"
    renamed = ok(change(api, assigned, name="New"))
    restored = ok(change(api, renamed, name="Demo"))
    assert restored["version"] != assigned["version"]
    assert change(api, assigned, name="stale").status_code == 409


def test_tk_roundtrip(api, tmp_path):
    from lora_studio.core import studio

    folder = tmp_path / "work"
    p = ok(create(api, folder, "object"))
    p = ok(change(api, p, base_model="sdxl"))
    picture(tmp_path / "src/a.png")
    p = ok(scan(api, p, tmp_path / "src"))["project"]
    w = studio.Studio(tmp_path / "tk")
    try:
        w.load(folder / "project.json")
        w.update()
        w.persist()
    finally:
        w.destroy()
    fresh = ok(requests.get(api + "/" + p["id"]))
    assert fresh["base_model"] == "sdxl"
    assert fresh["task_type"] == "object"
    assert fresh["items"] == p["items"]


@pytest.mark.parametrize(
    "same_root,manual", [(False, True), (True, True), (True, False), (False, False)]
)
def test_increment_preserves_root_assignment(api, tmp_path, same_root, manual):
    root = tmp_path / "flat"
    picture(root / "a.png")
    p = ok(scan(api, ok(create(api, tmp_path / "P")), root))["project"]
    i = p["items"][0]["id"]
    if manual:
        p = ok(change(api, p, items=[{"id": i, "word": "fire"}]))
    other = root if same_root else tmp_path / "other"
    picture(other / "blue/a.png")
    p = ok(scan(api, p, other))["project"]
    a, b = p["items"]
    assert b["prefix"] == "hero, blue"
    assert a["id"] == i
    assert (a["shared"], a["prefix"]) == (
        (False, "hero, fire") if manual else (same_root, "hero")
    )


@pytest.mark.parametrize("web_edit", [True, False])
@pytest.mark.parametrize("pause_first", [True, False])
def test_tk_edits_survive_public_toggle(api, tmp_path, web_edit, pause_first):
    from lora_studio.core import studio

    folder = tmp_path / "P"
    root = tmp_path / "src"
    picture(root / "blue/a.png")
    p = ok(scan(api, ok(create(api, folder)), root))["project"]
    j = p["items"][0]["id"]
    if web_edit:
        p = ok(change(api, p, items=[{"id": j, "word": "mint"}]))
    if pause_first:
        p = ok(change(api, p, items=[{"id": j, "shared": True}]))
    file = folder / "project.json"
    w = studio.Studio(tmp_path / "tk")
    try:
        w.load(file)
        w.update()
        w.tree.selection_set("0")
        w.apply_selection("silver", ["hat"], [])
        w.persist()
    finally:
        w.destroy()
    r = json.loads(file.read_text())["items"][0]
    assert (r["outfit"], r["parts"]) == ("silver", ["hat"])
    p = ok(write(api, {"directory": str(folder)}, "/open"))
    a = p["items"][0]
    assert a["shared"] is pause_first
    assert a["prefix"] == ("hero" if pause_first else "hero, silver")
    for flag in [False] if pause_first else [True, False]:
        p = ok(change(api, p, items=[{"id": j, "shared": flag}]))
        assert p["items"][0]["prefix"] == ("hero" if flag else "hero, silver")
    r = json.loads(file.read_text())["items"][0]
    assert (a["word"], a["parts"], r["outfit"], r["parts"]) == (
        "silver",
        ["hat"],
        "silver",
        ["hat"],
    )


def test_legacy_web_backups_do_not_override_active_tk_tags(api, tmp_path):
    folder = tmp_path / "work"
    root = tmp_path / "src"
    picture(root / "blue/a.png")
    p = ok(scan(api, ok(create(api, folder)), root))["project"]
    file = folder / "project.json"
    data = json.loads(file.read_text())
    data["items"][0].update(
        web_shared=False, web_word="blue", web_parts=[], outfit="silver", parts=["hat"]
    )
    file.write_text(json.dumps(data))
    fresh = ok(requests.get(api + "/" + p["id"]))
    a = fresh["items"][0]
    assert (a["word"], a["parts"]) == ("silver", ["hat"])
    renamed = ok(change(api, fresh, groups=[{"id": a["group_id"], "word": "ice"}]))
    assert renamed["items"][0]["prefix"] == "hero, silver"
    paused = ok(change(api, renamed, items=[{"id": a["id"], "shared": True}]))
    resumed = ok(change(api, paused, items=[{"id": a["id"], "shared": False}]))
    assert resumed["items"] == renamed["items"]


@pytest.mark.parametrize(
    "disk,expected",
    [
        (("", []), ("ice", ["coat"])),
        (("silver", []), ("silver", [])),
        (("", ["hat"]), ("", ["hat"])),
        (("blue", ["hat"]), ("blue", ["hat"])),
    ],
)
def test_paused_pair_survives_group_edit_and_rescan(api, tmp_path, disk, expected):
    folder, root = tmp_path / "project", tmp_path / "src"
    picture(root / "blue/coat/a.png")
    p = ok(scan(api, ok(create(api, folder)), root))["project"]
    a = p["items"][0]
    paused = ok(change(api, p, items=[{"id": a["id"], "shared": True}]))
    file = folder / "project.json"
    data = json.loads(file.read_bytes())
    row = data["items"][0]
    assert (row["outfit"], row["parts"]) == ("", [])
    row["outfit"], row["parts"] = disk
    file.write_text(json.dumps(data))
    before = file.read_bytes()
    fresh = ok(write(api, {"directory": str(folder)}, "/open"))
    assert (
        change(api, paused, items=[{"id": a["id"], "shared": False}]).status_code == 409
    )
    assert file.read_bytes() == before
    item = fresh["items"][0]
    assert (item["word"], item["parts"]) == (disk if any(disk) else ("blue", ["coat"]))
    renamed = ok(change(api, fresh, groups=[{"id": a["group_id"], "word": "ice"}]))
    rescanned = ok(scan(api, renamed, root))["project"]
    assert ok(requests.get(api + "/" + p["id"])) == rescanned
    item = rescanned["items"][0]
    assert item["shared"] and item["prefix"] == "hero"
    assert (item["word"], item["parts"]) == expected
    saved = json.loads(file.read_bytes())["items"][0]
    assert (saved["outfit"], saved["parts"]) == disk
    if any(disk):
        assert "web_word" not in saved and "web_parts" not in saved
    resumed = ok(change(api, rescanned, items=[{"id": a["id"], "shared": False}]))
    assert ok(write(api, {"directory": str(folder)}, "/open")) == resumed
    saved = json.loads(file.read_bytes())["items"][0]
    assert (saved["outfit"], saved["parts"]) == expected


@pytest.mark.parametrize("manual_parts", [None, [], ["pin"]])
def test_nested_base_uses_imported_parts(api, tmp_path, manual_parts):
    from lora_studio.core import binding

    folder, root = tmp_path / "project", tmp_path / "src"
    picture(root / "_base/hat+coat/a.png")
    project = ok(scan(api, ok(create(api, folder)), root))["project"]
    file = folder / "project.json"
    data = json.loads(file.read_bytes())
    data["config"]["role_mode"] = binding.ROLES[1]
    if manual_parts is not None:
        data["items"][0]["parts"] = manual_parts
    file.write_text(json.dumps(data))
    p = ok(write(api, {"directory": str(folder)}, "/open"))
    other = tmp_path / "other"
    picture(other / "red/a.png")
    p = ok(scan(api, p, other))["project"]
    assert not p["items"][0]["shared"]
    picture(root / "blue/a.png")
    p = ok(scan(api, p, root))["project"]
    a = p["items"][0]
    assert a["id"] == project["items"][0]["id"]
    assert a["shared"] is (manual_parts is None)
    assert a["prefix"] == ("hero, pin" if manual_parts else "hero")
    parts = ["hat", "coat"] if manual_parts is None else manual_parts
    assert a["parts"] == parts
    p = ok(change(api, p, items=[{"id": a["id"], "shared": False}]))
    p = ok(scan(api, p, root))["project"]
    assert ok(write(api, {"directory": str(folder)}, "/open")) == p
    assert not p["items"][0]["shared"]
    assert p["items"][0]["prefix"] == ", ".join(["hero", *parts])
    assert json.loads(file.read_bytes())["items"][0]["parts"] == parts
