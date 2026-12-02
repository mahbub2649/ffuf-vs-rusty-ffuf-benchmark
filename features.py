"""Feature checks beyond result-set parity: TLS / HTTP2 / SNI, proxies,
output formats, audit & debug logs, FFUFHASH -search, config files,
preflight variables, input commands, rate limiting, delays, stop conditions.

Every check runs Go ffuf and the Rust port side by side.
usage: python -I features.py   (target must run with -tlsaddr 127.0.0.1:18443)
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench  # noqa: E402

T, TS, WL = bench.T, "https://127.0.0.1:18443", bench.WL
IMPLS = ["go", "rs"]
TMP = tempfile.mkdtemp(prefix="feat-")
B3 = os.path.join(TMP, "b3.txt")
with open(B3, "w") as f:
    f.write("one\ntwo\nthree\n")


def ffuf(impl, args, timeout=300):
    cmd = [bench.BIN[impl]] + args + ["-noninteractive"]
    t0 = time.perf_counter()
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace"), time.perf_counter() - t0


def jres(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["results"]


CHECKS = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


@check("HTTPS (TLS, cert not verified)")
def _(impl):
    rc, out, err, _ = ffuf(impl, ["-u", f"{TS}/proto/FUZZ", "-w", B3, "-mc", "all", "-mr", "proto=HTTP/1.1", "-s"])
    return len(out.split()) == 3, f"{len(out.split())}/3 matched over HTTP/1.1"


@check("HTTP/2 over TLS (-http2)")
def _(impl):
    rc, out, err, _ = ffuf(impl, ["-u", f"{TS}/proto/FUZZ", "-w", B3, "-mc", "all", "-mr", "proto=HTTP/2.0", "-http2", "-s"])
    return len(out.split()) == 3, f"{len(out.split())}/3 matched over HTTP/2"


@check("custom SNI (-sni)")
def _(impl):
    rc, out, err, _ = ffuf(impl, ["-u", f"{TS}/proto/FUZZ", "-w", B3, "-mc", "all", "-mr", "sni=bench.local", "-sni", "bench.local", "-s"])
    return len(out.split()) == 3, f"{len(out.split())}/3 carried SNI bench.local"


@check("Host header override (vhost fuzzing)")
def _(impl):
    rc, out, err, _ = ffuf(impl, ["-u", f"{T}/proto/x", "-w", B3, "-H", "Host: FUZZ.example", "-mc", "all", "-mr", "host=FUZZ.example", "-s"])
    return len(out.split()) == 3, f"{len(out.split())}/3 sent Host: <word>.example"


@check("HTTP proxy (-x)")
def _(impl):
    bench.server("/__reset")
    rc, out, err, _ = ffuf(impl, ["-u", "http://127.0.0.1:18080/bench/FUZZ", "-w", f"{WL}/1k.txt", "-x", "http://127.0.0.1:18080", "-mc", "all", "-s"])
    st = bench.server("/__stats")
    return st["proxied"] == 1000, f"{st['proxied']}/1000 requests went through the proxy"


@check("replay proxy (-replay-proxy, matches only)")
def _(impl):
    bench.server("/__reset")
    rc, out, err, _ = ffuf(impl, ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-replay-proxy", "http://127.0.0.1:18080", "-mc", "200", "-s"])
    st = bench.server("/__stats")
    n = len(out.split())
    return st["proxied"] == n and n > 0, f"{st['proxied']} replayed for {n} matches"


@check("-json newline-delimited output")
def _(impl):
    rc, out, err, _ = ffuf(impl, ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-mc", "all", "-fc", "404", "-json", "-s"])
    lines = [json.loads(l) for l in out.splitlines() if l.strip()]
    keys = set(lines[0]) if lines else set()
    want = {"input", "position", "status", "length", "words", "lines", "content-type", "redirectlocation", "url", "duration", "scraper", "resultfile", "host"}
    return len(lines) > 0 and keys == want, f"{len(lines)} records, fields ok={keys == want}"


@check("-of all (json ejson html md csv ecsv)")
def _(impl):
    base = os.path.join(TMP, f"all-{impl}")
    rc, out, err, _ = ffuf(impl, ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-mc", "all", "-fc", "404", "-o", base, "-of", "all", "-s"])
    files = {e: os.path.getsize(f"{base}.{e}") for e in ["json", "ejson", "html", "md", "csv", "ecsv"] if os.path.exists(f"{base}.{e}")}
    with open(f"{base}.csv", encoding="utf-8") as f:
        rows = len(f.read().strip().splitlines()) - 1
    n = len(jres(f"{base}.json"))
    return len(files) == 6 and rows == n, f"6 files={len(files) == 6}, csv rows={rows}, json results={n}"


@check("-od per-result request/response files")
def _(impl):
    d = os.path.join(TMP, f"od-{impl}")
    shutil.rmtree(d, ignore_errors=True)
    rc, out, err, _ = ffuf(impl, ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-mc", "200", "-od", d, "-s"])
    files = glob.glob(os.path.join(d, "*"))
    ok_content = all("---- ↑ Request ---- Response ↓ ----" in open(f, encoding="utf-8").read() for f in files)
    return len(files) == len(out.split()) and len(files) > 0 and ok_content, f"{len(files)} files for {len(out.split())} matches"


@check("-audit-log (every request + response)")
def _(impl):
    p = os.path.join(TMP, f"audit-{impl}.jsonl")
    if os.path.exists(p):
        os.remove(p)
    ffuf(impl, ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/100.txt", "-mc", "all", "-audit-log", p, "-s"])
    types = {}
    with open(p, encoding="utf-8") as f:
        for l in f:
            t = json.loads(l)["Type"]
            types[t] = types.get(t, 0) + 1
    ok = types.get("*ffuf.Request") == 100 and types.get("*ffuf.Response") == 100 and types.get("*ffuf.Config") == 1
    return ok, str(types)


@check("-debug-log")
def _(impl):
    p = os.path.join(TMP, f"debug-{impl}.log")
    if os.path.exists(p):
        os.remove(p)
    ffuf(impl, ["-u", "http://127.0.0.1:1/FUZZ", "-w", B3, "-mc", "all", "-debug-log", p, "-s"])
    lines = open(p, encoding="utf-8").read().count("actively refused")
    return lines == 3, f"{lines}/3 failures logged"


@check("FFUFHASH + -search maps a hash back to its request")
def _(impl):
    o = os.path.join(TMP, f"hash-{impl}.json")
    ffuf(impl, ["-u", f"{T}/reflect/FUZZ-FFUFHASH", "-w", B3, "-mc", "all", "-o", o, "-of", "json", "-s"])
    r = [x for x in jres(o) if x["input"]["FUZZ"] == "two"][0]
    h = r["input"]["FFUFHASH"]
    rc, out, err, _ = ffuf(impl, ["-search", h])
    ok = f"GET /reflect/two-{h} HTTP/1.1" in out
    return ok, f"hash {h} -> request line found={ok}"


@check("-config TOML file")
def _(impl):
    cfg = os.path.join(TMP, "cfg.toml")
    wl = f"{WL}/1k.txt".replace("\\", "/")
    with open(cfg, "w") as f:
        f.write(f'[http]\nurl = "{T}/bench/FUZZ"\n[input]\nwordlists = ["{wl}"]\n[matcher]\nstatus = "200"\n')
    o = os.path.join(TMP, f"cfg-{impl}.json")
    ffuf(impl, ["-config", cfg, "-o", o, "-s"])
    n = len(jres(o))
    return n > 0 and all(x["status"] == 200 for x in jres(o)), f"{n} results, all 200"


@check("-preflight + -preflight-var (CSRF-style token)")
def _(impl):
    pf = os.path.join(TMP, "pf.txt")
    with open(pf, "w") as f:
        f.write("GET /reflect/tok98765 HTTP/1.1\r\nHost: 127.0.0.1:18080\r\n\r\n")
    rc, out, err, _ = ffuf(impl, ["-u", f"{T}/reflect/FUZZ-TOK", "-w", B3, "-mc", "all", "-mr", "-tok98765", "-preflight", pf, "-preflight-var", r"TOK:reflected: (\w+)", "-s"])
    return len(out.split()) == 3, f"{len(out.split())}/3 requests carried the captured token"


@check("-input-cmd (external generator)")
def _(impl):
    o = os.path.join(TMP, f"cmd-{impl}.json")
    ffuf(impl, ["-u", f"{T}/reflect/FUZZ", "-input-cmd", "<nul set /p =w%FFUF_NUM%& exit /b 0", "-input-num", "5", "-mc", "all", "-o", o, "-s"])
    got = sorted(x["input"]["FUZZ"] for x in jres(o))
    return got == ["w0", "w1", "w2", "w3", "w4"], str(got)


@check("-rate 200 (1000 requests => ~5.0s)")
def _(impl):
    rc, out, err, wall = ffuf(impl, ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-mc", "all", "-rate", "200", "-s", "-maxtime", "60"] , timeout=120)
    # 1000 words at 200/s -> 5s
    return 4.5 <= wall <= 6.5, f"1000 req at -rate 200 took {wall:.2f}s (ideal 5.0s)"


@check("-p 0.1 delay (-t 5, 100 requests => ~2s)")
def _(impl):
    rc, out, err, wall = ffuf(impl, ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/100.txt", "-mc", "all", "-t", "5", "-p", "0.1", "-s"])
    return 1.9 <= wall <= 3.5, f"took {wall:.2f}s (ideal 2.0s)"


@check("-se stops on spurious errors")
def _(impl):
    rc, out, err, wall = ffuf(impl, ["-u", "http://127.0.0.1:1/FUZZ", "-w", f"{WL}/10k.txt", "-mc", "all", "-se", "-t", "10"])
    m = re.findall(r"Progress: \[(\d+)/", err)
    sent = int(m[-1]) if m else -1
    ok = "spurious errors" in err and 0 < sent < 10000
    return ok, f"stopped after {sent}/10000 requests"


@check("-maxtime-job 2 per recursion job")
def _(impl):
    rc, out, err, wall = ffuf(impl, ["-u", f"{T}/slow/300/FUZZ", "-w", f"{WL}/1k.txt", "-t", "10", "-mc", "all", "-maxtime-job", "2"])
    ok = "Maximum running time for this job" in err and wall < 5
    return ok, f"job stopped, total {wall:.2f}s"


if __name__ == "__main__":
    only = sys.argv[1:]
    results = {}
    passed = 0
    total = 0
    for name, fn in CHECKS:
        if only and not any(o in name for o in only):
            continue
        row = {}
        for impl in IMPLS:
            try:
                ok, info = fn(impl)
            except Exception as e:  # noqa: BLE001
                ok, info = False, f"exception: {e!r}"[:200]
            row[impl] = {"ok": ok, "info": info}
            total += 1
            passed += ok
        results[name] = row
        print(f"{name:<52} go: {'PASS' if row['go']['ok'] else 'FAIL'} ({row['go']['info']})")
        print(f"{'':<52} rs: {'PASS' if row['rs']['ok'] else 'FAIL'} ({row['rs']['info']})", flush=True)
    print(f"\n{passed}/{total} checks passed")
    with open(os.path.join(bench.HERE, "out", "features_results.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1, ensure_ascii=False)
