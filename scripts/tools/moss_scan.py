from pathlib import Path
import json
from safetensors import safe_open


def inspect_base(path):
    with safe_open(str(path), framework="numpy") as f:
        keys = set(f.keys())
        prefix = next(
            (
                p
                for p in ("", "model.diffusion_model.", "diffusion_model.")
                if p + "final_linear_video.weight" in keys
            ),
            None,
        )
        if prefix is None:
            return None

        def check(k, shape):
            return prefix + k in keys and f.get_slice(prefix + k).get_shape() == shape

        if not check("final_linear_video.weight", [128, 3072]):
            return None
        for i in range(42):
            layer = f"layers.{i}.proj."
            shapes = {"ffn_down": [3072, 8192], "ffn_up_gate": [16384, 3072], "o": [3072, 3072]}
            if prefix + layer + "qkv.weight" in keys:
                shapes["qkv"] = [9216, 3072]
            else:
                shapes.update({k: [3072, 3072] for k in "qkv"})
            for part, shape in shapes.items():
                name = layer + part
                if not check(name + ".weight", shape):
                    return "缺少或不匹配：" + name
                dtype = f.get_slice(prefix + name + ".weight").get_dtype()
                if dtype in ("F16", "BF16", "F32"):
                    continue
                q = prefix + name + ".comfy_quant"
                if dtype != "I8" or q not in keys or not check(name + ".weight_scale", [shape[0], 1]):
                    return "不支持的量化格式 " + dtype
                reader = f.get_slice(q)
                if (
                    reader.get_dtype() != "U8"
                    or len(reader.get_shape()) != 1
                    or reader.get_shape()[0] > 4096
                ):
                    return "异常量化描述"
                raw = f.get_tensor(q).tobytes()
                if not any(raw):
                    return "comfy_quant 全为零，无法读取量化信息"
                spec = json.loads(raw)
                if spec.get("format") != "int8_tensorwise" or spec.get("convrot") is not True:
                    return "非 ConvRot INT8，训练器不支持"
        return "OK"


def discover_bases(roots, aliases):
    found = {}
    excluded = {}
    seen = set()
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.safetensors")):
            try:
                path = path.resolve()
                if path in seen:
                    continue
                seen.add(path)
                result = inspect_base(path)
            except Exception as exc:
                excluded[path] = "读取失败：" + str(exc)[:90]
                continue
            if not result:
                continue
            if result != "OK":
                excluded[path] = result
                continue
            label = next((name for name, p in aliases.items() if p == path), path.stem)
            if label in aliases and aliases[label] != path or label in found:
                label = str(path)
            found[label] = path
    return {k: found[k] for k in dict.fromkeys([*aliases, *found]) if k in found}, excluded
