import sys, time, torch
sys.path.insert(0, "F:/Program/MossTrain/sd-scripts")
from library import moss_image_utils
import transformers

t0 = time.time()
try:
    tok = transformers.AutoTokenizer.from_pretrained("F:/Program/MossTrain/models/tokenizer")
    print("TOKENIZER OK", type(tok).__name__, "vocab", tok.vocab_size, "t=%.1fs" % (time.time() - t0), flush=True)
except Exception as e:
    print("TOKENIZER FAILED:", type(e).__name__, e, flush=True)

try:
    t1 = time.time()
    te = moss_image_utils.load_text_encoder(
        ckpt_path="F:/Program/MossTrain/models/text_encoders/qwen3.5_9b_int8_convrot.safetensors",
        dtype=torch.bfloat16,
        device="cpu",
        convrot_int8=False,
    )
    print("TEXT ENCODER OK t=%.1fs" % (time.time() - t1), flush=True)
    m = te[0] if isinstance(te, (tuple, list)) else te
    n = sum(p.numel() for p in m.parameters())
    print("  params=%.2fB  dtype_sample=%s" % (n / 1e9, next(m.parameters()).dtype), flush=True)
except Exception as e:
    import traceback
    traceback.print_exc()
    print("TE FAILED:", type(e).__name__, e, flush=True)
