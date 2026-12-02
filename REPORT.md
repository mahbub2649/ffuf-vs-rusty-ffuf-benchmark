# ffuf: Go vs Rust port, measured

Machine: 2x Intel(R) Xeon(R) CPU E5-2650 v2 @ 2.60GHz (32 logical CPUs), Windows 10.0.22000. Target: local deterministic Go `net/http` server (`target/main.go`) on 127.0.0.1.

Contenders:

- **go**: upstream ffuf `8d65e03`, built with `go build -trimpath -ldflags "-s -w"`.
- **go-nolimit**: the same source with one change: the dispatch loop waits on the rate ticker only when `-rate` is set. This control shows how fast Go ffuf *could* be.
- **rs**: the Rust port (`rusty-ffuf`, `cargo build --release`).

Each scenario alternates the implementations run by run. Figures are medians (runs per scenario in the table). CPU = user + kernel time from `GetProcessTimes`; peak memory = `PeakWorkingSetSize`. Every run is checked against the server's own request counter (column *all reqs*).

## Performance

| Scenario | runs | go wall | go-nolimit wall | **rs wall** | rs vs go | rs vs go-nolimit | go req/s | go-nolimit req/s | **rs req/s** | CPU go / nolimit / **rs** (s) | peak MB go / nolimit / **rs** | all reqs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| startup (1 request) | 10 | 0.07s | 0.07s | **0.05s** | 1.29x | 1.30x | 15 | 15 | **19** | 0.06 / 0.06 / **0.05** | 13.9 / 13.8 / **9.9** | yes |
| 100k words, -t 40 (default) | 5 | 23.32s | 2.63s | **3.13s** | 7.45x | 0.84x | 4,289 | 38,085 | **31,949** | 15.64 / 35.47 / **17.34** | 38.1 / 52.2 / **19.7** | yes |
| 100k words, -t 100 | 5 | 22.93s | 2.41s | **2.35s** | 9.74x | 1.02x | 4,361 | 41,479 | **42,482** | 16.36 / 34.52 / **19.97** | 38.5 / 59.7 / **24.6** | yes |
| 100k words, -t 200 | 5 | 23.18s | 2.47s | **2.40s** | 9.65x | 1.03x | 4,313 | 40,450 | **41,619** | 17.42 / 34.00 / **19.09** | 38.4 / 65.4 / **29.3** | yes |
| 100k + regex matcher & filters | 5 | 22.96s | 2.81s | **2.33s** | 9.87x | 1.21x | 4,356 | 35,639 | **43,010** | 19.38 / 41.80 / **20.55** | 36.9 / 65.4 / **22.1** | yes |
| 100k + autocalibration | 5 | 23.05s | 2.53s | **2.36s** | 9.78x | 1.07x | 4,339 | 39,579 | **42,435** | 16.77 / 34.70 / **19.50** | 36.0 / 60.8 / **22.8** | yes |
| clusterbomb 1000x100 | 5 | 23.15s | 2.86s | **2.31s** | 10.01x | 1.24x | 4,320 | 34,964 | **43,236** | 18.97 / 38.27 / **18.98** | 29.8 / 51.7 / **23.3** | yes |
| 50k gzip-encoded responses | 5 | 15.65s | 5.78s | **5.85s** | 2.68x | 0.99x | 3,196 | 8,645 | **8,550** | 15.59 / 24.09 / **16.59** | 34.3 / 44.1 / **23.2** | yes |
| 20k @ 20ms server latency, -t 100 | 5 | 9.49s | 4.40s | **4.25s** | 2.23x | 1.04x | 2,107 | 4,542 | **4,705** | 3.14 / 11.83 / **5.92** | 29.0 / 35.2 / **19.1** | yes |
| 2k x 1 MiB bodies, -t 50 | 5 | 1.72s | 1.10s | **1.09s** | 1.57x | 1.01x | 1,163 | 1,814 | **1,829** | 10.23 / 12.08 / **7.28** | 92.7 / 125.8 / **94.6** | yes |
| 1M-word list (memory), -t 200 | 1 | 224.03s | 17.76s | **24.40s** | 9.18x | 0.73x | 4,464 | 56,318 | **40,982** | 143.52 / 296.97 / **200.52** | 162.4 / 207.4 / **86.6** | yes |

