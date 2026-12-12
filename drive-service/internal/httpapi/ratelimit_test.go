package httpapi

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/s-zhi/subtitles-ai-drive/internal/config"
	driveclient "github.com/s-zhi/subtitles-ai-drive/internal/drive"
	"github.com/s-zhi/subtitles-ai-drive/internal/oauth"
	"github.com/s-zhi/subtitles-ai-drive/internal/store"
	"github.com/s-zhi/subtitles-ai-drive/internal/transfer"
)

type fakeClock struct {
	mu  sync.Mutex
	now time.Time
}

func newFakeClock() *fakeClock {
	return &fakeClock{now: time.Date(2026, 8, 26, 12, 0, 0, 0, time.UTC)}
}

func (c *fakeClock) Now() time.Time {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.now
}

func (c *fakeClock) Advance(d time.Duration) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.now = c.now.Add(d)
}

func newTestServerWithRateRules(t *testing.T, rules map[string]RateLimitRule, clock *fakeClock) *Server {
	t.Helper()
	cfg := config.Default()
	cfg.DataDir = t.TempDir()
	cfg.PythonBaseURL = ""
	if err := cfg.EnsureDataDir(); err != nil {
		t.Fatal(err)
	}
	state, err := store.Open(filepath.Join(cfg.DataDir, "state.json"))
	if err != nil {
		t.Fatal(err)
	}
	auth := oauth.NewManager(&cfg)
	drive := &taskFolderDriveStub{}
	transfers := transfer.NewManager(&cfg, state, driveclient.NewClient(&cfg, auth, state))
	var nowFn func() time.Time
	if clock != nil {
		nowFn = clock.Now
	}
	return newServerWithRateLimiters(&cfg, auth, drive, transfers, state, rules, nowFn)
}

func assertRateLimitedResponse(t *testing.T, resp *httptest.ResponseRecorder) {
	t.Helper()
	if resp.Code != http.StatusTooManyRequests {
		t.Fatalf("status = %d, want 429; body=%s", resp.Code, resp.Body.String())
	}
	if resp.Header().Get("Retry-After") == "" {
		t.Fatal("expected non-empty Retry-After header on 429 response")
	}
	var payload map[string]any
	if err := json.Unmarshal(resp.Body.Bytes(), &payload); err != nil {
		t.Fatalf("decode 429 body: %v", err)
	}
	if payload["error"] != "请求过于频繁，请稍后再试" {
		t.Fatalf("error = %v, want 请求过于频繁，请稍后再试", payload["error"])
	}
}

