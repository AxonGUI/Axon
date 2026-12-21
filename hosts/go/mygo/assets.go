// 资产注册表与静态文件响应：`axon://asset/<token>/<name>`，与 Python/Tauri 宿主同义。
//
// 内存字节 / 磁盘文件两类；文件在请求到达时才读。大 Range 语义与 Tauri 宿主一致
// （后缀 seek、越界 416、不认多段 Range -> 忽略 Range 走 200）。
package axonmygo

import (
	"crypto/rand"
	_ "embed"
	"encoding/hex"
	"mime"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
)

//go:embed assets/chart.png
var tinyPNG []byte

// TinyPNG 返回 32x16 纯色 PNG（与其它宿主测试控制器生成的同尺寸/同色）。
func TinyPNG() []byte { return append([]byte(nil), tinyPNG...) }

type asset struct {
	name string
	mime string
	data []byte
	path string
}

var (
	assetsMu sync.Mutex
	assets   = map[string]*asset{}
)

func mimeOf(name string) string {
	switch strings.ToLower(filepath.Ext(name)) {
	case ".png":
		return "image/png"
	case ".jpg", ".jpeg":
		return "image/jpeg"
	case ".svg":
		return "image/svg+xml"
	case ".txt":
		return "text/plain; charset=utf-8"
	case ".html":
		return "text/html; charset=utf-8"
	case ".js":
		return "text/javascript; charset=utf-8"
	case ".css":
		return "text/css; charset=utf-8"
	case ".json":
		return "application/json"
	default:
		return "application/octet-stream"
	}
}

// 资产 URL 前缀：Windows 上自定义协议映射成 http://<scheme>.localhost，其余平台是 scheme://。
func assetBase() string {
	if runtime.GOOS == "windows" {
		return "http://axon.localhost/asset"
	}
	return "axon://asset"
}

func randomToken() string {
	var buf [16]byte
	if _, err := rand.Read(buf[:]); err != nil {
		// crypto/rand 正常不会失败；退回一个仍唯一的进程内时间无关值不可取，这里直接 panic
		panic("axon: 无法生成资产 token: " + err.Error())
	}
	return hex.EncodeToString(buf[:])
}

// FromBytes 登记一段内存资产，返回它的 URL。
func FromBytes(data []byte, name string) string {
	token := randomToken()
	assetsMu.Lock()
	assets[token] = &asset{name: name, mime: mimeOf(name), data: append([]byte(nil), data...)}
	assetsMu.Unlock()
	return assetBase() + "/" + token + "/" + name
}

// FromFile 登记一个磁盘文件（请求时才读），返回它的 URL。
func FromFile(path string) string {
	name := filepath.Base(path)
	if name == "" || name == "." || name == string(filepath.Separator) {
		name = "file"
	}
	token := randomToken()
	assetsMu.Lock()
	assets[token] = &asset{name: name, mime: mimeOf(name), path: path}
	assetsMu.Unlock()
	return assetBase() + "/" + token + "/" + name
}

// assetToken 从各种宿主形态的 URL 里取 token：
// axon://asset/<token>/...、axon://localhost/asset/<token>/...、
// http(s)://axon.localhost/asset/<token>/...。
func assetToken(raw string) string {
	rest := ""
	switch {
	case strings.HasPrefix(raw, "axon://asset/"):
		rest = strings.TrimPrefix(raw, "axon://asset/")
	case strings.HasPrefix(raw, "axon://localhost/asset/"):
		rest = strings.TrimPrefix(raw, "axon://localhost/asset/")
	case strings.HasPrefix(raw, "http://axon.localhost/asset/"):
		rest = strings.TrimPrefix(raw, "http://axon.localhost/asset/")
	case strings.HasPrefix(raw, "https://axon.localhost/asset/"):
		rest = strings.TrimPrefix(raw, "https://axon.localhost/asset/")
	default:
		if u, err := url.Parse(raw); err == nil {
			switch {
			case u.Host == "asset":
				rest = strings.TrimPrefix(u.Path, "/")
			case strings.HasPrefix(u.Path, "/asset/"):
				rest = strings.TrimPrefix(u.Path, "/asset/")
			}
		}
	}
	if rest == "" {
		return ""
	}
	if i := strings.IndexAny(rest, "/?#"); i >= 0 {
		rest = rest[:i]
	}
	return rest
}

// ReleaseAsset 释放一个资产（按 URL）。
func ReleaseAsset(raw string) bool {
	token := assetToken(raw)
	if token == "" {
		return false
	}
	assetsMu.Lock()
	defer assetsMu.Unlock()
	if _, ok := assets[token]; !ok {
		return false
	}
	delete(assets, token)
	return true
}

// AssetCount 当前登记的资产数量。
func AssetCount() int {
	assetsMu.Lock()
	defer assetsMu.Unlock()
	return len(assets)
}

