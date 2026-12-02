"""Functional parity: run identical scenarios through Go ffuf and the Rust
port, compare the normalised result sets from `-of json` output.

usage: python -I parity.py
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = {"go": os.path.join(HERE, "bin", "ffuf-go.exe"), "rs": os.path.join(HERE, "bin", "ffuf-rs.exe")}
T = "http://127.0.0.1:18080"
WL = os.path.join(HERE, "wl")
TMP = tempfile.mkdtemp(prefix="parity-")


def small_lists():
    p = os.path.join(TMP, "a.txt")
    with open(p, "w") as f:
        f.write("admin\nsecret\nfound\nrdir\n# comment\nlogin #inline\n../etc/passwd\nx y\nunicodé\n")
    q = os.path.join(TMP, "b.txt")
    with open(q, "w") as f:
        f.write("1\n2\n3\n")
    r = os.path.join(TMP, "req.txt")
    with open(r, "w") as f:
        f.write("POST /reflect/FUZZ HTTP/1.1\r\nHost: 127.0.0.1:18080\r\nX-Test: yes\r\nContent-Length: 3\r\n\r\nk=FUZZ\r\n")
    return p, q, r


A, B, REQ = small_lists()

SCENARIOS = [
    ("basic 10k, default matchers", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/10k.txt"]),
    ("mc all + fc 404", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/10k.txt", "-mc", "all", "-fc", "404"]),
    ("size/word/line filters", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/10k.txt", "-mc", "all", "-fs", "9,0", "-fw", "42-50", "-fl", "5"]),
    ("regex matcher", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/10k.txt", "-mc", "all", "-mr", "^[a-m]{3}"]),
    ("regex filter w/ keyword", ["-u", f"{T}/reflect/FUZZ", "-w", f"{WL}/1k.txt", "-mc", "all", "-fr", "reflected: FUZZ$"]),
    ("matcher and-mode", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/10k.txt", "-mc", "200,403", "-ms", "9", "-mmode", "and"]),
    ("filter and-mode", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/10k.txt", "-mc", "all", "-fc", "404", "-fs", "9", "-fmode", "and"]),
    ("extensions", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-e", ".php,.bak", "-mc", "all", "-fc", "404"]),
    ("wordlist comments", ["-u", f"{T}/reflect/FUZZ", "-w", A, "-ic", "-mc", "all"]),
    ("clusterbomb", ["-u", f"{T}/reflect/A-B", "-w", f"{A}:A", "-w", f"{B}:B", "-mc", "all"]),
    ("pitchfork", ["-u", f"{T}/reflect/A-B", "-w", f"{A}:A", "-w", f"{B}:B", "-mode", "pitchfork", "-mc", "all"]),
    ("sniper", ["-u", f"{T}/reflect/§x§-§y§", "-w", B, "-mode", "sniper", "-mc", "all"]),
    ("POST data + header", ["-u", f"{T}/reflect/FUZZ", "-w", B, "-X", "POST", "-d", "a=FUZZ", "-H", "X-Custom: FUZZ", "-mc", "all"]),
    ("raw request file", ["-request", REQ, "-request-proto", "http", "-w", B, "-mc", "all"]),
    ("encoders", ["-u", f"{T}/reflect/FUZZ", "-w", A, "-enc", "FUZZ:urlencode b64encode", "-mc", "all"]),
    ("path traversal kept", ["-u", f"{T}/raw/FUZZ", "-w", A, "-mc", "all", "-mr", "etc"]),
    ("gzip bodies", ["-u", f"{T}/gzip/FUZZ", "-w", f"{WL}/1k.txt", "-mc", "all", "-fc", "404"]),
    ("redirect follow", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/10k.txt", "-mc", "all", "-fc", "404", "-r"]),
    ("recursion greedy", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-recursion", "-recursion-strategy", "greedy", "-recursion-depth", "1", "-mc", "200"]),
    ("recursion default (301)", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-recursion", "-recursion-depth", "1", "-mc", "all", "-fc", "404"]),
    ("autocalibration", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/10k.txt", "-mc", "all", "-ac"]),
    ("ignore-body", ["-u", f"{T}/bench/FUZZ", "-w", f"{WL}/1k.txt", "-mc", "all", "-fc", "404", "-ignore-body"]),
]

KEYS = ["status", "length", "words", "lines", "url", "redirectlocation", "content-type"]


def norm(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    rows = set()
    for r in data["results"]:
        inp = tuple(sorted((k, v) for k, v in r["input"].items() if k != "FFUFHASH"))
        rows.add((inp,) + tuple(r.get(k) for k in KEYS))
    return rows


def run(name, args):
    sets = {}
    for impl, exe in BIN.items():
        out = os.path.join(TMP, f"{impl}.json")
        if os.path.exists(out):
            os.remove(out)
        cmd = [exe] + args + ["-noninteractive", "-s", "-t", "40", "-o", out, "-of", "json"]
        p = subprocess.run(cmd, capture_output=True, timeout=600)
        if not os.path.exists(out):
            sets[impl] = ("ERROR", p.returncode, p.stderr.decode(errors="replace")[-400:])
            continue
        sets[impl] = norm(out)
    ok = sets["go"] == sets["rs"]
    n = len(sets["go"]) if isinstance(sets["go"], set) else sets["go"]
    print(f"{'PASS' if ok else 'FAIL'}  {name:<28} results={n if ok else ''}")
    if not ok:
        g, r = sets["go"], sets["rs"]
        if isinstance(g, set) and isinstance(r, set):
            print("   only in go:", ascii(sorted(g - r)[:5]))
            print("   only in rs:", ascii(sorted(r - g)[:5]))
        else:
            print("   go:", g if not isinstance(g, set) else len(g))
            print("   rs:", r if not isinstance(r, set) else len(r))
    return ok


if __name__ == "__main__":
    only = sys.argv[1:]
    results = [run(n, a) for n, a in SCENARIOS if not only or any(o in n for o in only)]
    print(f"\n{sum(results)}/{len(results)} scenarios produce identical result sets")
    sys.exit(0 if all(results) else 1)