// TestRateLimitEndpointsReturn429AndKeepHealthExempt 验证核心端点限流生效、返回 429 且不阻断健康检查与预检。
func TestRateLimitEndpointsReturn429AndKeepHealthExempt(t *testing.T) {
	t.Parallel()
	clock := newFakeClock()
	rules := map[string]RateLimitRule{
		rateCategoryFilesList:          {Capacity: 2, FillRate: 0.5, MaxBuckets: 100},
		rateCategoryUploadCreate:       {Capacity: 1, FillRate: 0.2, MaxBuckets: 100},
		rateCategoryUploadChunk:        {Capacity: 2, FillRate: 1.0, MaxBuckets: 100},
		rateCategoryFileImport:         {Capacity: 1, FillRate: 0.1, MaxBuckets: 100},
		rateCategoryFolderUploadCreate: {Capacity: 1, FillRate: 0.1, MaxBuckets: 100},
	}
	server := newTestServerWithRateRules(t, rules, clock)

	cases := []struct {
		name      string
		makeReq   func() *http.Request
		allowHits int
		wantOK    int
	}{
		{
			name: "GET /api/drive/files",
			makeReq: func() *http.Request {
				return httptest.NewRequest(http.MethodGet, "/api/drive/files", nil)
			},
			allowHits: 2,
			wantOK:    http.StatusOK,
		},
		{
			name: "POST /api/drive/uploads",
			makeReq: func() *http.Request {
				req := httptest.NewRequest(http.MethodPost, "/api/drive/uploads", nil)
				req.Header.Set("X-Upload-Length", "10")
				return req
			},
			allowHits: 1,
			wantOK:    http.StatusCreated,
		},
		{
			name: "PATCH /api/drive/uploads/{id}",
			makeReq: func() *http.Request {
				return httptest.NewRequest(http.MethodPatch, "/api/drive/uploads/missing-id", bytes.NewBufferString("abc"))
			},
			allowHits: 2,
			wantOK:    http.StatusNotFound,
		},
		{
			name: "POST /api/drive/files/{id}/import",
			makeReq: func() *http.Request {
				return httptest.NewRequest(http.MethodPost, "/api/drive/files/file-1/import", nil)
			},
			allowHits: 1,
			wantOK:    http.StatusBadRequest,
		},
		{
			name: "POST /api/drive/folder-uploads",
			makeReq: func() *http.Request {
				req := httptest.NewRequest(
					http.MethodPost,
					"/api/drive/folder-uploads",
					bytes.NewBufferString(`{"entries":[{"relativePath":"v.mp4","size":1}]}`),
				)
				req.Header.Set("Content-Type", "application/json")
				return req
			},
			allowHits: 1,
			wantOK:    http.StatusCreated,
		},
	}

	for _, tc := range cases {
		for i := 0; i < tc.allowHits; i++ {
			req := tc.makeReq()
			req.RemoteAddr = "127.0.0.1:5000"
			resp := httptest.NewRecorder()
			server.ServeHTTP(resp, req)
			if resp.Code != tc.wantOK {
				t.Fatalf("%s hit #%d status = %d, want %d; body=%s", tc.name, i+1, resp.Code, tc.wantOK, resp.Body.String())
			}
		}

		blockedReq := tc.makeReq()
		blockedReq.RemoteAddr = "127.0.0.1:5000"
		blockedReq.Header.Set("Origin", "http://127.0.0.1:8000")
		blockedResp := httptest.NewRecorder()
		server.ServeHTTP(blockedResp, blockedReq)
		assertRateLimitedResponse(t, blockedResp)
		if got := blockedResp.Header().Get("Access-Control-Allow-Origin"); got != "http://127.0.0.1:8000" {
			t.Fatalf("%s 429 missing CORS header: got %q", tc.name, got)
		}
	}

	// /healthz 和 OPTIONS 预检不应被限流阻断。
	for i := 0; i < 5; i++ {
		healthReq := httptest.NewRequest(http.MethodGet, "/healthz", nil)
		healthReq.RemoteAddr = "127.0.0.1:5000"
		healthResp := httptest.NewRecorder()
		server.ServeHTTP(healthResp, healthReq)
		if healthResp.Code != http.StatusOK {
			t.Fatalf("/healthz status = %d, want 200", healthResp.Code)
		}

		optReq := httptest.NewRequest(http.MethodOptions, "/api/drive/uploads", nil)
		optReq.RemoteAddr = "127.0.0.1:5000"
		optResp := httptest.NewRecorder()
		server.ServeHTTP(optResp, optReq)
		if optResp.Code != http.StatusNoContent {
			t.Fatalf("OPTIONS status = %d, want 204", optResp.Code)
		}
	}
}

