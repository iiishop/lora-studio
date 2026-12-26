import sys, time, torch
sys.path.insert(0, "F:/Program/MossTrain/sd-scripts")
from library import moss_image_utils
import transformers

t0 = time.time()
try:
    tok = transformers.AutoTokenizer.from_pretrained(
        "F:/Program/MossTrain/models/tokenizer", trust_remote_code=False
    )
    print("TOKENIZER OK", type(tok).__name__, "vocab", tok.vocab_size, "t=%.1fs" % (time.time() - t0))

    t1 = time.time()
    te = moss_image_utils.load_text_encoder(
        "F:/Program/MossTrain/models/text_encoders/qwen3.5_9b_int8_convrot.safetensors",
        dtype=torch.bfloat16,
        device="cpu",
        loading_device="cpu",
        use_convrot_int8=True,
        tokenizer_cache_dir="F:/Program/MossTrain/models/tokenizer",
        disable_mmap=False,
    )
    print("TEXT ENCODER OK t=%.1fs" % (time.time() - t1))
    print("  type:", [type(x).__name__ for x in (te if isinstance(te, tuple) else (te,))])
except Exception as e:
    import traceback
    traceback.print_exc()
    print("FAILED:", type(e).__name__, e)
