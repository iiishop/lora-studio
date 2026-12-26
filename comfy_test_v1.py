"""用 v1 权重（janus_v1.safetensors）跑 8 皮肤 x 3 个新场景：prompt 只给 janus_azurlane + 皮肤词，不写服装。"""
import copy
import json
import time
import urllib.request
import uuid
from pathlib import Path
from PIL import Image

COMFY = "http://127.0.0.1:8188"
TEMPLATE_PNG = r"F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output/测试/绮真V4_00171_.png"
OUT_ROOT = Path("F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output")
LOG = Path("F:/Program/MossTrain/projects/20261220-105233-288552/inspect_v1_log.json")
LORA = "Character/MOSS/janus_v1.safetensors"

SKINS = ["j_witch", "j_dancer", "j_school", "j_default", "j_bunny", "j_maid", "j_wed", "j_swimming"]
SCENES = {
    "D": "standing in a cozy kitchen at night, stirring a pot on the stove, steam rising, warm lamp light, leaning slightly forward, a hanging shelf in the left foreground partially blocks her shoulder, depth of field",
    "E": "sitting on a subway seat by the window, resting her chin on one hand, looking out the window, evening city lights outside, a vertical metal pole and a standing passenger silhouette in the foreground partially covering the right side",
    "F": "crouching on a forest path in autumn, cupping a handful of fallen red maple leaves, looking up at the viewer, wind in the air, a large mossy rock in the foreground covering part of her legs, soft backlight through trees",
}


def req(path, data=None):
    url = COMFY + path
    if data is None:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.loads(r.read().decode("utf8"))
    body = json.dumps(data).encode("utf8")
    rq = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=60) as r:
        return json.loads(r.read().decode("utf8"))


def main():
    tpl = json.loads(Image.open(TEMPLATE_PNG).info["prompt"])
    log = json.loads(LOG.read_text("utf8")) if LOG.exists() else []
    done = {(e["skin"], e["scene"]) for e in log}
    seed0 = 2026122300
    for skin in SKINS:
        for sc, desc in SCENES.items():
            if (skin, sc) in done:
                continue
            g = copy.deepcopy(tpl)
            g["110"]["inputs"]["lora_data"] = g["110"]["inputs"]["lora_data"].replace(
                "Character/MOSS/janus.safetensors", LORA
            )
            g["6"]["inputs"]["text"] = (
                "masterpiece, highres, absurdres, newest, best quality,\n"
                f"1girl, janus_azurlane, {skin}, {desc}\n"
            )
            g["3"]["inputs"]["seed"] = seed0 + SKINS.index(skin) * 10 + "DEF".index(sc)
            g["9"]["inputs"]["filename_prefix"] = f"测试/巡检v1/{skin}_{sc}"
            t0 = time.time()
            pid = req("/prompt", {"prompt": g, "client_id": uuid.uuid4().hex})["prompt_id"]
            entry = None
            for _ in range(360):
                time.sleep(3)
                h = req("/history/" + pid)
                if pid in h and h[pid].get("outputs"):
                    imgs = h[pid]["outputs"].get("9", {}).get("images", [])
                    if imgs:
                        im = imgs[0]
                        p = OUT_ROOT / im.get("subfolder", "") / im["filename"]
                        entry = dict(skin=skin, scene=sc, prompt=g["6"]["inputs"]["text"], seed=g["3"]["inputs"]["seed"],
                                     path=str(p), secs=round(time.time() - t0))
                        break
            if entry is None:
                print("TIMEOUT", skin, sc, flush=True)
                continue
            log.append(entry)
            LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), "utf8")
            print(f"[{len(log)}/24] {skin} {sc} {entry['secs']}s {entry['path']}", flush=True)
    print("all done", flush=True)


if __name__ == "__main__":
    main()