// TestUploadCreateAndChunkUseIndependentBuckets 验证上传创建与分片写入不共用同一限流额度。
func TestUploadCreateAndChunkUseIndependentBuckets(t *testing.T) {
	t.Parallel()
	clock := newFakeClock()
	rules := map[string]RateLimitRule{
		rateCategoryUploadCreate: {Capacity: 1, FillRate: 0.1, MaxBuckets: 100},
		rateCategoryUploadChunk:  {Capacity: 4, FillRate: 1.0, MaxBuckets: 100},
	}
	server := newTestServerWithRateRules(t, rules, clock)

	createReq := httptest.NewRequest(http.MethodPost, "/api/drive/uploads", nil)
	createReq.RemoteAddr = "127.0.0.1:5100"
	createReq.Header.Set("X-Upload-Length", "4")
	createResp := httptest.NewRecorder()
	server.ServeHTTP(createResp, createReq)
	if createResp.Code != http.StatusCreated {
		t.Fatalf("create status = %d body=%s", createResp.Code, createResp.Body.String())
	}
	var created struct {
		ID string `json:"id"`
	}
	if err := json.Unmarshal(createResp.Body.Bytes(), &created); err != nil {
		t.Fatal(err)
	}

	// 再次创建上传应触发 429，但不影响已有上传的分片 PATCH。
	secondCreate := httptest.NewRequest(http.MethodPost, "/api/drive/uploads", nil)
	secondCreate.RemoteAddr = "127.0.0.1:5100"
	secondCreate.Header.Set("X-Upload-Length", "4")
	secondCreateResp := httptest.NewRecorder()
	server.ServeHTTP(secondCreateResp, secondCreate)
	assertRateLimitedResponse(t, secondCreateResp)

	for offset, chunk := range []string{"a", "b", "c"} {
		patchReq := httptest.NewRequest(http.MethodPatch, "/api/drive/uploads/"+created.ID, bytes.NewBufferString(chunk))
		patchReq.RemoteAddr = "127.0.0.1:5100"
		patchReq.Header.Set("X-Upload-Offset", string(rune('0'+offset)))
		patchResp := httptest.NewRecorder()
		server.ServeHTTP(patchResp, patchReq)
		if patchResp.Code != http.StatusNoContent {
			t.Fatalf("chunk %d status = %d, want 204; body=%s", offset, patchResp.Code, patchResp.Body.String())
		}
	}
}

// TestRateLimitIPIsolationAndAntiSpoofing 验证不同 IP 隔离且忽略伪造的 X-Forwarded-For / X-Real-IP。
func TestRateLimitIPIsolationAndAntiSpoofing(t *testing.T) {
	t.Parallel()
	clock := newFakeClock()
	limiter := newTokenBucketLimiterWithClock(RateLimitRule{
		Capacity:   1,
		FillRate:   0.1,
		MaxBuckets: 100,
	}, clock.Now)

	reqIP1 := httptest.NewRequest(http.MethodGet, "/api/drive/files", nil)
	reqIP1.RemoteAddr = "127.0.0.1:1001"
	if ok, _ := limiter.Allow(clientIP(reqIP1)); !ok {
		t.Fatal("first request from IP1 should pass")
	}

	// 同 IP 不同端口、即使携带伪造代理头也必须被限流。
	spoofedReq := httptest.NewRequest(http.MethodGet, "/api/drive/files", nil)
	spoofedReq.RemoteAddr = "[::ffff:127.0.0.1]:2002"
	spoofedReq.Header.Set("X-Forwarded-For", "203.0.113.9")
	spoofedReq.Header.Set("X-Real-IP", "198.51.100.8")
	if ok, retryAfter := limiter.Allow(clientIP(spoofedReq)); ok || retryAfter < 1 {
		t.Fatalf("spoofed same-IP request should be blocked, ok=%v retryAfter=%d", ok, retryAfter)
	}

	// 真实不同 IP 不受影响。
	reqIP2 := httptest.NewRequest(http.MethodGet, "/api/drive/files", nil)
	reqIP2.RemoteAddr = "127.0.0.2:1001"
	if ok, _ := limiter.Allow(clientIP(reqIP2)); !ok {
		t.Fatal("different client IP should have independent bucket")
	}
}

