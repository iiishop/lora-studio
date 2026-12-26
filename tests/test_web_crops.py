import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from uuid import uuid4

import pytest
import requests
from PIL import Image

from test_web_projects import change, create, ok, scan, write

pytest_plugins = ["test_web_projects"]


def setup_frame(api, tmp_path, legacy=False):
    path = tmp_path / "source/view.png"
    path.parent.mkdir()
    im = Image.new("RGB", (40, 80), "red")
    im.paste("blue", (0, 0, 40, 40))
    exif = Image.Exif()
    exif[274] = 6
    im.save(path, exif=exif)
    folder = tmp_path / "demo"
    p = ok(scan(api, ok(create(api, folder)), path.parent))["project"]
    if legacy:
        file = folder / "project.json"
        data = json.loads(file.read_bytes())
        row = data["items"][0]
        row.update(caption="reviewed", outfit="summer")
        for key in list(row):
            if key.startswith("web_"):
                del row[key]
        file.write_text(json.dumps(data))
        p = ok(requests.get(api + "/" + p["id"]))
    src = f"/{p['id']}/sources/{p['items'][0]['source_id']}"
    return src, path, ok(requests.get(api + src))


def crop(x=0):
    return {
        "crop_id": str(uuid4()),
        "box": [x, 0, x + 0.5, 1],
        "ratio": "原比例",
        "res": 256,
    }


def put(api, src, frame, crops, **extra):
    return write(
        api,
        dict(
            version=frame["version"],
            source_version=frame["source_version"],
            crops=crops,
            **extra,
        ),
        src + "/crops",
        "PUT",
    )


def sample(api, src, c, target="vision"):
    return requests.get(
        api + src.split("/sources")[0] + "/crops/" + c["crop_id"] + "/image",
        params={"target": target, "crop_version": c["crop_version"]},
    )


def test_order_pixels_reopen_and_delete(api, tmp_path):
    from lora_studio.core import studio

    src, path, frame = setup_frame(api, tmp_path)
    before = path.read_bytes()
    assert not frame["crops"] and (frame["width"], frame["height"]) == (80, 40)
    a, b = crop(), crop(0.5)
    saved = ok(put(api, src, frame, [a, b]))
    assert put(api, src, frame, []).status_code == 409
    frame = saved["frame"]
    first, second = frame["crops"]
    for c, color in [(first, (255, 0, 0)), (second, (0, 0, 255))]:
        for target in ("train", "blip", "vision"):
            response = sample(api, src, c, target)
            assert response.headers["Cache-Control"] == "no-store"
            im = Image.open(BytesIO(response.content))
            assert im.size == ((1024,) * 2 if target == "vision" else (256,) * 2)
            assert im.getcolors() == [(im.width * im.height, color)]
    assert sample(api, src, first, "other").status_code == 422
    frame = ok(put(api, src, frame, [b, a]))["frame"]
    assert frame["crops"] == [second, first]
    w = studio.Studio(tmp_path / "tk")
    try:

        def roundtrip():
            w.load(tmp_path / "demo/project.json")
            w.update()
            w.persist()
            return ok(requests.get(api + src))

        frame = roundtrip()
        assert frame["crops"] == [second, first]
        assert not ok(put(api, src, frame, []))["frame"]["crops"]
        assert not roundtrip()["crops"]
        assert sample(api, src, first).status_code == 404
    finally:
        w.destroy()
    assert path.read_bytes() == before


def test_legacy_choice_and_copy(api, tmp_path):
    src, _, frame = setup_frame(api, tmp_path, True)
    (old,) = frame["crops"]
    assert old["legacy_full"] and old["has_results"]
    original = {k: old[k] for k in crop()}
    new = dict(crop(), from_id=old["crop_id"])
    assert put(api, src, frame, [new]).status_code == 422
    assert put(api, src, frame, [new], legacy_action="replace").status_code == 422
    saved = ok(put(api, src, frame, [original, new], legacy_action="keep"))
    a, b = saved["project"]["items"]
    assert a["legacy_full"] and a["has_results"] and not b["has_results"]
    assert b["word"] == "summer"
    saved = ok(
        put(
            api,
            src,
            saved["frame"],
            [new],
            legacy_action="replace",
            confirm_delete=True,
        )
    )
    assert len(saved["frame"]["crops"]) == 1


