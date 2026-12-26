import sys
from pathlib import Path

import subprocess, datetime, os, requests
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio.core import studio_core as s

ss = requests.Session()
ss.trust_env = False
try:
    assert not ss.get("http://127.0.0.1:8188/prompt", timeout=2).json()["exec_info"][
        "queue_remaining"
    ], "ComfyUI busy"
except requests.ConnectionError:
    pass
free = int(
    subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"]
    ).strip()
)
print("free", free)
assert free > 8000, "VRAM busy"
c = s.preset("物件", 2)
c.update(
    name="studio_check",
    steps=3,
    every=2,
    rank=4,
    side=384,
    sample=10,
    prompt="An orange teapot on a wooden kitchen table, painted illustration, morning light.",
    negative="person, people, letters, watermark",
)
d = s.ROOT / "checks" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
items = [s.ingest(p, "物件") for p in sorted((s.ROOT / "data/smoke").glob("*.png"))[:2]]
cmd = s.prepare(d, items, c)
print(d, flush=True)
with (d / "train.log").open("w", encoding="utf8") as log:
    r = subprocess.run(cmd, cwd=s.SD, env=s.env(), stdout=log, stderr=subprocess.STDOUT)
print("trainer", r.returncode)
print((d / "train.log").read_text(encoding="utf8", errors="replace")[-1000:])
assert r.returncode == 0
from safetensors import safe_open

found = s.version_files(d)
print(found)
assert [i[0] for i in found] == [2, 3]
for step, p, img in found:
    with safe_open(p, framework="pt") as f:
        print(step, len(f.keys()), f.metadata()["ss_network_dim"], f.metadata()["ss_steps"])
    with s.Image.open(img) as im:
        im.verify()
    with s.Image.open(img) as im:
        print(im.size, im.getextrema())
