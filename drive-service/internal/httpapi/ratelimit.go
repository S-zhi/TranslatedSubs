package httpapi

import (
	"container/list"
	"math"
	"net"
	"net/http"
	"strings"
	"sync"
	"time"
)

const defaultMaxBuckets = 1000

const (
	rateCategoryFilesList          = "files_list"
	rateCategoryUploadCreate       = "upload_create"
	rateCategoryUploadChunk        = "upload_chunk"
	rateCategoryFileImport         = "file_import"
	rateCategoryFolderUploadCreate = "folder_upload_create"
	rateCategoryFolderEntryUpload  = "folder_entry_upload"
	rateCategoryOAuthStart         = "oauth_start"
	rateCategoryAPIDefault         = "api_default"
)

// RateLimitRule 描述单个路由分组的令牌桶限流参数。
type RateLimitRule struct {
	Capacity   float64
	FillRate   float64
	MaxBuckets int
}

type bucketEntry struct {
	ip       string
	tokens   float64
	lastTime time.Time
}

// TokenBucketLimiter 按客户端 IP 维护内存令牌桶，支持并发安全访问与过期状态回收。
type TokenBucketLimiter struct {
	mu         sync.Mutex
	capacity   float64
	fillRate   float64
	maxBuckets int
	now        func() time.Time
	buckets    map[string]*list.Element
	order      *list.List
}

// NewTokenBucketLimiter 创建一个使用系统时钟的内存令牌桶限流器。
func NewTokenBucketLimiter(rule RateLimitRule) *TokenBucketLimiter {
	return newTokenBucketLimiterWithClock(rule, time.Now)
}

func newTokenBucketLimiterWithClock(rule RateLimitRule, now func() time.Time) *TokenBucketLimiter {
	maxBuckets := rule.MaxBuckets
	if maxBuckets <= 0 {
		maxBuckets = defaultMaxBuckets
	}
	if now == nil {
		now = time.Now
	}
	return &TokenBucketLimiter{
		capacity:   rule.Capacity,
		fillRate:   rule.FillRate,
		maxBuckets: maxBuckets,
		now:        now,
		buckets:    make(map[string]*list.Element),
		order:      list.New(),
	}
}

// Allow 判断给定 IP 的本次请求是否放行，被限流时返回建议等待秒数（至少 1 秒）。
func (l *TokenBucketLimiter) Allow(ip string) (bool, int) {
	if l.capacity <= 0 {
		return false, 1
	}
	now := l.now()

	l.mu.Lock()
	defer l.mu.Unlock()

	elem := l.buckets[ip]
	tokens := l.capacity
	if elem != nil {
		entry := elem.Value.(*bucketEntry)
		delta := now.Sub(entry.lastTime).Seconds()
		if delta < 0 {
			delta = 0
		}
		tokens = math.Min(l.capacity, entry.tokens+delta*l.fillRate)
	}

	allowed := false
	retryAfter := 0
	if tokens >= 1.0 {
		tokens -= 1.0
		allowed = true
	} else {
		retryAfter = retryAfterSeconds(tokens, l.fillRate)
	}

	if tokens < l.capacity {
		if elem != nil {
			entry := elem.Value.(*bucketEntry)
			entry.tokens = tokens
			entry.lastTime = now
			l.order.MoveToBack(elem)
		} else {
			entry := &bucketEntry{
				ip:       ip,
				tokens:   tokens,
				lastTime: now,
			}
			l.buckets[ip] = l.order.PushBack(entry)
		}
	} else if elem != nil {
		l.removeElement(elem)
	}

	if len(l.buckets) > l.maxBuckets {
		l.reclaimExpired(now)
		for len(l.buckets) > l.maxBuckets {
			front := l.order.Front()
			if front == nil {
				break
			}
			l.removeElement(front)
		}
	}

	return allowed, retryAfter
}

// BucketCount 返回当前正在跟踪的未满 IP 桶数量。
func (l *TokenBucketLimiter) BucketCount() int {
	l.mu.Lock()
	defer l.mu.Unlock()
	return len(l.buckets)
}

func (l *TokenBucketLimiter) reclaimExpired(now time.Time) {
	for elem := l.order.Front(); elem != nil; {
		next := elem.Next()
		entry := elem.Value.(*bucketEntry)
		delta := now.Sub(entry.lastTime).Seconds()
		if delta < 0 {
			delta = 0
		}
		if entry.tokens+delta*l.fillRate >= l.capacity {
			l.removeElement(elem)
		}
		elem = next
	}
}

func (l *TokenBucketLimiter) removeElement(elem *list.Element) {
	entry := elem.Value.(*bucketEntry)
	delete(l.buckets, entry.ip)
	l.order.Remove(elem)
}