def test_stale_excluded_and_invalid(api, tmp_path):
    src, path, f = setup_frame(api, tmp_path)
    c = crop()
    for bad in [
        {"box": [0, 0, 0, 1]},
        {"box": [-1, 0, 1, 1]},
        {"res": 257},
        {"path": str(path)},
    ]:
        assert put(api, src, f, [c | bad]).status_code == 422
    assert put(api, src, f, [c, c]).status_code == 422
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: put(api, src, f, [c]), range(2)))
    assert sorted(r.status_code for r in results) == [200, 409]
    f = ok(requests.get(api + src))
    (old,) = f["crops"]
    saved = ok(put(api, src, f, [dict(c, box=[0, 0, 1, 1], ratio="1:1")]))
    (new,) = saved["frame"]["crops"]
    assert new["effective_box"] == [0.25, 0, 0.75, 1]
    assert sample(api, src, old).status_code == 409
    ok(change(api, saved["project"], items=[{"id": new["item_id"], "excluded": True}]))
    assert sample(api, src, new).status_code == 409
    path.write_bytes(path.read_bytes() + b"x")
    assert (
        requests.get(
            api + src + "/image", params={"source_version": f["source_version"]}
        ).status_code
        == 409
    )
    original = path.rename(tmp_path / "other.png")
    path.symlink_to(original)
    assert requests.get(api + src + "/thumbnail").status_code == 404


def test_real_window_event_does_not_run_script_on_ui_thread(monkeypatch):
    import threading

    import webview
    from webview.window import Window

    from lora_studio.web.web_studio import desktop

    url = "http://127.0.0.1:8888"
    window = Window("main", "Test", url)
    monkeypatch.setattr(webview, "create_window", lambda *a, **kw: window)
    monkeypatch.setattr(webview, "start", lambda: None)
    monkeypatch.setattr(window, "get_current_url", lambda: url + "/")
    called = threading.Event()
    threads = []

    def script(js):
        threads.append(threading.current_thread())
        called.set()

    monkeypatch.setattr(window, "run_js", script)
    desktop(url)
    window._functions["enable_close_guard"]()
    assert window.events.closing.set()
    assert called.wait(2)
    assert threads[0] is not threading.current_thread()


def test_source_scope_and_stale_files(api, tmp_path):
    src, path, f = setup_frame(api, tmp_path)
    res = requests.get(
        api + src + "/image", params={"source_version": f["source_version"]}
    )
    assert Image.open(BytesIO(res.content)).size == (80, 40)
    thumb = requests.get(api + src + "/thumbnail")
    assert thumb.headers["content-type"] == "image/jpeg"
    assert requests.get(api + src + "/%2e%2e%2fother/thumbnail").status_code == 404
    c = crop()
    result = ok(put(api, src, f, [c]))
    (first,) = result["frame"]["crops"]
    path.write_bytes(path.read_bytes() + b"changed")
    assert sample(api, src, first).status_code == 409
    assert put(api, src, result["frame"], []).status_code == 409
    path.unlink()
    assert sample(api, src, first).status_code == 404


def test_same_filename_different_sources_and_final_pixels(api, tmp_path):
    src, path, f = setup_frame(api, tmp_path)
    other = path.parent / "other" / path.name
    other.parent.mkdir()
    Image.new("RGB", (80, 40), "yellow").save(other)
    p = ok(requests.get(api + src.split("/sources")[0]))
    p = ok(scan(api, p, path.parent))["project"]
    a, b = p["items"]
    assert a["source_id"] != b["source_id"]
    f = ok(requests.get(api + src))
    c = dict(crop(), box=[0, 0, 1, 1], ratio="1:1")
    saved = ok(put(api, src, f, [c]))
    (first,) = saved["frame"]["crops"]
    assert saved["project"]["items"][1] == b
    second = f"/{p['id']}/sources/{b['source_id']}"
    assert put(api, second, ok(requests.get(api + second)), [c]).status_code == 422
    expected = Image.new("RGB", (40, 40), "red")
    expected.paste("blue", (20, 0, 40, 40))
    for target, side in [("vision", 1024), ("train", 256)]:
        im = Image.open(BytesIO(sample(api, src, first, target).content))
        assert (
            im.tobytes()
            == expected.resize((side, side), Image.Resampling.LANCZOS).tobytes()
        )
    saved = ok(put(api, src, saved["frame"], [dict(c, res=768)]))
    assert sample(api, src, first).status_code == 409
    assert saved["frame"]["crops"][0]["train"] == [768, 768]


