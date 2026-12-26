import sys
from pathlib import Path

"""Opt-in single update, two same-seed samples on existing teapot check images."""

import json, subprocess, hashlib, datetime, urllib.request as u
from PIL import Image
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio_core as s
from safetensors import safe_open

if __name__ == "__main__":
    queue = json.load(
        u.build_opener(u.ProxyHandler({})).open("http://127.0.0.1:8188/queue", timeout=4)
    )
    assert not queue["queue_running"] and not queue["queue_pending"], "ComfyUI busy"
    free, load = map(
        int,
        subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free,utilization.gpu", "--format=csv,noheader,nounits"]
        )
        .decode()
        .split(","),
    )
    print("free MiB, GPU %", free, load, flush=True)
    assert free > 8200 and load < 30, "GPU busy"
    prev = s.ROOT / "checks/20261212-224453"
    old = prev / "studio_check.safetensors"
    digest = lambda p: hashlib.sha256(p.read_bytes()).digest()
    before = digest(old)
    cfg = s.preset("物件", 2)
    cfg.update(
        name="teapot_variants",
        weights=str(old),
        steps=1,
        every=2,
        rank=4,
        side=320,
        sample=4,
        lr="3e-5",
        trigger="teapot",
        prompt="on a kitchen counter",
        preview_groups="orange ceramic\nblue ceramic",
        negative="people, text",
    )
    items = [
        dict(s.ingest(f, "物件"), caption="on a kitchen counter", outfit="orange ceramic")
        for f in sorted((prev / "sample").glob("*.png"))
    ]
    assert len(items) == 2
    run = s.ROOT / "checks" / datetime.datetime.now().strftime("looks-%Y%m%d-%H%M%S")
    cmd = s.prepare(run, items, cfg)
    print(run, flush=True)
    with (run / "train.log").open("w", encoding="utf8") as out:
        code = subprocess.call(cmd, cwd=s.SD, env=s.env(), stdout=out, stderr=subprocess.STDOUT)
    logs = (run / "train.log").read_text("utf8", errors="replace")
    print([l for l in logs.splitlines() if "load network weights from" in l][:1])
    print("exit", code, logs[-540:])
    assert code == 0 and "load network weights from" in logs
    assert before == digest(old)
    p = run / "teapot_variants.safetensors"
    assert s.weight_info(p) == s.weight_info(old)
    with safe_open(p, framework="numpy") as f, safe_open(old, framework="numpy") as o:
        assert any((f.get_tensor(k) != o.get_tensor(k)).any() for k in f.keys())
        print("tensors", len(f.keys()), "updated, original unchanged")
    for i in range(2):
        img = s.sample_file(run, cfg["name"], 1, i)
        assert img and img.name.endswith("_42.png")
        with Image.open(img) as f:
            f.verify()
        with Image.open(img) as f:
            print(i, img.name, f.size)
            assert f.size == (320, 320)
    print("PASS")

