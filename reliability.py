"""Reliability tests: Go ffuf vs the Rust port, checked against ground truth.

The target's responses are a pure function of the word (see target/main.go
classify()), so for any wordlist we know exactly which results a correct
scanner must report.

usage: python -I reliability.py
"""
import json
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench  # noqa: E402  (reuses measure() / server())

HERE = bench.HERE
T = bench.T
WL = bench.WL
IMPLS = ["go", "rs"]
TMP = tempfile.mkdtemp(prefix="reliab-")


def fnv32a(b):
    h = 2166136261
    for c in b:
        h ^= c
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def truth(words):
    """words -> expected status for every non-404 word (what -mc all -fc 404 must report)"""
    out = {}
    for w in words:
        h = fnv32a(w.encode())
        if h % 40 == 0:
            out[w] = 200
        elif h % 97 == 0:
            out[w] = 301
        elif h % 89 == 0:
            out[w] = 403
    return out


def read_words(path):
    with open(path) as f:
        return [w for w in f.read().split("\n") if w]


def results(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return {r["input"]["FUZZ"]: r["status"] for r in d["results"]}


def errors_reported(stderr):
    m = re.findall(r"Errors: (\d+)", stderr)
    return int(m[-1]) if m else None


def run(impl, args, out=None, quiet=False):
    cmd = [bench.BIN[impl]] + args + ["-noninteractive"]
    if quiet:
        cmd.append("-s")
    if out:
        if os.path.exists(out):
            os.remove(out)
        cmd += ["-o", out, "-of", "json"]
    m = bench.measure(cmd)
    return m


def r1_integrity():
    words = read_words(f"{WL}/100k.txt")
    exp = truth(words)
    rows = {}
    for impl in IMPLS:
        bench.server("/__reset?record=1")
        out = os.path.join(TMP, f"r1-{impl}.json")
        m = run(impl, ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/100k.txt", "-t", "100", "-mc", "all", "-fc", "404"], out, quiet=True)
        st = bench.server("/__stats")
        got = results(out) or {}
        rows[impl] = {
            "wall_s": round(m["wall"], 2),
            "requests_received": st["total"],
            "unique_paths": st["unique"],
            "duplicate_requests": st["duplicates"],
            "expected_results": len(exp),
            "reported_results": len(got),
            "missing": len(set(exp) - set(got)),
            "spurious": len(set(got) - set(exp)),
            "wrong_status": sum(1 for w in got if w in exp and got[w] != exp[w]),
        }
    return rows


def r2_flaky():
    words = read_words(f"{WL}/20k.txt")
    exp = truth(words)
    rows = {}
    for impl in IMPLS:
        trials = []
        for _ in range(3):
            bench.server("/__reset")
            out = os.path.join(TMP, f"r2-{impl}.json")
            m = run(impl, ["-u", f"{T}/flaky/FUZZ", "-w", f"{WL}/20k.txt", "-t", "50", "-mc", "all", "-fc", "404"], out)
            got = results(out) or {}
            trials.append({
                "wall_s": round(m["wall"], 2),
                "found": len(set(got) & set(exp)),
                "missing": len(set(exp) - set(got)),
                "spurious": len(set(got) - set(exp)),
                "errors_reported": errors_reported(m["stderr_tail"]),
                "requests_sent": bench.server("/__stats")["total"],
            })
        rows[impl] = {"expected_results": len(exp), "trials": trials,
                      "avg_missing": sum(t["missing"] for t in trials) / len(trials),
                      "recall_pct": round(100 * sum(t["found"] for t in trials) / (len(exp) * len(trials)), 3)}
    return rows


def r3_maxtime_hang():
    rows = {}
    for impl in IMPLS:
        m = run(impl, ["-u", f"{T}/hang/FUZZ", "-w", f"{WL}/1k.txt", "-t", "20", "-timeout", "60", "-maxtime", "5", "-mc", "all"])
        rows[impl] = {"maxtime_s": 5, "wall_s": round(m["wall"], 2), "overrun_s": round(m["wall"] - 5, 2), "exit_code": m["rc"]}
    return rows


def r4_timeouts():
    rows = {}
    for impl in IMPLS:
        m = run(impl, ["-u", f"{T}/hang/FUZZ", "-w", f"{WL}/100.txt", "-t", "50", "-timeout", "2", "-mc", "all"])
        rows[impl] = {"wall_s": round(m["wall"], 2), "errors_reported": errors_reported(m["stderr_tail"]),
                      "expected_errors": 100, "exit_code": m["rc"]}
    return rows


def r5_bomb():
    rows = {}
    wl = os.path.join(TMP, "40.txt")
    with open(wl, "w") as f:
        f.write("\n".join(f"b{i}" for i in range(40)) + "\n")
    for impl in IMPLS:
        out = os.path.join(TMP, f"r5-{impl}.json")
        m = run(impl, ["-u", f"{T}/bomb/FUZZ", "-w", wl, "-t", "20", "-mc", "all"], out, quiet=True)
        got = results(out) or {}
        rows[impl] = {"wall_s": round(m["wall"], 2), "peak_ws_mb": round(m["peak_ws_mb"], 1),
                      "peak_private_mb": round(m["peak_private_mb"], 1), "results": len(got), "exit_code": m["rc"]}
    return rows


def r6_dead_target():
    rows = {}
    for impl in IMPLS:
        m = run(impl, ["-u", "http://127.0.0.1:1/FUZZ", "-w", f"{WL}/2k.txt", "-t", "50", "-mc", "all"])
        rows[impl] = {"wall_s": round(m["wall"], 2), "errors_reported": errors_reported(m["stderr_tail"]),
                      "expected_errors": 2000, "exit_code": m["rc"]}
    return rows


def r7_wire_fidelity():
    payloads = ["../../etc/passwd", "..%2f..%2fetc", "%2e%2e/admin", "a b", "x\"y", "q?a=1&b=2", "frag#ment", "ünï", "./.", "a//b"]
    wl = os.path.join(TMP, "fid.txt")
    with open(wl, "w", encoding="utf-8") as f:
        f.write("\n".join(payloads) + "\n")
    rows = {}
    for impl in IMPLS:
        bench.server("/__reset?record=1")
        run(impl, ["-u", f"{T}/raw/FUZZ", "-w", wl, "-t", "1", "-mc", "all"], quiet=True)
        st = bench.server("/__stats?paths=1")
        rows[impl] = sorted(st.get("paths", {}).keys())
    rows["identical"] = rows["go"] == rows["rs"]
    return rows


TESTS = [
    ("R1 request integrity & exact results (100k)", r1_integrity),
    ("R2 flaky target: 10% connection resets (20k x3)", r2_flaky),
    ("R3 -maxtime 5 against a hanging target", r3_maxtime_hang),
    ("R4 request timeouts (-timeout 2, 100 hanging reqs)", r4_timeouts),
    ("R5 decompression bomb (512 MiB gzip x40)", r5_bomb),
    ("R6 dead target (connection refused, 2k)", r6_dead_target),
    ("R7 wire fidelity of tricky payloads", r7_wire_fidelity),
]

if __name__ == "__main__":
    only = sys.argv[1:]
    out = {}
    for name, fn in TESTS:
        if only and not any(o in name for o in only):
            continue
        print(f"== {name}", flush=True)
        t0 = time.time()
        r = fn()
        out[name] = r
        print(json.dumps(r, indent=1, ensure_ascii=True)[:3000], flush=True)
        print(f"   ({time.time() - t0:.0f}s)", flush=True)
    path = os.path.join(HERE, "out", "reliability_results.json")
    if only and os.path.exists(path):
        with open(path) as f:
            prev = json.load(f)
        prev.update(out)
        out = prev
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    print("saved", path)