def test_tk_copied_rows_keep_distinct_identity(api, tmp_path):
    src, _, f = setup_frame(api, tmp_path)
    saved = ok(put(api, src, f, [crop()]))
    file = tmp_path / "demo/project.json"
    data = json.loads(file.read_bytes())
    (row,) = data["items"]
    data["items"].append(dict(row, region=[40, 0, 80, 40]))
    file.write_text(json.dumps(data))
    f = ok(requests.get(api + src))
    a, b = f["crops"]
    assert a == saved["frame"]["crops"][0]
    assert a["crop_id"] != b["crop_id"]
    assert sample(api, src, b).status_code == 200


@pytest.mark.parametrize("excluded", [True, False])
def test_undo_preserves_crop_assignment_atomically(api, tmp_path, excluded):
    src, _, frame = setup_frame(api, tmp_path)
    a, b, c = crop(), crop(0.25), crop(0.5)
    project = ok(put(api, src, frame, [a, b, c]))["project"]
    first, middle, _ = project["items"]
    ok(
        change(
            api,
            project,
            items=[
                {
                    "id": first["id"],
                    "excluded": not excluded,
                    "shared": excluded,
                    "word": "first",
                },
                {
                    "id": middle["id"],
                    "excluded": excluded,
                    "shared": not excluded,
                    "word": "second",
                },
            ],
        )
    )
    file = tmp_path / "demo/project.json"
    data = json.loads(file.read_bytes())
    data["items"][1].update(caption="removed annotation", caption_long="removed long")
    file.write_text(json.dumps(data))
    frame = ok(requests.get(api + src))
    before = frame["crops"][1]
    expected = 409 if excluded else 200
    assert sample(api, src, before).status_code == expected
    deleted = ok(put(api, src, frame, [a, c], confirm_delete=True))
    assert sample(api, src, before).status_code == 404
    assert "removed annotation" not in file.read_text()
    restored = ok(put(api, src, deleted["frame"], [a, b, c]))
    item = restored["project"]["items"][1]
    assert item["excluded"] is excluded
    assert item["shared"] is not excluded
    assert item["word"] == "second"
    assert not item["has_results"]
    assert "removed long" not in file.read_text()
    after = restored["frame"]["crops"][1]
    assert after["crop_id"] == b["crop_id"]
    assert after["crop_version"] != before["crop_version"]
    assert after["excluded"] is excluded
    assert sample(api, src, after).status_code == expected
    reopened = ok(write(api, {"directory": str(file.parent)}, "/open"))
    assert reopened["items"][1] == item
    saved = ok(requests.get(api + src))["crops"][1]
    for target in ("vision", "blip", "train"):
        assert sample(api, src, saved, target).status_code == expected


def test_undo_scoped_to_source_and_distinct_from_copy(api, tmp_path):
    src, path, frame = setup_frame(api, tmp_path)
    a, b = crop(), crop(0.5)
    p = ok(put(api, src, frame, [a, b]))["project"]
    p = ok(
        change(
            api,
            p,
            items=[{"id": p["items"][1]["id"], "word": "second", "excluded": True}],
        )
    )
    other = path.parent / "other" / path.name
    other.parent.mkdir()
    other.write_bytes(path.read_bytes())
    p = ok(scan(api, p, path.parent))["project"]
    second = f"/{p['id']}/sources/{p['items'][-1]['source_id']}"
    deleted = ok(put(api, src, ok(requests.get(api + src)), []))
    assert put(api, second, ok(requests.get(api + second)), [b]).status_code == 422
    restored = ok(put(api, src, deleted["frame"], [b, a]))
    assert restored["project"]["items"][0]["word"] == "second"
    assert restored["frame"]["crops"][0]["excluded"]
    deleted = ok(put(api, src, restored["frame"], [a]))
    copy = dict(crop(0.5), from_id=a["crop_id"])
    new = ok(put(api, src, deleted["frame"], [a, copy]))
    assert not new["frame"]["crops"][1]["excluded"]
    assert new["project"]["items"][1]["word"] == ""
    again = ok(put(api, src, new["frame"], [a, copy, b]))
    assert again["frame"]["crops"][2]["excluded"]
    assert again["project"]["items"][2]["word"] == "second"