func retryAfterSeconds(tokens, fillRate float64) int {
	if fillRate <= 0 {
		return 1
	}
	needed := 1.0 - tokens
	if needed <= 0 {
		return 1
	}
	seconds := int(math.Ceil(needed / fillRate))
	if seconds < 1 {
		return 1
	}
	return seconds
}

// DefaultRateLimitRules 返回各 Drive sidecar HTTP 端点分组的默认限流配额。
// 上传创建与分片写入使用独立分组，避免大文件分片上传耗尽创建额度。
func DefaultRateLimitRules() map[string]RateLimitRule {
	return map[string]RateLimitRule{
		rateCategoryFilesList:          {Capacity: 60, FillRate: 2.0, MaxBuckets: defaultMaxBuckets},
		rateCategoryUploadCreate:       {Capacity: 20, FillRate: 20.0 / 60.0, MaxBuckets: defaultMaxBuckets},
		rateCategoryUploadChunk:        {Capacity: 300, FillRate: 30.0, MaxBuckets: defaultMaxBuckets},
		rateCategoryFileImport:         {Capacity: 10, FillRate: 10.0 / 60.0, MaxBuckets: defaultMaxBuckets},
		rateCategoryFolderUploadCreate: {Capacity: 10, FillRate: 10.0 / 60.0, MaxBuckets: defaultMaxBuckets},
		rateCategoryFolderEntryUpload:  {Capacity: 200, FillRate: 20.0, MaxBuckets: defaultMaxBuckets},
		rateCategoryOAuthStart:         {Capacity: 10, FillRate: 10.0 / 60.0, MaxBuckets: defaultMaxBuckets},
		rateCategoryAPIDefault:         {Capacity: 120, FillRate: 10.0, MaxBuckets: defaultMaxBuckets},
	}
}

func newRateLimiters(rules map[string]RateLimitRule, now func() time.Time) map[string]*TokenBucketLimiter {
	defaults := DefaultRateLimitRules()
	limiters := make(map[string]*TokenBucketLimiter, len(defaults))
	for category, defaultRule := range defaults {
		rule := defaultRule
		if override, ok := rules[category]; ok {
			rule = override
		}
		limiters[category] = newTokenBucketLimiterWithClock(rule, now)
	}
	return limiters
}

func classifyRateLimitCategory(method, rawPath string) string {
	parts := splitPath(rawPath)
	if len(parts) == 3 && parts[0] == "api" && parts[1] == "drive" {
		switch {
		case parts[2] == "files" && method == http.MethodGet:
			return rateCategoryFilesList
		case parts[2] == "uploads" && method == http.MethodPost:
			return rateCategoryUploadCreate
		case parts[2] == "folder-uploads" && method == http.MethodPost:
			return rateCategoryFolderUploadCreate
		}
	}
	if len(parts) == 4 && parts[0] == "api" && parts[1] == "drive" && parts[2] == "uploads" && method == http.MethodPatch {
		return rateCategoryUploadChunk
	}
	if len(parts) == 5 && parts[0] == "api" && parts[1] == "drive" && parts[2] == "files" && parts[4] == "import" && method == http.MethodPost {
		return rateCategoryFileImport
	}
	if len(parts) >= 6 && parts[0] == "api" && parts[1] == "drive" && parts[2] == "folder-uploads" && parts[4] == "entries" && method == http.MethodPost {
		if len(parts) == 6 || (len(parts) == 7 && parts[6] == "upload") {
			return rateCategoryFolderEntryUpload
		}
	}
	if len(parts) == 4 && parts[0] == "api" && parts[1] == "oauth" && parts[2] == "google" && parts[3] == "start" && method == http.MethodGet {
		return rateCategoryOAuthStart
	}
	return rateCategoryAPIDefault
}

// clientIP 直接从 TCP 连接的 RemoteAddr 提取客户端 IP。
// sidecar 仅面向本机（127.0.0.1）直连调用且无受信任反向代理，因此故意忽略
// X-Forwarded-For / X-Real-IP 等可伪造请求头。
func clientIP(r *http.Request) string {
	addr := strings.TrimSpace(r.RemoteAddr)
	if addr == "" {
		return "127.0.0.1"
	}
	if host, _, err := net.SplitHostPort(addr); err == nil {
		addr = host
	}
	addr = strings.Trim(addr, "[]")
	if ip := net.ParseIP(addr); ip != nil {
		return ip.String()
	}
	return addr
}

func (s *Server) allowRequest(r *http.Request) (bool, int) {
	if len(s.rateLimiters) == 0 {
		return true, 0
	}
	category := classifyRateLimitCategory(r.Method, r.URL.Path)
	limiter := s.rateLimiters[category]
	if limiter == nil {
		limiter = s.rateLimiters[rateCategoryAPIDefault]
	}
	if limiter == nil {
		return true, 0
	}
	return limiter.Allow(clientIP(r))
}
