<div align="center">

# ffuf-vs-rusty-ffuf-benchmark

**A reproducible, ground-truth test bench comparing [ffuf](https://github.com/ffuf/ffuf) (Go) with [rusty-ffuf](https://github.com/mahbub2649/rusty-ffuf) (Rust).**
Performance, reliability, feature parity and result-set parity, measured rather than claimed.

![Parity](https://img.shields.io/badge/parity-22%2F22_identical-brightgreen)
![Features](https://img.shields.io/badge/features-19%2F19_both-brightgreen)
![Reliability](https://img.shields.io/badge/reliability-7_tests-blue)
![Perf](https://img.shields.io/badge/perf-11_scenarios_×_5_runs-blue)

</div>

---

## Credit

The thing being measured, and the reference everything is checked against, is **[ffuf](https://github.com/ffuf/ffuf)** by **[Joona Hoikkala (@joohoi)](https://github.com/joohoi)** and the [ffuf contributors](https://github.com/ffuf/ffuf/graphs/contributors). rusty-ffuf is a port of their work. This repo vendors an unmodified-but-for-four-lines copy of ffuf (`ffuf-go-nolimit/`, MIT, original LICENSE kept) as a control. Go [star ffuf](https://github.com/ffuf/ffuf).

---

## Headline results

Windows 10 (build 22000) · 2× Xeon E5-2650 v2 (32 logical CPUs) · local loopback target · medians of 5 alternating runs.

| Scenario | ffuf (stock) | ffuf, ticker patched | **rusty-ffuf** |
|---|---|---|---|
| 100k words, `-t 40` | 23.32 s | **2.63 s** | 3.13 s |
| 100k words, `-t 100` | 22.93 s | 2.41 s | **2.35 s** |
| 100k words, `-t 200` | 23.18 s | 2.47 s | **2.40 s** |
| 100k + regex matcher & filters | 22.96 s | 2.81 s | **2.33 s** |
| 100k + autocalibration | 23.05 s | 2.53 s | **2.36 s** |
| clusterbomb 1000 × 100 | 23.15 s | 2.86 s | **2.31 s** |
| 50k gzip responses | 15.65 s | **5.78 s** | 5.85 s |
| 20k @ 20 ms latency | 9.49 s | 4.40 s | **4.25 s** |
| 2k × 1 MiB bodies | 1.72 s | 1.10 s | **1.09 s** |
| 1M-word list, `-t 200` | 224.03 s | **17.76 s** | 24.40 s |

| Resource use | ffuf (stock) | ffuf, ticker patched | **rusty-ffuf** |
|---|---|---|---|
| CPU for 1M requests | 144 s | 297 s | **201 s** |
| Peak memory, 1M-word list | 162 MB | 207 MB | **87 MB** |
| Peak memory, 100k `-t 200` | 38 MB | 65 MB | **29 MB** |

| Reliability | ffuf | **rusty-ffuf** |
|---|---|---|
| R1: 100k requests, results vs ground truth | 4,632 / 4,632, 0 dupes | 4,632 / 4,632, 0 dupes |
| R2: 10% of connections reset, recall | 100 % | 100 % |
| R3: `-maxtime 5` vs a hung server | **120.1 s** | **5.13 s** |
| R4: 100 hung requests, `-timeout 2` | 8.11 s, 100 errors | 8.13 s, 100 errors |
| R5: 40 × 512 MiB gzip bombs, peak RAM | 233 MB | **82 MB** |
| R6: dead target, 2k requests | 0.82 s | **0.34 s** |
| R7: tricky payloads (`../`, `a//b`, `%2e%2e`, UTF-8…) on the wire | identical | identical |

Every table cell is generated from `out/*.json` by `report.py`. The full tables, including per-request CPU, are in **[REPORT.md](REPORT.md)**.

### Read this before quoting a number

**Stock ffuf on Windows is capped at about 4,400 req/s by one line.** Its dispatch loop waits on a 1 µs `time.Ticker` before *every* request, even with no `-rate`. The ticker can't really tick that fast, so throughput stays flat no matter how many threads you give it (4,289 → 4,361 → 4,313 req/s at `-t` 40 / 100 / 200). [`ffuf-bottleneck.html`](ffuf-bottleneck.html) explains it with code and diagrams.

That's why the bench has a **control**: ffuf with only that wait made conditional ([`patches/ticker-only-when-rate-set.patch`](patches/ticker-only-when-rate-set.patch), 4 lines). Against the control:

- rusty-ffuf is **faster in 7 of 11 scenarios**, roughly tied in 2, and **slower in 2**: `-t 40` (3.13 s vs 2.63 s) and the 1M-word run (24.4 s vs 17.8 s).
- It uses **about half the CPU** and **less than half the peak memory** throughout.

#### "Maybe it's just how you built Go ffuf?" No: the official release does the same

All the stock numbers above come from our own build of the ffuf source (`go build -trimpath -ldflags "-s -w"`). To rule out the build, [`official_check.py`](official_check.py) runs the same 100k-request test against the **maintainers' own Windows binary**: `ffuf_2.3.0_windows_amd64.zip` from [ffuf's v2.3.0 release](https://github.com/ffuf/ffuf/releases/tag/v2.3.0), SHA-256 checked against the published `ffuf_2.3.0_checksums.txt`. Median of 3 runs:

| Binary | `-t 40` | `-t 200` |
|---|---|---|
| **Official ffuf 2.3.0 release (unmodified)** | 22.39 s · 4,466 req/s | 23.31 s · 4,291 req/s |
| Stock source, our build (`8d65e03` = v2.3.0 + 7) | 22.54 s · 4,437 req/s | 22.38 s · 4,468 req/s |
| Stock source + 4-line patch | 2.61 s · 38,254 req/s | 2.40 s · 41,683 req/s |

The official release hits the same ~4,400 req/s ceiling, unchanged by 5× more threads, and our build is within noise of it. v2.3.0's own `pkg/engine/job.go` contains the same unconditional `<-j.Rate.RateLimiter.C` (line 360). Only removing that wait lifts the cap. Raw data: [`out/official_check.json`](out/official_check.json).

So "10× faster than ffuf" is true of the ffuf people actually run on Windows today, and mostly comes from that one line. Measured against the best Go can do, the honest summary is "comparable speed, half the resources". Results were measured on Windows only; Go's timers are finer-grained on Linux and macOS, where the stock cap is probably much higher. Linux runs are very welcome.

---

## What's in here

| Path | What it is |
|---|---|
| [`target/`](target/main.go) | Deterministic Go test server. Every response is a pure function of the request path, so any wordlist has a known ground truth. It records each raw request-target (no path cleaning), can simulate latency, gzip, 1 MiB bodies, decompression bombs, hangs and connection resets, and acts as an HTTP proxy. `-tlsaddr` adds HTTPS + HTTP/2. |
| [`parity.py`](parity.py) | 22 scenarios; asserts both implementations return **identical result sets** from `-of json`. |
| [`features.py`](features.py) | 19 feature checks per implementation: TLS, HTTP/2, SNI, Host override, `-x`, `-replay-proxy`, `-json`, `-of all`, `-od`, `-audit-log`, `-debug-log`, FFUFHASH `-search`, `-config`, `-preflight`, `-input-cmd`, `-rate`, `-p`, `-se`, `-maxtime-job`. |
| [`reliability.py`](reliability.py) | 7 tests scored against ground truth (R1–R7 above). |
| [`bench.py`](bench.py) | 11 performance scenarios. Wall time, CPU (`GetProcessTimes`) and peak memory (`GetProcessMemoryInfo`) per process; runs alternate between implementations; each run is checked against the server's request counter so skipped requests can't win. |
| [`official_check.py`](official_check.py) | Runs the throughput test against the **official ffuf 2.3.0 Windows release** next to our build and the control, to rule out build differences. |
| [`report.py`](report.py) | Renders `out/*.json` into [`REPORT.md`](REPORT.md). |
| [`gen_wordlists.py`](gen_wordlists.py) | Seeded, deterministic wordlists (1 → 1M words). |
| [`ffuf-go-nolimit/`](ffuf-go-nolimit/) | The control: ffuf `8d65e03` + the 4-line patch. |
| [`out/`](out/) | Raw results from the published run. |
| [`ffuf-bottleneck.html`](ffuf-bottleneck.html) | Illustrated explanation of the ticker bottleneck. |
| [`noob-tutorial.html`](noob-tutorial.html) | Beginner's guide to rusty-ffuf, using this bench's target as a safe practice server. |

## Reproduce it

You need Go ≥ 1.26, Rust (stable), Python 3, and Windows: the harness reads Win32 process counters via `ctypes`. Porting `measure()` to `/proc` or `getrusage` for Linux is a welcome PR.

```bash
git clone https://github.com/mahbub2649/ffuf-vs-rusty-ffuf-benchmark && cd ffuf-vs-rusty-ffuf-benchmark
mkdir bin

# 1. stock ffuf at the ported commit
git clone https://github.com/ffuf/ffuf ../ffuf && git -C ../ffuf checkout 8d65e03
(cd ../ffuf && go build -trimpath -ldflags "-s -w" -o ../ffuf-vs-rusty-ffuf-benchmark/bin/ffuf-go.exe .)

# 1b. (optional) the official ffuf release, to rule out build differences
gh release download v2.3.0 -R ffuf/ffuf -p "ffuf_2.3.0_windows_amd64.zip" -p "ffuf_2.3.0_checksums.txt" -D official
(cd official && sha256sum -c --ignore-missing ffuf_2.3.0_checksums.txt && unzip -o ffuf_2.3.0_windows_amd64.zip)

# 2. the control (ffuf + 4-line patch, vendored here)
(cd ffuf-go-nolimit && go build -trimpath -ldflags "-s -w" -o ../bin/ffuf-go-nolimit.exe .)

# 3. rusty-ffuf: build it...
git clone https://github.com/mahbub2649/rusty-ffuf ../rusty-ffuf
(cd ../rusty-ffuf && cargo build --release) && cp ../rusty-ffuf/target/release/ffuf.exe bin/ffuf-rs.exe
#    ...or use the published Windows release
#    gh release download v0.1.0 -R mahbub2649/rusty-ffuf -D rel && (cd rel && sha256sum -c checksums.txt && unzip rusty-ffuf_0.1.0_windows_amd64.zip) && cp rel/ffuf.exe bin/ffuf-rs.exe

# 4. target server + wordlists
(cd target && go build -o ../bin/target.exe .)
python -I gen_wordlists.py

# 5. run (server in a second terminal)
bin/target.exe -addr 127.0.0.1:18080 -tlsaddr 127.0.0.1:18443
python -I parity.py
python -I features.py
python -I reliability.py
python -I bench.py 5        # ~30 min; `python -I bench.py 3 "-t 200"` to filter scenarios
python -I official_check.py # official release vs our build vs control (~5 min)
python -I report.py         # -> REPORT.md
```

## Method notes

- **Fairness:** all three binaries share the same machine, target, wordlists and flags (`-noninteractive -s`, output to `/dev/null`). Runs alternate in forward and reverse order so no implementation always runs on a warm or cold system.
- **Integrity:** a run only counts if the server received at least the expected number of requests (`all reqs` column in REPORT.md).
- **Ground truth:** the target classifies each word with FNV-1a (1/40 → 200, 1/97 → 301, 1/89 → 403, else 404). `reliability.py` recomputes that in Python, so "correct results" means exactly the right set, not just the same set as ffuf.
- **Loopback caveat:** client and server share 32 CPUs, so near 40k req/s the server is part of the bottleneck. CPU-per-request (in REPORT.md) is the cleaner efficiency signal there. Against real remote targets, network latency dominates and both tools mostly wait.
- **Bugs this bench caught in rusty-ffuf before publication:** missing transport retries (R2 recall was 99.2 %), a 2 s Windows loopback penalty on refused connects (R6 took 163 s), non-UTF-8 payload bytes sent incorrectly (parity), and a dispatcher that was slower than Go. All are fixed, and the published numbers are from the final build.

## License

MIT. See [LICENSE](LICENSE). `ffuf-go-nolimit/` keeps ffuf's original MIT license and copyright (© 2021 Joona Hoikkala).
