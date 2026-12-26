import os, sys, time, threading, urllib.request, json

URL = sys.argv[1]
OUT = sys.argv[2]
NTHREAD = int(sys.argv[3]) if len(sys.argv) > 3 else 8
PROXY = os.environ.get("HTTPS_PROXY") or None

import ssl
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({"https": PROXY, "http": PROXY} if PROXY else {})
)

def head_size():
    req = urllib.request.Request(URL, method="GET")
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

# resume: keep contiguous prefix if partial file exists and is a whole number of chunks
open(OUT, "ab").close()
have = os.path.getsize(OUT)
if have > size:
    os.remove(OUT); have = 0
if have > 0:
    print(f"resuming from {have/2**20:.1f} MiB", flush=True)

CHUNK = 8 * 1024 * 1024
ranges = []
start = have
while start < size:
    end = min(start + CHUNK - 1, size - 1)
    ranges.append((start, end))
    start = end + 1

lock = threading.Lock()
done = [0]
t0 = time.time()
results = {}

def fetch(idx, s, e):
    for attempt in range(6):
        try:
            req = urllib.request.Request(URL)
            req.add_header("Range", f"bytes={s}-{e}")
            with opener.open(req, timeout=180) as r:
                data = r.read()
            if len(data) != e - s + 1:
                raise IOError(f"short read {len(data)} != {e-s+1}")
            results[idx] = data
            with lock:
                done[0] += len(data)
                if idx % 40 == 0:
                    el = time.time() - t0
                    print(f"{done[0]/2**30:.2f}/{size/2**30:.2f} GiB  {done[0]/el/2**20:.1f} MiB/s", flush=True)
            return
        except Exception as ex:
            if attempt == 5:
                raise
            time.sleep(2 * (attempt + 1))

# process in waves so memory stays bounded
WAVE = NTHREAD * 4
i = 0
while i < len(ranges):
    wave = ranges[i:i + WAVE]
    threads = []
    for k, (s, e) in enumerate(wave):
        t = threading.Thread(target=fetch, args=(i + k, s, e))
        t.start(); threads.append(t)
    for t in threads:
        t.join()
    with open(OUT, "ab") as f:
        for k in range(len(wave)):
            f.write(results.pop(i + k))
    i += len(wave)

el = time.time() - t0
print(f"DONE {os.path.getsize(OUT)/2**30:.2f} GiB in {el/60:.1f} min", flush=True)
