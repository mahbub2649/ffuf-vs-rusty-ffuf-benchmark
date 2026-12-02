"""Rule out "it's how you built it": run the throughput test against the
maintainers' own Windows release of ffuf, next to our build of the stock
source and the patched control.

Get the official binary first (checksum-verified):
    gh release download v2.3.0 -R ffuf/ffuf -p "ffuf_2.3.0_windows_amd64.zip" -p "ffuf_2.3.0_checksums.txt" -D official
    cd official && sha256sum -c --ignore-missing ffuf_2.3.0_checksums.txt && unzip ffuf_2.3.0_windows_amd64.zip
(certutil -hashfile ffuf_2.3.0_windows_amd64.zip SHA256 works too.)

usage: python -I official_check.py [runs]
"""
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench  # noqa: E402

BINS = {
    "official ffuf 2.3.0 release": os.path.join(bench.HERE, "official", "ffuf.exe"),
    "stock source, our build (8d65e03)": bench.BIN["go"],
    "stock source + 4-line patch": bench.BIN["go-nolimit"],
}


def main():
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    if not os.path.exists(BINS["official ffuf 2.3.0 release"]):
        sys.exit("official/ffuf.exe missing; see the docstring for how to download and verify it")
    out = {}
    for name, exe in BINS.items():
        for t in ("40", "200"):
            walls = []
            for _ in range(runs):
                bench.server("/__reset")
                m = bench.measure([exe, "-u", f"{bench.T}/bench/FUZZ", "-w", f"{bench.WL}/100k.txt", "-t", t,
                                   "-mc", "all", "-fc", "404", "-noninteractive", "-s"])
                got = bench.server("/__stats")["total"]
                if got < 100000:
                    sys.exit(f"{name} -t {t}: server saw only {got} requests")
                walls.append(m["wall"])
            w = statistics.median(walls)
            out[f"{name} | -t {t}"] = {"wall_s": round(w, 2), "req_per_s": round(100000 / w), "runs": [round(x, 2) for x in walls]}
            print(f"{name:<36} -t {t:>3}: {w:6.2f}s {100000 / w:9,.0f} req/s  runs={[round(x, 2) for x in walls]}", flush=True)
    with open(os.path.join(bench.HERE, "out", "official_check.json"), "w") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
