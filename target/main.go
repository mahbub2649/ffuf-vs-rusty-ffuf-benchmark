// Benchmark / reliability target for comparing ffuf implementations.
//
// Deterministic: every response is a pure function of the request path, so
// the expected result set for a wordlist is known in advance. The server also
// counts every request it receives per path (raw RequestURI, no cleaning), so
// a harness can verify that each word was requested and that paths were sent
// byte-for-byte (e.g. "../" not collapsed).
package main

import (
	"bytes"
	"compress/gzip"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/json"
	"flag"
	"fmt"
	"hash/fnv"
	"log"
	"math/big"
	mrand "math/rand"
	"net"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

var (
	total    atomic.Int64
	proxied  atomic.Int64
	mu       sync.Mutex
	seen     = map[string]int{}
	record   atomic.Bool
	bigBody  = bytes.Repeat([]byte("A"), 1<<20)
	bombBody []byte
)

func h32(s string) uint32 {
	f := fnv.New32a()
	f.Write([]byte(s))
	return f.Sum32()
}

// Classify is the ground truth: which status / body a /bench/<word> returns.
//   1 in 40 -> 200 with a word-dependent body
//   1 in 97 -> 301 to <word>/
//   1 in 89 -> 403
//   rest    -> 404 "not found"
func classify(word string) (int, []byte) {
	h := h32(word)
	switch {
	case h%40 == 0:
		n := 50 + int(h%500)
		b := make([]byte, n)
		for i := range b {
			if i%7 == 6 {
				b[i] = ' '
			} else if i%61 == 60 {
				b[i] = '\n'
			} else {
				b[i] = 'a' + byte((int(h)+i)%26)
			}
		}
		return 200, b
	case h%97 == 0:
		return 301, nil
	case h%89 == 0:
		return 403, []byte("forbidden")
	}
	return 404, []byte("not found")
}

func main() {
	addr := flag.String("addr", "127.0.0.1:18080", "listen address")
	tlsAddr := flag.String("tlsaddr", "", "optional HTTPS (h2 + http/1.1) listen address, self-signed cert")
	flag.Parse()

	var zb bytes.Buffer
	zw, _ := gzip.NewWriterLevel(&zb, gzip.BestCompression)
	zw.Write(bytes.Repeat([]byte{0}, 512<<20)) // 512 MiB of zeros, ~500 KiB compressed
	zw.Close()
	bombBody = zb.Bytes()

	mux := http.NewServeMux()
	mux.HandleFunc("/__stats", func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		uniq := len(seen)
		dups := 0
		for _, c := range seen {
			if c > 1 {
				dups += c - 1
			}
		}
		out := map[string]interface{}{"total": total.Load(), "unique": uniq, "duplicates": dups, "proxied": proxied.Load()}
		if r.URL.Query().Get("paths") == "1" {
			out["paths"] = seen
		}
		json.NewEncoder(w).Encode(out)
	})
	mux.HandleFunc("/__reset", func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		seen = map[string]int{}
		mu.Unlock()
		total.Store(0)
		proxied.Store(0)
		record.Store(r.URL.Query().Get("record") == "1")
		w.Write([]byte("ok"))
	})
	mainHandler := func(w http.ResponseWriter, r *http.Request) {
		total.Add(1)
		if record.Load() {
			mu.Lock()
			seen[r.RequestURI]++
			mu.Unlock()
		}
		p := r.RequestURI
		// act as a trivial forward proxy for absolute-form requests (-x / -replay-proxy tests)
		if strings.HasPrefix(p, "http://") {
			proxied.Add(1)
			rest := strings.TrimPrefix(p, "http://")
			if i := strings.IndexByte(rest, '/'); i >= 0 {
				p = rest[i:]
			} else {
				p = "/"
			}
		}
		if i := strings.IndexByte(p, '?'); i >= 0 {
			p = p[:i]
		}
		switch {
		case strings.HasPrefix(p, "/bench/"):
			word := strings.TrimPrefix(p, "/bench/")
			code, body := classify(word)
			if code == 301 {
				w.Header().Set("Location", p+"/")
			}
			w.Header().Set("Content-Type", "text/html")
			w.WriteHeader(code)
			w.Write(body)
		case strings.HasPrefix(p, "/slow/"):
			// /slow/<ms>/<word>
			rest := strings.TrimPrefix(p, "/slow/")
			parts := strings.SplitN(rest, "/", 2)
			ms, _ := strconv.Atoi(parts[0])
			time.Sleep(time.Duration(ms) * time.Millisecond)
			word := ""
			if len(parts) > 1 {
				word = parts[1]
			}
			code, body := classify(word)
			w.WriteHeader(code)
			w.Write(body)
		case strings.HasPrefix(p, "/flaky/"):
			// ~10% of requests get the TCP connection slammed shut mid-request
			word := strings.TrimPrefix(p, "/flaky/")
			if mrand.Intn(10) == 0 {
				hj, ok := w.(http.Hijacker)
				if ok {
					c, _, err := hj.Hijack()
					if err == nil {
						if tc, ok := c.(*net.TCPConn); ok {
							tc.SetLinger(0)
						}
						c.Close()
						return
					}
				}
			}
			code, body := classify(word)
			w.WriteHeader(code)
			w.Write(body)
		case strings.HasPrefix(p, "/hang/"):
			// never answers until the client gives up
			<-r.Context().Done()
		case strings.HasPrefix(p, "/gzip/"):
			word := strings.TrimPrefix(p, "/gzip/")
			code, body := classify(word)
			if strings.Contains(r.Header.Get("Accept-Encoding"), "gzip") {
				var b bytes.Buffer
				gz := gzip.NewWriter(&b)
				gz.Write(bytes.Repeat(body, 20))
				gz.Close()
				w.Header().Set("Content-Encoding", "gzip")
				w.WriteHeader(code)
				w.Write(b.Bytes())
				return
			}
			w.WriteHeader(code)
			w.Write(bytes.Repeat(body, 20))
		case strings.HasPrefix(p, "/big/"):
			w.Write(bigBody)
		case strings.HasPrefix(p, "/bomb/"):
			w.Header().Set("Content-Encoding", "gzip")
			w.Write(bombBody)
		case strings.HasPrefix(p, "/reflect/"):
			fmt.Fprintf(w, "reflected: %s", strings.TrimPrefix(p, "/reflect/"))
		case strings.HasPrefix(p, "/proto/"):
			sni := ""
			if r.TLS != nil {
				sni = r.TLS.ServerName
			}
			fmt.Fprintf(w, "proto=%s sni=%s host=%s", r.Proto, sni, r.Host)
		case strings.HasPrefix(p, "/raw/"):
			// echo the exact request-target the client sent
			fmt.Fprintf(w, "target=%s", r.RequestURI)
		default:
			w.WriteHeader(404)
			w.Write([]byte("not found"))
		}
	}

	// Route by hand: http.ServeMux cleans paths and 301-redirects anything with
	// "..", "." or "//" before a handler sees it, which would hide exactly the
	// payloads the fidelity test needs to observe.
	root := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/__") {
			mux.ServeHTTP(w, r)
			return
		}
		mainHandler(w, r)
	})
	srv := &http.Server{Addr: *addr, Handler: root, ReadHeaderTimeout: 30 * time.Second}
	if *tlsAddr != "" {
		go func() {
			key, _ := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
			tmpl := &x509.Certificate{
				SerialNumber: big.NewInt(1),
				Subject:      pkix.Name{CommonName: "bench.local"},
				NotBefore:    time.Now().Add(-time.Hour),
				NotAfter:     time.Now().Add(24 * time.Hour),
				DNSNames:     []string{"bench.local", "localhost"},
			}
			der, _ := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
			cert := tls.Certificate{Certificate: [][]byte{der}, PrivateKey: key}
			ts := &http.Server{
				Addr:      *tlsAddr,
				Handler:   root,
				TLSConfig: &tls.Config{Certificates: []tls.Certificate{cert}, NextProtos: []string{"h2", "http/1.1"}},
				// record which protocol + SNI arrived, for the TLS checks
				ConnState: nil,
			}
			log.Printf("bench target TLS listening on %s", *tlsAddr)
			log.Fatal(ts.ListenAndServeTLS("", ""))
		}()
	}
	log.Printf("bench target listening on %s", *addr)
	log.Fatal(srv.ListenAndServe())
}
