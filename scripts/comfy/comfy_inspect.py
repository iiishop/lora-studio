"""用 ComfyUI HTTP 接口批量跑皮肤巡检图：8 皮肤 x 3 场景（不同姿势/遮挡）。"""
import copy
import json
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from PIL import Image

COMFY = "http://127.0.0.1:8188"
TEMPLATE_PNG = r"F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output/测试/绮真V4_00171_.png"
OUT_ROOT = Path("F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output")
LOG = Path("F:/Program/MossTrain/projects/20261220-105233-288552/inspect_log.json")

SKINS = ["j_wc", "j_da", "j_sc", "j_de", "j_bn", "j_ma", "j_we", "j_sm"]
SCENES = {
    "A": "sitting on a wooden bench in a sunlit park, legs crossed, holding a paper cup near her lips with one hand, a large leafy branch in the foreground partially covers her left shoulder and arm, soft afternoon sunlight, depth of field",
    "B": "lying on her side on a white bed, propped on one elbow, looking at the viewer, a white blanket covers her legs from the knees down, morning window light, bedroom interior",
    "C": "standing on a rainy city street at night, seen from behind and turning her head to look back over her shoulder, holding a transparent umbrella that covers the top of her head and right shoulder, wet asphalt reflections, neon signs, bokeh",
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
    seed0 = 2026122200
    n = 0
    for skin in SKINS:
        for sc, desc in SCENES.items():
            if (skin, sc) in done:
                continue
            g = copy.deepcopy(tpl)
            # 新权重用新文件名加载，避开 ComfyUI 对同名 LoRA 的进程内缓存
            g["110"]["inputs"]["lora_data"] = g["110"]["inputs"]["lora_data"].replace(
                "Character/MOSS/janus.safetensors", "Character/MOSS/janus_v2.safetensors"
            )
            g["6"]["inputs"]["text"] = (
                "masterpiece, highres, absurdres, newest, best quality,\n"
                f"1girl, janus_azurlane, {skin}, {desc}\n"
            )
            g["3"]["inputs"]["seed"] = seed0 + SKINS.index(skin) * 10 + "ABC".index(sc)
            prefix = f"测试/巡检/{skin}_{sc}"
            g["9"]["inputs"]["filename_prefix"] = prefix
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
            n += 1
            print(f"[{len(log)}/24] {skin} {sc} {entry['secs']}s {entry['path']}", flush=True)
    print("all done", flush=True)


if __name__ == "__main__":
    main()
