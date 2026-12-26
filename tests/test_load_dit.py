import sys, time, torch
sys.path.insert(0, "F:/Program/MossTrain/sd-scripts")
from library import moss_image_utils

t0 = time.time()
try:
    model = moss_image_utils.load_moss_image_model(
        device="cpu",
        dit_path="F:/StableDiffusionLighter/models/diffusion_models/MOSS/miaomiaoHaremMOSS_baseV11_int8.safetensors",
        attn_mode="torch",
        split_attn=False,
        loading_device="cpu",
        dit_weight_dtype=torch.bfloat16,
        convrot_int8=False,
    )
    n = sum(p.numel() for p in model.parameters())
    print("LOAD OK  params=%.2fB  time=%.1fs" % (n / 1e9, time.time() - t0))
    dts = {}
    for name, m in model.named_modules():
        dts.setdefault(type(m).__name__, set())
    # report dtype of a few tensors
    for name, p in list(model.named_parameters())[:6]:
        print("  ", name, p.dtype, tuple(p.shape))
except Exception as e:
    import traceback
    traceback.print_exc()
    print("LOAD FAILED:", type(e).__name__, e)
