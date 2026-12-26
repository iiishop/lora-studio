"""j_school + underboob，同 D/E/F 三场景，v1 权重，其余 prompt 不变。"""
import copy, json, time, urllib.request, uuid
from pathlib import Path
from PIL import Image

COMFY = "http://127.0.0.1:8188"
TEMPLATE_PNG = r"F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output/测试/绮真V4_00171_.png"
OUT_ROOT = Path("F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output")
LOG = Path("F:/Program/MossTrain/projects/20261220-105233-288552/inspect_v1_school_ub_log.json")
LORA = "Character/MOSS/janus_v1.safetensors"
SCENES = {
    "D": "standing in a cozy kitchen at night, stirring a pot on the stove, steam rising, warm lamp light, leaning slightly forward, a hanging shelf in the left foreground partially blocks her shoulder, depth of field",
    "E": "sitting on a subway seat by the window, resting her chin on one hand, looking out the window, evening city lights outside, a vertical metal pole and a standing passenger silhouette in the foreground partially covering the right side",
    "F": "crouching on a forest path in autumn, cupping a handful of fallen red maple leaves, looking up at the viewer, wind in the air, a large mossy rock in the foreground covering part of her legs, soft backlight through trees",
}


def req(path, data=None):
    if data is None:
        with urllib.request.urlopen(COMFY + path, timeout=30) as r:
            return json.loads(r.read().decode("utf8"))
    rq = urllib.request.Request(COMFY + path, data=json.dumps(data).encode("utf8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=60) as r:
        return json.loads(r.read().decode("utf8"))


tpl = json.loads(Image.open(TEMPLATE_PNG).info["prompt"])
log = []
for i, (sc, desc) in enumerate(SCENES.items()):
    g = copy.deepcopy(tpl)
    g["110"]["inputs"]["lora_data"] = g["110"]["inputs"]["lora_data"].replace("Character/MOSS/janus.safetensors", LORA)
    g["6"]["inputs"]["text"] = (
        "masterpiece, highres, absurdres, newest, best quality,\n"
        f"1girl, janus_azurlane, j_school, underboob, {desc}\n"
    )
    g["3"]["inputs"]["seed"] = 2026122400 + i
    g["9"]["inputs"]["filename_prefix"] = f"测试/巡检v1ub/j_school_ub_{sc}"
    t0 = time.time()
    pid = req("/prompt", {"prompt": g, "client_id": uuid.uuid4().hex})["prompt_id"]
    for _ in range(150):
        time.sleep(3)
        h = req("/history/" + pid)
        if pid in h and h[pid].get("outputs"):
            imgs = h[pid]["outputs"].get("9", {}).get("images", [])
            if imgs:
                p = OUT_ROOT / imgs[0].get("subfolder", "") / imgs[0]["filename"]
                log.append(dict(skin="j_school", scene=sc, prompt=g["6"]["inputs"]["text"], seed=g["3"]["inputs"]["seed"], path=str(p), secs=round(time.time() - t0)))
                LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), "utf8")
                print(f"[{len(log)}/3] {sc} {log[-1]['secs']}s {p}", flush=True)
                break
    else:
        print("TIMEOUT", sc, flush=True)
print("all done", flush=True)
