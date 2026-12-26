"""对照：只留 janus_v2、关掉 pussy 与风格 LoRA，各跑一张 j_de / j_sm。"""
import copy, json, time, uuid, urllib.request
from PIL import Image

TEMPLATE_PNG = r"F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output/测试/绮真V4_00171_.png"
OUT_ROOT = "F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output"
COMFY = "http://127.0.0.1:8188"
jobs = [
    ("j_de_ctrl", "1girl, janus_azurlane, j_de, white frilled dress, light-blue twin-tails, golden crown with a red ribbon, standing on a rainy city street at night, holding a transparent umbrella, looking over her shoulder, neon signs, wet asphalt"),
    ("j_sm_ctrl", "1girl, janus_azurlane, j_sm, white two-piece bikini, bare midriff, sitting on a wooden bench in a sunlit park, holding a paper cup, leafy branch in foreground covering her left shoulder"),
]


def req(path, data=None):
    if data is None:
        with urllib.request.urlopen(COMFY + path, timeout=30) as r:
            return json.loads(r.read().decode("utf8"))
    rq = urllib.request.Request(COMFY + path, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=60) as r:
        return json.loads(r.read().decode("utf8"))


tpl = json.loads(Image.open(TEMPLATE_PNG).info["prompt"])
for name, text in jobs:
    g = copy.deepcopy(tpl)
    loras = json.loads(g["110"]["inputs"]["lora_data"])
    for e in loras:
        e["enabled"] = e["name"].endswith("/janus.safetensors")
        if e["enabled"]:
            e["name"] = e["name"].replace("/janus.safetensors", "/janus_v2.safetensors")
    g["110"]["inputs"]["lora_data"] = json.dumps(loras, ensure_ascii=False)
    g["6"]["inputs"]["text"] = "masterpiece, highres, absurdres, newest, best quality,\n" + text + "\n"
    g["3"]["inputs"]["seed"] = 777001 if name == "j_de_ctrl" else 777002
    g["9"]["inputs"]["filename_prefix"] = "测试/巡检/对照_" + name
    t0 = time.time()
    pid = req("/prompt", {"prompt": g, "client_id": uuid.uuid4().hex})["prompt_id"]
    for _ in range(200):
        time.sleep(3)
        h = req("/history/" + pid)
        imgs = h.get(pid, {}).get("outputs", {}).get("9", {}).get("images", [])
        if imgs:
            print(name, imgs[0]["filename"], round(time.time() - t0), "s", OUT_ROOT + "/" + imgs[0]["subfolder"] + "/" + imgs[0]["filename"], flush=True)
            break