def assigned_crops(api, tmp_path, excluded):
    src, _, frame = setup_frame(api, tmp_path)
    a, b, c = crop(), crop(0.25), crop(0.5)
    original = [a, b, c]
    project = ok(put(api, src, frame, original))["project"]
    first, middle, _ = project["items"]
    ok(
        change(
            api,
            project,
            items=[
                {
                    "id": first["id"],
                    "word": "first",
                    "shared": excluded,
                    "excluded": not excluded,
                },
                {
                    "id": middle["id"],
                    "word": "second",
                    "shared": not excluded,
                    "excluded": excluded,
                },
            ],
        )
    )
    file = tmp_path / "demo/project.json"
    data = json.loads(file.read_bytes())
    data["items"][1]["caption"] = "reviewed"
    file.write_text(json.dumps(data))
    frame = ok(requests.get(api + src))
    return src, file, frame, original


@pytest.mark.parametrize("excluded", [True, False])
@pytest.mark.parametrize("mode", ["serial", "batched", "undo"])
def test_copy_chain_assignment(api, tmp_path, excluded, mode):
    src, file, frame, original = assigned_crops(api, tmp_path, excluded)
    a, b, c = original
    copies = []
    parent = b
    for _ in range(3):
        parent = dict(crop(0.25), from_id=parent["crop_id"])
        copies.append(parent)
    if mode == "undo":
        frame = ok(put(api, src, frame, [a, c], confirm_delete=True))["frame"]
    else:
        for n in range(1, 4 if mode == "serial" else 2):
            frame = ok(put(api, src, frame, original + copies[:n]))["frame"]
    # The last child precedes both its parent and the original in the PUT.
    ordered = [a, *reversed(copies), c, b]
    saved = ok(put(api, src, frame, ordered))
    reopened = ok(write(api, {"directory": str(file.parent)}, "/open"))
    assert reopened["items"] == saved["project"]["items"]
    assert len({row["id"] for row in reopened["items"]}) == 6
    crops = ok(requests.get(api + src))["crops"]
    assert [row["crop_id"] for row in crops] == [row["crop_id"] for row in ordered]
    for i in (1, 2, 3, 5):
        row = reopened["items"][i]
        assert row["word"] == "second" and row["shared"] is not excluded
        assert row["excluded"] is excluded
        assert row["has_results"] == (i == 5 and mode != "undo")
        for target in ("vision", "blip", "train"):
            assert sample(api, src, crops[i], target).status_code == (
                409 if excluded else 200
            )


def test_invalid_copy_graph_is_atomic(api, tmp_path):
    src, path, frame = setup_frame(api, tmp_path)
    a, b = crop(), crop(0.5)
    p = ok(put(api, src, frame, [a, b]))["project"]
    other = path.parent / "other" / path.name
    other.parent.mkdir()
    other.write_bytes(path.read_bytes())
    p = ok(scan(api, p, path.parent))["project"]
    second = f"/{p['id']}/sources/{p['items'][-1]['source_id']}"
    foreign = crop()
    ok(put(api, second, ok(requests.get(api + second)), [foreign]))
    frame = ok(requests.get(api + src))
    file = tmp_path / "demo/project.json"
    before = file.read_bytes()
    x, y = crop(), crop()
    for invalid in [
        [dict(x, from_id=str(uuid4()))],
        [dict(x, from_id=foreign["crop_id"])],
        [dict(x, from_id=x["crop_id"])],
        [dict(x, from_id=y["crop_id"]), dict(y, from_id=x["crop_id"])],
        [dict(b, from_id=x["crop_id"]), dict(x, from_id=b["crop_id"])],
    ]:
        response = put(api, src, frame, [a, crop(), *invalid])
        assert response.status_code == 422
        assert response.json()["detail"] == "invalid_origin_crop"
        assert file.read_bytes() == before


