"""Performance benchmark: Go ffuf vs the Rust port.

Each run is measured with the Win32 API on the child process itself:
  wall time       - QueryPerformanceCounter around spawn..exit
  CPU time        - GetProcessTimes (user + kernel)
  peak memory     - GetProcessMemoryInfo PeakWorkingSetSize / PeakPagefileUsage
and cross-checked against the target server's own request counter, so a
"fast" run that silently skipped requests cannot win.

Runs alternate go/rs/go/rs... to spread any thermal or background noise
evenly. The median of N runs is reported.

usage: python -I bench.py [runs] [scenario-filter ...]
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = {
    "go": os.path.join(HERE, "bin", "ffuf-go.exe"),                 # stock upstream ffuf
    "go-nolimit": os.path.join(HERE, "bin", "ffuf-go-nolimit.exe"), # control: ticker cap patched out
    "rs": os.path.join(HERE, "bin", "ffuf-rs.exe"),                 # the Rust port
}
IMPLS = list(BIN)
T = "http://127.0.0.1:18080"
WL = os.path.join(HERE, "wl")
COMMON = ["-noninteractive", "-s"]


class PMC(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)


def ft(f):
    return ((f.dwHighDateTime << 32) | f.dwLowDateTime) / 1e7


def measure(cmd):
    t0 = time.perf_counter()
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    _, err = p.communicate()
    wall = time.perf_counter() - t0
    h = wt.HANDLE(int(p._handle))
    c, e, kt, ut = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
    k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut))
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
    return {
        "wall": wall,
        "cpu": ft(ut) + ft(kt),
        "user": ft(ut),
        "kernel": ft(kt),
        "peak_ws_mb": pmc.PeakWorkingSetSize / 2**20,
        "peak_private_mb": pmc.PeakPagefileUsage / 2**20,
        "rc": p.returncode,
        "stderr_tail": err.decode(errors="replace")[-300:],
    }


def server(path):
    with urllib.request.urlopen(T + path, timeout=30) as r:
        return json.loads(r.read() or b"{}") if path.startswith("/__stats") else r.read()


def count_lines(p):
    with open(p, "rb") as f:
        return sum(1 for _ in f)


# (name, args, expected_requests or None, runs override or None)
SCENARIOS = [
    ("startup (1 request)", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/one.txt"], 1, 10),
    ("100k words, -t 40 (default)", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/100k.txt", "-mc", "all", "-fc", "404"], 100000, None),
    ("100k words, -t 100", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/100k.txt", "-t", "100", "-mc", "all", "-fc", "404"], 100000, None),
    ("100k words, -t 200", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/100k.txt", "-t", "200", "-mc", "all", "-fc", "404"], 100000, None),
    ("100k + regex matcher & filters", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/100k.txt", "-t", "100", "-mc", "all", "-mr", "[a-z]{4} [a-z]", "-fs", "9", "-fw", "1-3"], 100000, None),
    ("100k + autocalibration", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/100k.txt", "-t", "100", "-mc", "all", "-ac"], None, None),
    ("clusterbomb 1000x100", ["-u", f"{T}/bench/A-B", "-w", f"{WL}/1k.txt:A", "-w", f"{WL}/100.txt:B", "-t", "100", "-mc", "all", "-fc", "404"], 100000, None),
    ("50k gzip-encoded responses", ["-u", f"{T}/gzip/FUZZ", "-w", f"{WL}/50k.txt", "-t", "100", "-mc", "all", "-fc", "404"], 50000, None),
    ("20k @ 20ms server latency, -t 100", ["-u", f"{T}/slow/20/FUZZ", "-w", f"{WL}/20k.txt", "-t", "100", "-mc", "all", "-fc", "404"], 20000, None),
    ("2k x 1 MiB bodies, -t 50", ["-u", f"{T}/big/FUZZ", "-w", f"{WL}/2k.txt", "-t", "50", "-mc", "all"], 2000, None),
    ("1M-word list (memory), -t 200", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1m.txt", "-t", "200", "-mc", "all", "-fc", "404"], 1000000, 1),
]


def prepare_lists():
    with open(f"{WL}/1m.txt") as f:
        words = f.read().split("\n")
    for name, n in [("one", 1), ("100", 100), ("2k", 2000), ("20k", 20000), ("50k", 50000)]:
        p = f"{WL}/{name}.txt"
        if not os.path.exists(p):
            with open(p, "w") as f:
                f.write("\n".join(words[:n]) + "\n")


def run_scenario(name, args, expected, runs):
    rows = {k: [] for k in IMPLS}
    for i in range(runs):
        order = IMPLS if i % 2 == 0 else IMPLS[::-1]
        for impl in order:
            server("/__reset")
            m = measure([BIN[impl]] + args + COMMON)
            st = server("/__stats")
            m["server_requests"] = st["total"]
            rows[impl].append(m)
            sys.stdout.write(".")
            sys.stdout.flush()
    print()
    summary = {}
    for impl, rs in rows.items():
        med = lambda k: statistics.median(r[k] for r in rs)
        reqs = statistics.median(r["server_requests"] for r in rs)
        summary[impl] = {
            "wall_s": med("wall"),
            "wall_min_s": min(r["wall"] for r in rs),
            "wall_max_s": max(r["wall"] for r in rs),
            "cpu_s": med("cpu"),
            "peak_ws_mb": med("peak_ws_mb"),
            "peak_private_mb": med("peak_private_mb"),
            "server_requests": reqs,
            "req_per_s": reqs / med("wall") if med("wall") > 0 else 0,
            "all_exit_ok": all(r["rc"] == 0 for r in rs),
            "requests_ok": expected is None or all(r["server_requests"] >= expected for r in rs),
            "runs": len(rs),
            "raw": rs,
        }
    return summary


def main():
    prepare_lists()
    runs = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 5
    filt = [a for a in sys.argv[1:] if not a.isdigit()]
    results = {}
    for name, args, expected, r in SCENARIOS:
        if filt and not any(f in name for f in filt):
            continue
        n = r or runs
        print(f"{name}  ({n} runs each)", end=" ", flush=True)
        s = run_scenario(name, args, expected, n)
        results[name] = {"args": args, "expected_requests": expected, **s}
        for impl in IMPLS:
            x = s[impl]
            print(f"   {impl:<11} wall {x['wall_s']:7.2f}s  {x['req_per_s']:>9,.0f} req/s  cpu {x['cpu_s']:7.2f}s  "
                  f"peak {x['peak_ws_mb']:6.1f} MB  reqs_ok={x['requests_ok']}")
    out = os.path.join(HERE, "out", "bench_results.json")
    if filt and os.path.exists(out):
        with open(out) as f:
            prev = json.load(f)
        prev.update(results)
        results = prev
    with open(out, "w") as f:
        json.dump(results, f, indent=1)
    print("saved", out)


if __name__ == "__main__":
    main()