CPU per request (µs, user+kernel) for the high-volume scenarios:

| Scenario | go | go-nolimit | rs |
|---|---|---|---|
| 100k words, -t 40 (default) | 156 | 355 | **173** |
| 100k words, -t 100 | 164 | 345 | **200** |
| 100k words, -t 200 | 174 | 340 | **191** |
| 100k + regex matcher & filters | 194 | 418 | **205** |
| 100k + autocalibration | 168 | 347 | **195** |
| clusterbomb 1000x100 | 190 | 383 | **190** |
| 50k gzip-encoded responses | 312 | 482 | **332** |
| 20k @ 20ms server latency, -t 100 | 157 | 591 | **296** |
| 1M-word list (memory), -t 200 | 144 | 297 | **201** |

## Official ffuf release check

Rules out build differences: the maintainers' own `ffuf_2.3.0_windows_amd64.zip` (SHA-256 verified) vs our build of the stock source vs the patched control. 100k requests, median of the listed runs.

| Binary | -t | wall | req/s | runs (s) |
|---|---|---|---|---|
| official ffuf 2.3.0 release | 40 | 22.39s | 4,466 | 21.16, 22.41, 22.39 |
| official ffuf 2.3.0 release | 200 | 23.31s | 4,291 | 23.66, 23.31, 22.52 |
| stock source, our build (8d65e03) | 40 | 22.54s | 4,437 | 22.57, 22.54, 22.14 |
| stock source, our build (8d65e03) | 200 | 22.38s | 4,468 | 22.13, 22.38, 22.41 |
| stock source + 4-line patch | 40 | 2.61s | 38,254 | 2.63, 2.61, 2.61 |
| stock source + 4-line patch | 200 | 2.40s | 41,683 | 2.4, 2.26, 2.4 |

## Reliability

### R1 request integrity & exact results (100k)

| metric | go | rs |
|---|---|---|
| wall_s | 22.69 | 2.38 |
| requests_received | 100000 | 100000 |
| unique_paths | 100000 | 100000 |
| duplicate_requests | 0 | 0 |
| expected_results | 4632 | 4632 |
| reported_results | 4632 | 4632 |
| missing | 0 | 0 |
| spurious | 0 | 0 |
| wrong_status | 0 | 0 |

### R2 flaky target: 10% connection resets (20k x3)

| metric | go | rs |
|---|---|---|
| expected_results | 927 | 927 |
| avg_missing | 0.0 | 0.0 |
| recall_pct | 100.0 | 100.0 |
| go trial 1 | {"wall_s": 5.84, "found": 927, "missing": 0, "spurious": 0, "errors_reported": 0, "requests_sent": 22210} | |
| go trial 2 | {"wall_s": 5.27, "found": 927, "missing": 0, "spurious": 0, "errors_reported": 0, "requests_sent": 22151} | |
| go trial 3 | {"wall_s": 5.26, "found": 927, "missing": 0, "spurious": 0, "errors_reported": 0, "requests_sent": 22217} | |
| rs trial 1 | | {"wall_s": 1.24, "found": 927, "missing": 0, "spurious": 0, "errors_reported": 0, "requests_sent": 22230} |
| rs trial 2 | | {"wall_s": 1.11, "found": 927, "missing": 0, "spurious": 0, "errors_reported": 0, "requests_sent": 22287} |
| rs trial 3 | | {"wall_s": 1.33, "found": 927, "missing": 0, "spurious": 0, "errors_reported": 0, "requests_sent": 22348} |

### R3 -maxtime 5 against a hanging target

| metric | go | rs |
|---|---|---|
| maxtime_s | 5 | 5 |
| wall_s | 120.1 | 5.13 |
| overrun_s | 115.1 | 0.13 |
| exit_code | 0 | 0 |

### R4 request timeouts (-timeout 2, 100 hanging reqs)

| metric | go | rs |
|---|---|---|
| wall_s | 8.11 | 8.13 |
| errors_reported | 100 | 100 |
| expected_errors | 100 | 100 |
| exit_code | 0 | 0 |

### R5 decompression bomb (512 MiB gzip x40)

