"""v1 权重，白底全身立绘。python comfy_tachie.py <round>  每皮肤 1 张。
round=1 只用两个触发词 + 立绘场景词；round>=2 从 prompts_tachie.json 读每皮肤的追加词（尽量少）。"""
import copy, json, sys, time, urllib.request, uuid
from pathlib import Path
from PIL import Image

COMFY = "http://127.0.0.1:8188"
TEMPLATE_PNG = r"F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output/测试/绮真V4_00171_.png"
OUT_ROOT = Path("F:/Program/ComfyUI-aki-v1.4/ComfyUI-aki-v1.4/output")
PROJ = Path("F:/Program/MossTrain/projects/20261220-105233-288552")
LORA = "Character/MOSS/janus_v1.safetensors"
SKINS = ["j_witch", "j_dancer", "j_school", "j_default", "j_bunny", "j_maid", "j_wed", "j_swimming"]
BASE = "masterpiece, highres, absurdres, newest, best quality,\n1girl, janus_azurlane, {skin}, full body, standing, white background, simple background, looking at viewer\n"
EXTRA = PROJ / "tachie_extra.json"  # {"j_witch": "cat ears, bat wings", ...}


def req(path, data=None):
    if data is None:
        with urllib.request.urlopen(COMFY + path, timeout=30) as r:
            return json.loads(r.read().decode("utf8"))
    rq = urllib.request.Request(COMFY + path, data=json.dumps(data).encode("utf8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=60) as r:
        return json.loads(r.read().decode("utf8"))


def main():
    rnd = sys.argv[1] if len(sys.argv) > 1 else "1"
    only = sys.argv[2:] or SKINS
    extra = json.loads(EXTRA.read_text("utf8")) if EXTRA.exists() and rnd != "1" else {}
    log_path = PROJ / f"tachie_r{rnd}_log.json"
    log = json.loads(log_path.read_text("utf8")) if log_path.exists() else []
    done = {e["skin"] for e in log}
    tpl = json.loads(Image.open(TEMPLATE_PNG).info["prompt"])
    seed0 = 2026122500 + int(rnd) * 100
    for skin in SKINS:
        if skin not in only or skin in done:
            continue
        g = copy.deepcopy(tpl)
        g["110"]["inputs"]["lora_data"] = g["110"]["inputs"]["lora_data"].replace("Character/MOSS/janus.safetensors", LORA)
        head, tail = BASE.split("{skin}")
        add = extra.get(skin, "")
        text = head + skin + ((", " + add) if add else "") + tail
        g["6"]["inputs"]["text"] = text
        g["3"]["inputs"]["seed"] = seed0 + SKINS.index(skin)
        g["9"]["inputs"]["filename_prefix"] = f"测试/立绘/r{rnd}/{skin}"
        t0 = time.time()
        pid = req("/prompt", {"prompt": g, "client_id": uuid.uuid4().hex})["prompt_id"]
        for _ in range(150):
            time.sleep(3)
            h = req("/history/" + pid)
            if pid in h and h[pid].get("outputs"):
                imgs = h[pid]["outputs"].get("9", {}).get("images", [])
                if imgs:
                    p = OUT_ROOT / imgs[0].get("subfolder", "") / imgs[0]["filename"]
                    log.append(dict(skin=skin, round=int(rnd), extra=add, prompt=text, seed=g["3"]["inputs"]["seed"], path=str(p), secs=round(time.time() - t0)))
                    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), "utf8")
                    print(f"[r{rnd} {len(log)}/{len(only)}] {skin} {log[-1]['secs']}s {p}", flush=True)
                    break
        else:
            print("TIMEOUT", skin, flush=True)
    print("all done", flush=True)


if __name__ == "__main__":
    main()
