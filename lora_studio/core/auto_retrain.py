"""无界面自动重打标 + 训练：python lora_studio/core/auto_retrain.py [--no-train] [--workers 2] [--proj 路径]

分两段：
1. 用当前 api.json（视觉 API 模型、先验）把缺 cap_v 的条目重打标，逐条原子写回 project.json，可断点续跑。
2. 全校验（无缺失、词数、服装词覆盖）后设 label_line=True，从底模从头 prepare 并训练到设定步数。
日志写 <项目目录>/auto_retrain.log；最终结果写 <项目目录>/auto_result.json。
"""
import argparse
import concurrent.futures
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lora_studio import ROOT

from lora_studio.core import captions  # noqa: E402
from lora_studio.core import studio  # noqa: E402
from lora_studio.core import studio_core as core  # noqa: E402

MARK = "v6"
PROJ = ROOT / "projects" / "20261220-105233-288552" / "project.json"
API = ROOT / "projects" / "api.json"
CLOTH = re.compile(
    r"hair|twin|ponytail|braid|cap|hat|veil|tiara|headdress|dress|skirt|top|shirt|blouse|jacket|coat|"
    r"uniform|apron|leotard|bodysuit|bikini|swimsuit|stockings?|tights|pantyhose|thigh|socks?|boots?|shoes?|heels?|"
    r"wings?|ears|tail|garter|band|ribbon|bow|bra\b|panties|thong|underwear|lingerie|gloves?|collar|corset",
    re.I,
)

_lock = threading.Lock()
_stop = threading.Event()


def log(msg, path):
    line = f"[{datetime.datetime.now():%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(path, "a", encoding="utf8") as f:
        f.write(line + "\n")


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf8")
    os.replace(tmp, path)


def caption_stats(items, mode="中"):
    key = core.CAP_FIELDS.get(mode, "caption")
    texts = [it.get(key, "") for it in items]
    words = [len(t.split()) for t in texts]
    cloth = sum(1 for t in texts if CLOTH.search(t))
    return dict(
        n=len(items),
        missing=sum(1 for t in texts if not t.strip()),
        avg_words=round(sum(words) / max(1, len(words)), 1),
        min_words=min(words or [0]),
        max_words=max(words or [0]),
        cloth=cloth,
        cloth_ratio=round(cloth / max(1, len(texts)), 3),
    )


