import os, ssl, sys, time, threading, urllib.request

URL = sys.argv[1]
OUT = sys.argv[2]
NTHREAD = int(sys.argv[3]) if len(sys.argv) > 3 else 8
PROXY = os.environ.get("HTTPS_PROXY") or None
INSECURE = os.environ.get("DL_INSECURE") == "1"

CTX = ssl.create_default_context()
if INSECURE:
    CTX.check_hostname = False
    CTX.verify_mode = ssl.CERT_NONE

handlers = [urllib.request.HTTPSHandler(context=CTX)]
if PROXY:
    handlers.append(urllib.request.ProxyHandler({"https": PROXY, "http": PROXY}))
opener = urllib.request.build_opener(*handlers)


def head_size():
    req = urllib.request.Request(URL)
    req.add_header("Range", "bytes=0-0")
    with opener.open(req, timeout=60) as r:
        cr = r.headers.get("Content-Range", "")
        if "/" in cr:
            return int(cr.split("/")[-1])
        return int(r.headers.get("Content-Length", 0))


size = head_size()
print(f"size={size/2**30:.2f} GiB -> {OUT}", flush=True)
if os.path.exists(OUT) and os.path.getsize(OUT) == size:
    print("already complete", flush=True)
    sys.exit(0)

open(OUT, "ab").close()
have = os.path.getsize(OUT)
if have > size:
    os.remove(OUT)
    have = 0
if have:
    print(f"resuming from {have/2**20:.1f} MiB", flush=True)

CHUNK = 8 * 1024 * 1024
ranges = []
s = have
while s < size:
    e = min(s + CHUNK - 1, size - 1)
    ranges.append((s, e))
    s = e + 1

lock = threading.Lock()
done = [have or 0]
t0 = time.time()
results = {}


def fetch(idx, a, b):
    for attempt in range(8):
        try:
            req = urllib.request.Request(URL)
            req.add_header("Range", f"bytes={a}-{b}")
            with opener.open(req, timeout=180) as r:
                data = r.read()
            if len(data) != b - a + 1:
                raise IOError(f"short read {len(data)} != {b-a+1}")
            results[idx] = data
            with lock:
                done[0] += len(data)
                if idx % 20 == 0:
                    el = time.time() - t0
                    print(f"{done[0]/2**30:.2f}/{size/2**30:.2f} GiB  {done[0]/max(el,1e-6)/2**20:.1f} MiB/s", flush=True)
            return
        except Exception as ex:
            if attempt == 7:
                raise
            if attempt == 0:
                print(f"chunk {idx} retry: {type(ex).__name__} {ex}", flush=True)
            time.sleep(2 * (attempt + 1))


WAVE = NTHREAD * 4
i = 0
while i < len(ranges):
    wave = ranges[i:i + WAVE]
    ths = []
    for k, (a, b) in enumerate(wave):
        t = threading.Thread(target=fetch, args=(i + k, a, b))
        t.start()
        ths.append(t)
    for t in ths:
        t.join()
    with open(OUT, "ab") as f:
        for k in range(len(wave)):
            f.write(results.pop(i + k))
    i += len(wave)

print(f"DONE {os.path.getsize(OUT)/2**30:.2f} GiB in {(time.time()-t0)/60:.1f} min", flush=True)
