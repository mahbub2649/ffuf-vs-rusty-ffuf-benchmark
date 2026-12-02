"""Render bench/out/*.json into bench/REPORT.md."""
import json
import os
import platform
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


def load(name):
    p = os.path.join(OUT, name)
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def cpu_name():
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-c", "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name; (Get-CimInstance Win32_Processor | Measure-Object -Property NumberOfLogicalProcessors -Sum).Sum; (Get-CimInstance Win32_Processor).Count"], capture_output=True, text=True, timeout=30)
        name, logical, sockets = r.stdout.strip().splitlines()[:3]
        return f"{sockets}x {name.strip()} ({logical} logical CPUs)"
    except Exception:  # noqa: BLE001
        return platform.processor()


def fmt(x, d=2):
    return f"{x:,.{d}f}"


def main():
    b = load("bench_results.json")
    r = load("reliability_results.json")
    f = load("features_results.json")
    L = []
    L.append("# ffuf: Go vs Rust port, measured\n")
    L.append(f"Machine: {cpu_name()}, Windows {platform.version()}. Target: local deterministic Go `net/http` server (`target/main.go`) on 127.0.0.1.\n")
    L.append("Contenders:\n")
    L.append("- **go**: upstream ffuf `8d65e03`, built with `go build -trimpath -ldflags \"-s -w\"`.")
    L.append("- **go-nolimit**: the same source with one change: the dispatch loop waits on the rate ticker only when `-rate` is set. This control shows how fast Go ffuf *could* be.")
    L.append("- **rs**: the Rust port (`rusty-ffuf`, `cargo build --release`).\n")
    L.append("Each scenario alternates the implementations run by run. Figures are medians (runs per scenario in the table). CPU = user + kernel time from `GetProcessTimes`; peak memory = `PeakWorkingSetSize`. Every run is checked against the server's own request counter (column *all reqs*).\n")

    if b:
        L.append("## Performance\n")
        L.append("| Scenario | runs | go wall | go-nolimit wall | **rs wall** | rs vs go | rs vs go-nolimit | go req/s | go-nolimit req/s | **rs req/s** | CPU go / nolimit / **rs** (s) | peak MB go / nolimit / **rs** | all reqs |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for name, s in b.items():
            g, n, rs = s["go"], s["go-nolimit"], s["rs"]
            ok = all(s[i]["requests_ok"] and s[i]["all_exit_ok"] for i in ("go", "go-nolimit", "rs"))
            L.append(
                f"| {name} | {rs['runs']} | {fmt(g['wall_s'])}s | {fmt(n['wall_s'])}s | **{fmt(rs['wall_s'])}s** | "
                f"{g['wall_s'] / rs['wall_s']:.2f}x | {n['wall_s'] / rs['wall_s']:.2f}x | "
                f"{fmt(g['req_per_s'], 0)} | {fmt(n['req_per_s'], 0)} | **{fmt(rs['req_per_s'], 0)}** | "
                f"{fmt(g['cpu_s'])} / {fmt(n['cpu_s'])} / **{fmt(rs['cpu_s'])}** | "
                f"{fmt(g['peak_ws_mb'], 1)} / {fmt(n['peak_ws_mb'], 1)} / **{fmt(rs['peak_ws_mb'], 1)}** | {'yes' if ok else 'NO'} |"
            )
        L.append("")
        L.append("CPU per request (µs, user+kernel) for the high-volume scenarios:\n")
        L.append("| Scenario | go | go-nolimit | rs |")
        L.append("|---|---|---|---|")
        for name, s in b.items():
            reqs = s["rs"]["server_requests"]
            if reqs >= 10000:
                row = [f"{1e6 * s[i]['cpu_s'] / max(1, s[i]['server_requests']):.0f}" for i in ("go", "go-nolimit", "rs")]
                L.append(f"| {name} | {row[0]} | {row[1]} | **{row[2]}** |")
        L.append("")

    oc = load("official_check.json")
    if oc:
        L.append("## Official ffuf release check\n")
        L.append("Rules out build differences: the maintainers' own `ffuf_2.3.0_windows_amd64.zip` (SHA-256 verified) vs our build of the stock source vs the patched control. 100k requests, median of the listed runs.\n")
        L.append("| Binary | -t | wall | req/s | runs (s) |")
        L.append("|---|---|---|---|---|")
        for k, v in oc.items():
            name, t = k.split(" | ")
            L.append(f"| {name} | {t.replace('-t ', '')} | {v['wall_s']:.2f}s | {v['req_per_s']:,} | {', '.join(str(x) for x in v['runs'])} |")
        L.append("")

    if r:
        L.append("## Reliability\n")
        for name, v in r.items():
            L.append(f"### {name}\n")
            if isinstance(v.get("go"), list):
                L.append("Request targets received by the server, byte for byte:\n")
                L.append("| go | rs |")
                L.append("|---|---|")
                for a, c in zip(v["go"], v["rs"]):
                    L.append(f"| `{a}` | `{c}` |")
                L.append(f"\nIdentical: **{v['identical']}**\n")
                continue
            keys = [k for k in v["go"].keys() if k != "trials"]
            L.append("| metric | go | rs |")
            L.append("|---|---|---|")
            for k in keys:
                L.append(f"| {k} | {v['go'][k]} | {v['rs'][k]} |")
            if "trials" in v["go"]:
                for impl in ("go", "rs"):
                    for i, t in enumerate(v[impl]["trials"]):
                        L.append(f"| {impl} trial {i + 1} | {json.dumps(t)} | |" if impl == "go" else f"| {impl} trial {i + 1} | | {json.dumps(t)} |")
            L.append("")

    if f:
        L.append("## Feature checks\n")
        L.append("| Check | go | rs |")
        L.append("|---|---|---|")
        for name, v in f.items():
            L.append(f"| {name} | {'PASS' if v['go']['ok'] else 'FAIL'}: {v['go']['info']} | {'PASS' if v['rs']['ok'] else 'FAIL'}: {v['rs']['info']} |")
        L.append("")

    with open(os.path.join(HERE, "REPORT.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))
    print("wrote", os.path.join(HERE, "REPORT.md"))


if __name__ == "__main__":
    main()