def retag(proj_path, api_path, workers, log_path, *, res):
    data = json.loads(proj_path.read_text(encoding="utf8"))
    api = json.loads(api_path.read_text(encoding="utf8"))
    cfg = data["config"]
    mode = cfg.get("caption_mode", "中")
    keys = core.fields_for(mode)
    kind = cfg.get("kind", "角色")

    items = data["items"]
    keys_all = core.fields_for(mode)
    todo = [it for it in items if it.get("cap_v") != MARK or any(not it.get(k, "").strip() for k in keys_all)]
    log(f"待打标 {len(todo)} / {len(items)}，模型 {api.get('model')} think={api.get('think', True)} workers={workers}", log_path)

    def one(it):
        if _stop.is_set():
            return False
        for attempt in range(1, 4):
            try:
                im = core.render(core.item_photo(it), it, res, output_res=max(res, 1024))
                prompt = studio.caption_prompt(cfg, it, api, keys)
                raw = captions.remote(im, kind, dict(api, instruction=prompt), "")
                result = captions.unpack_lengths(raw, keys)
                with _lock:
                    for k, v in result.items():
                        it[k] = v
                    it["cap_v"] = MARK
                    save(proj_path, data)
                return True
            except Exception as exc:  # noqa: BLE001
                log(f"  重试 {attempt}/3 {Path(it['path']).name}: {exc}", log_path)
                time.sleep(3 * attempt)
        return False

    done = 0
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {pool.submit(one, it): it for it in todo}
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            ok = fut.result()
            if not ok:
                it = futs[fut]
                log(f"  失败 {Path(it['path']).name}", log_path)
            if done % 10 == 0 or done == len(todo):
                el = time.time() - t0
                log(f"进度 {done}/{len(todo)}  用时 {el/60:.1f} 分  每张 {el/max(1,done):.1f}s", log_path)

    # 二轮顺序重试
    left = [it for it in items if it.get("cap_v") != MARK or any(not it.get(k, "").strip() for k in keys_all)]
    if left:
        log(f"二轮补打 {len(left)} 张", log_path)
        for it in left:
            if not one(it):
                log(f"  仍失败 {Path(it['path']).name}", log_path)

    stats = caption_stats(items, mode)
    log(f"打标统计 {stats}", log_path)
    left = stats["missing"]
    return data, stats, left


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--proj", default=str(PROJ))
    ap.add_argument("--api", default=str(API))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--no-train", action="store_true")
    ap.add_argument("--steps", type=int, default=7200)
    ap.add_argument("--every", type=int, default=600)
    ap.add_argument("--res", type=int, default=768)
    args = ap.parse_args()

    proj_path = Path(args.proj)
    home = proj_path.parent
    log_path = home / "auto_retrain.log"
    result_path = home / "auto_result.json"
    if not log_path.exists():
        log_path.write_text("", encoding="utf8")
    t_start = time.time()

    # 备份一次
    bak = home / "标注备份" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-auto") / "project.json"
    bak.parent.mkdir(parents=True, exist_ok=False)
    bak.write_text(proj_path.read_text(encoding="utf8"), encoding="utf8")
    log(f"备份 {bak}", log_path)

    data, stats, left = retag(proj_path, Path(args.api), args.workers, log_path, res=args.res)
    result = dict(stage="captioned", stats=stats, left=left, t_start=t_start)
    save(result_path, result)
    if left or stats["missing"]:
        log(f"中止：仍有 {left} 张缺标注", log_path)
        return 2
    if stats["cloth_ratio"] < 0.6 or stats["avg_words"] < 35 or stats["avg_words"] > 110:
        log(f"中止：打标异常 {stats}", log_path)
        return 3
    if stats["cloth_ratio"] < 0.85:
        log(f"注意：服装词覆盖只有 {stats['cloth_ratio']}", log_path)

    if args.no_train:
        log("仅打标模式结束", log_path)
        return 0

    # 卸载 Ollama 模型，把显存让给训练
    try:
        import requests

        model = json.loads(Path(args.api).read_text(encoding="utf8")).get("model", "")
        requests.post(
            "http://127.0.0.1:11434/api/generate",
            json={"model": model, "keep_alive": 0},
            timeout=30,
        )
        time.sleep(4)
        mem = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout.strip()
        log(f"已请求卸载 {model}，显存 {mem}", log_path)
    except Exception as exc:  # noqa: BLE001
        log(f"卸载 Ollama 模型失败（继续训练）：{exc}", log_path)

    # 重读（线程外已保存）
    data = json.loads(proj_path.read_text(encoding="utf8"))
    cfg = data["config"]
    cfg.update(
        label_line=True,
        steps=args.steps,
        every=args.every,
        res=args.res,
        weights="",
        resume="",
    )
    c = core.validate(dict(core.preset(cfg.get("kind", "角色"), len(data["items"])), **cfg))
    for k in ("label_line", "steps", "every", "res", "weights", "resume"):
        cfg[k] = c[k]
    for n, it in enumerate(data["items"]):
        try:
            core.training_lines(it, c)
        except ValueError as exc:
            log(f"中止：第 {n+1} 张 {exc}", log_path)
            return 4
    save(proj_path, data)

    run = home / "runs" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    log(f"导出并训练 → {run.name}，{len(data['items'])} 张，{c['steps']} 步", log_path)
    cmd = core.prepare(run, data["items"], c)
    core.save(run / "command.json", cmd)

    step_re = re.compile(r"^\s*steps:.*?\|\s*(\d+)/(\d+)")
    loss_re = re.compile(r"avr_loss=([^\]\s,]+)")
    step, loss = 0, ""
    t0 = time.time()
    last_log = t0
    with (run / "train.log").open("w", encoding="utf8") as out:
        proc = subprocess.Popen(
            cmd,
            cwd=core.SD,
            env=core.env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        for line in proc.stdout:
            out.write(line)
            out.flush()
            m = step_re.search(line)
            if m:
                step = int(m.group(1))
                v = loss_re.search(line)
                if v:
                    loss = v.group(1)
            now = time.time()
            if now - last_log >= 1800:
                last_log = now
                log(f"训练 {step}/{c['steps']} loss={loss} 用时 {(now-t0)/3600:.2f}h", log_path)
        code = proc.wait()
    if code:
        log(f"训练失败 退出码 {code}：\n{(run/'train.log').read_text(encoding='utf8', errors='replace')[-1200:]}", log_path)
        return 5

    rows = core.version_files(run)
    final = run / (c["name"] + ".safetensors")
    expected = set(core.versions(c["steps"], c["every"]))
    got = {s for s, _, _ in rows}
    ok = got == expected and final.exists()
    try:
        from safetensors import safe_open

        for s, p, _ in rows:
            with safe_open(p, framework="numpy") as f:
                if not f.keys() or int(f.metadata()["ss_steps"]) != s:
                    ok = False
                    log(f"权重校验失败 {p.name}", log_path)
    except Exception as exc:  # noqa: BLE001
        ok = False
        log(f"权重校验异常 {exc}", log_path)
    missing_prev = []
    for s in sorted(expected):
        try:
            core.verify_previews(run, c, s)
        except Exception as exc:  # noqa: BLE001
            missing_prev.append(f"{s}:{exc}")
    tail = (run / "train.log").read_text(encoding="utf8", errors="replace").strip().splitlines()[-1:]
    result = dict(
        stage="done" if ok else "verify_failed",
        ok=ok,
        run=str(run),
        final=str(final),
        steps=len(got),
        max_step=max(got) if got else 0,
        last_log=tail[-1] if tail else "",
        preview_issues=missing_prev[:5],
        caption=stats,
        minutes=round((time.time() - t_start) / 60, 1),
    )
    save(result_path, result)
    log(f"结束 {json.dumps(result, ensure_ascii=False)}", log_path)
    return 0 if ok else 6


if __name__ == "__main__":
    raise SystemExit(main())