| metric | go | rs |
|---|---|---|
| wall_s | 0.24 | 0.19 |
| peak_ws_mb | 233.0 | 81.5 |
| peak_private_mb | 273.5 | 119.3 |
| results | 40 | 40 |
| exit_code | 0 | 0 |

### R6 dead target (connection refused, 2k)

| metric | go | rs |
|---|---|---|
| wall_s | 0.82 | 0.34 |
| errors_reported | 2000 | 2000 |
| expected_errors | 2000 | 2000 |
| exit_code | 0 | 0 |

### R7 wire fidelity of tricky payloads

Request targets received by the server, byte for byte:

| go | rs |
|---|---|
| `/raw/%2e%2e/admin` | `/raw/%2e%2e/admin` |
| `/raw/%C3%BCn%C3%AF` | `/raw/%C3%BCn%C3%AF` |
| `/raw/..%2f..%2fetc` | `/raw/..%2f..%2fetc` |
| `/raw/../../etc/passwd` | `/raw/../../etc/passwd` |
| `/raw/./.` | `/raw/./.` |
| `/raw/a%20b` | `/raw/a%20b` |
| `/raw/a//b` | `/raw/a//b` |
| `/raw/frag` | `/raw/frag` |
| `/raw/q?a=1&b=2` | `/raw/q?a=1&b=2` |
| `/raw/x%22y` | `/raw/x%22y` |

Identical: **True**

## Feature checks

| Check | go | rs |
|---|---|---|
| HTTPS (TLS, cert not verified) | PASS: 3/3 matched over HTTP/1.1 | PASS: 3/3 matched over HTTP/1.1 |
| HTTP/2 over TLS (-http2) | PASS: 3/3 matched over HTTP/2 | PASS: 3/3 matched over HTTP/2 |
| custom SNI (-sni) | PASS: 3/3 carried SNI bench.local | PASS: 3/3 carried SNI bench.local |
| Host header override (vhost fuzzing) | PASS: 3/3 sent Host: <word>.example | PASS: 3/3 sent Host: <word>.example |
| HTTP proxy (-x) | PASS: 1000/1000 requests went through the proxy | PASS: 1000/1000 requests went through the proxy |
| replay proxy (-replay-proxy, matches only) | PASS: 20 replayed for 20 matches | PASS: 20 replayed for 20 matches |
| -json newline-delimited output | PASS: 42 records, fields ok=True | PASS: 42 records, fields ok=True |
| -of all (json ejson html md csv ecsv) | PASS: 6 files=True, csv rows=42, json results=42 | PASS: 6 files=True, csv rows=42, json results=42 |
| -od per-result request/response files | PASS: 20 files for 20 matches | PASS: 20 files for 20 matches |
| -audit-log (every request + response) | PASS: {'*ffuf.Config': 1, '*ffuf.Request': 100, '*ffuf.Response': 100} | PASS: {'*ffuf.Config': 1, '*ffuf.Request': 100, '*ffuf.Response': 100} |
| -debug-log | PASS: 3/3 failures logged | PASS: 3/3 failures logged |
| FFUFHASH + -search maps a hash back to its request | PASS: hash 9914a2 -> request line found=True | PASS: hash d2aa32 -> request line found=True |
| -config TOML file | PASS: 20 results, all 200 | PASS: 20 results, all 200 |
| -preflight + -preflight-var (CSRF-style token) | PASS: 3/3 requests carried the captured token | PASS: 3/3 requests carried the captured token |
| -input-cmd (external generator) | PASS: ['w0', 'w1', 'w2', 'w3', 'w4'] | PASS: ['w0', 'w1', 'w2', 'w3', 'w4'] |
| -rate 200 (1000 requests => ~5.0s) | PASS: 1000 req at -rate 200 took 5.09s (ideal 5.0s) | PASS: 1000 req at -rate 200 took 5.25s (ideal 5.0s) |
| -p 0.1 delay (-t 5, 100 requests => ~2s) | PASS: took 2.13s (ideal 2.0s) | PASS: took 2.22s (ideal 2.0s) |
| -se stops on spurious errors | PASS: stopped after 51/10000 requests | PASS: stopped after 51/10000 requests |
| -maxtime-job 2 per recursion job | PASS: job stopped, total 2.50s | PASS: job stopped, total 2.17s |