func parseRange(header string, size int64) (start, length int64, errRange bool, ok bool) {
	if size == 0 {
		return 0, 0, false, false
	}
	text := strings.TrimSpace(header)
	if len(text) < 6 || !strings.EqualFold(text[:6], "bytes=") {
		return 0, 0, false, false
	}
	spec := strings.ReplaceAll(text[6:], " ", "")
	if strings.Contains(spec, ",") {
		return 0, 0, false, false
	}
	first, last, found := strings.Cut(spec, "-")
	if !found {
		return 0, 0, false, false
	}
	if first == "" {
		suffix, err := strconv.ParseInt(last, 10, 64)
		if err != nil || suffix < 0 {
			return 0, 0, false, false
		}
		if suffix == 0 {
			return 0, 0, true, true
		}
		start := size - suffix
		if start < 0 {
			start = 0
		}
		return start, size - start, false, true
	}
	start, err := strconv.ParseInt(first, 10, 64)
	if err != nil || start < 0 {
		return 0, 0, false, false
	}
	if start >= size {
		return 0, 0, true, true
	}
	if last == "" {
		return start, size - start, false, true
	}
	end, err := strconv.ParseInt(last, 10, 64)
	if err != nil || end < start {
		return 0, 0, false, false
	}
	if end >= size {
		end = size - 1
	}
	return start, end - start + 1, false, true
}

// serveAsset 处理一个资产请求；返回 false 表示不是资产 URL。
func serveAsset(w http.ResponseWriter, r *http.Request) bool {
	raw := r.URL.String()
	if r.URL.Host != "asset" && !strings.HasPrefix(r.URL.Path, "/asset/") &&
		!strings.HasPrefix(raw, "axon://asset/") &&
		!strings.HasPrefix(raw, "http://axon.localhost/asset/") &&
		!strings.HasPrefix(raw, "https://axon.localhost/asset/") {
		return false
	}
	token := assetToken(raw)
	if token == "" {
		// 可能是只给了 path 的形态
		token = assetToken("axon://localhost" + r.URL.Path)
	}
	header := http.Header{}
	header.Set("Access-Control-Allow-Origin", "*")
	header.Set("Cache-Control", "no-store")
	header.Set("Accept-Ranges", "bytes")
	var data []byte
	var mimeType string
	found := false
	if token != "" {
		assetsMu.Lock()
		a := assets[token]
		if a != nil {
			mimeType = a.mime
			if a.data != nil {
				data = append([]byte(nil), a.data...)
			} else if a.path != "" {
				if bytes, err := os.ReadFile(a.path); err == nil {
					data = bytes
				}
			}
			found = true
		}
		assetsMu.Unlock()
	}
	if !found || (data == nil && mimeType == "") {
		// 找不到或文件读失败：404（与 Tauri 相同）
		for k, vs := range header {
			for _, v := range vs {
				w.Header().Set(k, v)
			}
		}
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte("not found"))
		return true
	}
	header.Set("Content-Type", mimeType)
	size := int64(len(data))
	if rangeHeader := r.Header.Get("Range"); rangeHeader != "" {
		start, length, errRange, ok := parseRange(rangeHeader, size)
		if ok && errRange {
			header.Set("Content-Range", "bytes */"+strconv.FormatInt(size, 10))
			for k, vs := range header {
				for _, v := range vs {
					w.Header().Set(k, v)
				}
			}
			w.WriteHeader(http.StatusRequestedRangeNotSatisfiable)
			return true
		}
		if ok {
			end := start + length - 1
			header.Set("Content-Range", "bytes "+strconv.FormatInt(start, 10)+"-"+strconv.FormatInt(end, 10)+"/"+strconv.FormatInt(size, 10))
			header.Set("Content-Length", strconv.FormatInt(length, 10))
			for k, vs := range header {
				for _, v := range vs {
					w.Header().Set(k, v)
				}
			}
			w.WriteHeader(http.StatusPartialContent)
			if r.Method != http.MethodHead {
				_, _ = w.Write(data[start : start+length])
			}
			return true
		}
	}
	header.Set("Content-Length", strconv.FormatInt(size, 10))
	for k, vs := range header {
		for _, v := range vs {
			w.Header().Set(k, v)
		}
	}
	w.WriteHeader(http.StatusOK)
	if r.Method != http.MethodHead {
		_, _ = w.Write(data)
	}
	return true
}

func staticMime(name string) string {
	if ext := filepath.Ext(name); ext != "" {
		if t := mime.TypeByExtension(ext); t != "" {
			return t
		}
		switch strings.ToLower(ext) {
		case ".js", ".mjs":
			return "text/javascript; charset=utf-8"
		case ".cjs":
			return "text/javascript; charset=utf-8"
		}
	}
	return "application/octet-stream"
}