// TestTokenBucketRecoveryAndStateReclamation 验证令牌桶按速率恢复，且回收过期桶不会重置未恢复桶的配额。
func TestTokenBucketRecoveryAndStateReclamation(t *testing.T) {
	t.Parallel()
	clock := newFakeClock()
	limiter := newTokenBucketLimiterWithClock(RateLimitRule{
		Capacity:   2,
		FillRate:   0.1, // 每 10 秒恢复 1 个令牌，20 秒满桶
		MaxBuckets: 2,
	}, clock.Now)

	// IP-1 在 t=0 消耗 1 个令牌（剩余 1/2，10s 后满桶）。
	if ok, _ := limiter.Allow("10.0.0.1"); !ok {
		t.Fatal("IP-1 first request should pass")
	}

	// t=12s 时 IP-2 连续消耗 2 个令牌（剩余 0/2，20s 后才满桶）。
	clock.Advance(12 * time.Second)
	if ok, _ := limiter.Allow("10.0.0.2"); !ok {
		t.Fatal("IP-2 first request should pass")
	}
	if ok, _ := limiter.Allow("10.0.0.2"); !ok {
		t.Fatal("IP-2 second request should pass")
	}
	if ok, retryAfter := limiter.Allow("10.0.0.2"); ok || retryAfter != 10 {
		t.Fatalf("IP-2 third request got ok=%v retryAfter=%d, want false/10", ok, retryAfter)
	}

	// t=15s 时：IP-1 已完全回满（1 + 15*0.1 >= 2），IP-2 仅有 0.3 个令牌（仍被限流）。
	// 此时 IP-3 到来触发超上限清理：应仅回收已满的 IP-1，保留并继续限流 IP-2。
	clock.Advance(3 * time.Second)
	if ok, _ := limiter.Allow("10.0.0.3"); !ok {
		t.Fatal("IP-3 request should pass")
	}
	if count := limiter.BucketCount(); count != 2 {
		t.Fatalf("bucket count after reclaim = %d, want 2", count)
	}
	if ok, _ := limiter.Allow("10.0.0.2"); ok {
		t.Fatal("IP-2 depleted quota must not be reset by bucket reclamation")
	}

	// 再推进 8 秒（累计距 IP-2 耗尽 11 秒 -> 1.1 令牌），IP-2 应恢复 1 次请求能力。
	clock.Advance(8 * time.Second)
	if ok, _ := limiter.Allow("10.0.0.2"); !ok {
		t.Fatal("IP-2 should recover 1 token after 11s")
	}
	if ok, _ := limiter.Allow("10.0.0.2"); ok {
		t.Fatal("IP-2 should be limited again after consuming recovered token")
	}

	// 长期静默回满后访问，桶应被移除避免内存常驻。
	clock.Advance(30 * time.Second)
	if ok, _ := limiter.Allow("10.0.0.2"); !ok {
		t.Fatal("IP-2 should pass after full recovery")
	}
	if ok, _ := limiter.Allow("10.0.0.2"); !ok {
		t.Fatal("IP-2 should have full capacity=2 after recovery")
	}
}

// TestTokenBucketConcurrentSafety 验证并发请求下的计数精确性与竞态安全。
func TestTokenBucketConcurrentSafety(t *testing.T) {
	t.Parallel()
	clock := newFakeClock()
	limiter := newTokenBucketLimiterWithClock(RateLimitRule{
		Capacity:   5,
		FillRate:   0,
		MaxBuckets: 100,
	}, clock.Now)

	const total = 40
	var allowed atomic.Int64
	var blocked atomic.Int64
	var wg sync.WaitGroup

	for i := 0; i < total; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if ok, _ := limiter.Allow("127.0.0.1"); ok {
				allowed.Add(1)
			} else {
				blocked.Add(1)
			}
		}()
	}
	wg.Wait()

	if allowed.Load() != 5 || blocked.Load() != total-5 {
		t.Fatalf("allowed=%d blocked=%d, want 5 and %d", allowed.Load(), blocked.Load(), total-5)
	}
}