def test_copy_before_new_parent_keeps_pending_caption_on_parent(api, tmp_path):
    src, _, _ = setup_frame(api, tmp_path)
    file = tmp_path / "demo/project.json"
    data = json.loads(file.read_bytes())
    data["items"][0].update(caption="source note", outfit="second", web_excluded=True)
    file.write_text(json.dumps(data))
    frame = ok(requests.get(api + src))
    parent = crop()
    child = dict(crop(), from_id=parent["crop_id"])
    saved = ok(put(api, src, frame, [child, parent]))
    copy, original = saved["project"]["items"]
    assert original["has_results"] and not copy["has_results"]
    assert copy["excluded"] and copy["word"] == "second"


@pytest.mark.parametrize("excluded", [True, False])
@pytest.mark.parametrize("saves", range(8), ids=lambda n: f"save-{n:03b}")
def test_deleted_origin_save_boundaries(api, tmp_path, excluded, saves):
    src, file, frame, (a, b, c) = assigned_crops(api, tmp_path, excluded)
    d = dict(crop(0.25), from_id=b["crop_id"])
    # Each bit enables a separate save after delete, undo or copy respectively.
    for bit, rows in [(4, [a, c]), (2, [a, b, c]), (1, [a, b, c, d])]:
        if saves & bit:
            frame = ok(put(api, src, frame, rows, confirm_delete=True))["frame"]
    if saves & 1:
        d.pop("from_id")  # D already persisted.
    ok(put(api, src, frame, [a, c, d], confirm_delete=True))
    reopened = ok(write(api, {"directory": str(file.parent)}, "/open"))
    assert [i["crop_id"] for i in reopened["items"]] == [
        r["crop_id"] for r in (a, c, d)
    ]
    copy = reopened["items"][2]
    assert copy["word"] == "second" and copy["shared"] is not excluded
    assert copy["excluded"] is excluded and not copy["has_results"]
    saved = ok(requests.get(api + src))["crops"][2]
    for target in ("vision", "blip", "train"):
        assert sample(api, src, saved, target).status_code == (409 if excluded else 200)


def test_deleted_origin_read_only_until_restore(api, tmp_path):
    src, file, frame, (a, b, c) = assigned_crops(api, tmp_path, True)
    original = frame["crops"][1]
    frame = ok(put(api, src, frame, [a, c], confirm_delete=True))["frame"]

    def history():
        return json.loads(file.read_bytes())["config"]["workflow"]["workbench"][
            "deleted_crops"
        ]

    before = history()
    d = dict(crop(), from_id=b["crop_id"])
    e = dict(crop(), from_id=d["crop_id"])
    copied = ok(put(api, src, frame, [a, c, e, d]))
    assert history() == before and b["crop_id"] in before
    assert sample(api, src, original).status_code == 404
    for item in copied["project"]["items"][2:]:
        assert item["excluded"] and item["word"] == "second" and not item["has_results"]
    restored = ok(put(api, src, copied["frame"], [a, b, c, e, d]))
    assert b["crop_id"] not in history()
    item = restored["project"]["items"][1]
    assert item["excluded"] and item["word"] == "second" and not item["has_results"]
    assert restored["frame"]["crops"][1]["crop_version"] != original["crop_version"]


def test_foreign_deleted_origin_rejects_whole_batch(api, tmp_path):
    src, path, frame = setup_frame(api, tmp_path)
    a, b = crop(), crop(0.5)
    p = ok(put(api, src, frame, [a, b]))["project"]
    other = path.parent / "other" / path.name
    other.parent.mkdir()
    other.write_bytes(path.read_bytes())
    p = ok(scan(api, p, path.parent))["project"]
    second = f"/{p['id']}/sources/{p['items'][-1]['source_id']}"
    ok(put(api, src, ok(requests.get(api + src)), [a]))
    frame = ok(requests.get(api + second))
    file = tmp_path / "demo/project.json"
    before = file.read_bytes()
    response = put(api, second, frame, [crop(), dict(crop(), from_id=b["crop_id"])])
    assert (
        response.status_code == 422
        and response.json()["detail"] == "invalid_origin_crop"
    )
    assert file.read_bytes() == before
