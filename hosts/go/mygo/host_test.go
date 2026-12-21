package axonmygo

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

type unitGreeter struct{ Value string }

func (g *unitGreeter) Echo(text string) string { return text }

func TestHostUnit(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "index.html"), []byte("<!doctype html>"), 0o644); err != nil {
		t.Fatal(err)
	}
	host, err := New(dir, &unitGreeter{Value: "v"})
	if err != nil {
		t.Fatal(err)
	}
	env := host.PageScriptsEnv("main")
	if !strings.Contains(env, `"host":"mygo"`) || strings.Contains(env, `"window.multi"`) {
		t.Fatalf("环境脚本不对: %s", env)
	}

	reply := host.Kernel().DispatchLineFor("main",
		`{"call_id":"1","web_name":"main","controller_id":"unitGreeter","type":"call","prop":"echo","args":["hi"]}`)
	if !strings.Contains(reply, `"ok":true`) || !strings.Contains(reply, `"value":"hi"`) {
		t.Fatalf("控制器调用不对: %s", reply)
	}
	reply = host.Kernel().DispatchLineFor("main",
		`{"call_id":"2","web_name":"main","controller_id":"unitGreeter","type":"call","prop":"nope","args":[]}`)
	want := "Property nope of Controller unitGreeter of Web main not found"
	if !strings.Contains(reply, `"type":"RuntimeError"`) || !strings.Contains(reply, want) {
		t.Fatalf("兼容错误不对: %s", reply)
	}

	if !host.resolveLoadOK("mygo://localhost/index.html") ||
		!host.resolveLoadOK("http://mygo.localhost/index.html") {
		t.Fatal("index.html 应存在")
	}
	if host.resolveLoadOK("mygo://localhost/missing.html") {
		t.Fatal("missing.html 不应存在")
	}
	assetURL := FromBytes([]byte("abcd"), "x.bin")
	defer ReleaseAsset(assetURL)
	if !host.resolveLoadOK(assetURL) {
		t.Fatalf("资产 %s 应存在", assetURL)
	}
	if !host.resolveLoadOK("axon://localhost/asset/" + assetToken(assetURL) + "/x.bin") {
		t.Fatal("localhost 形状的资产 URL 应存在")
	}
	if host.resolveLoadOK("axon://asset/not-a-token/x.bin") {
		t.Fatal("未知 token 不应存在")
	}
}

func TestServeAssetRange(t *testing.T) {
	body := []byte("0123456789")
	url := FromBytes(body, "data.txt")
	defer ReleaseAsset(url)
	token := assetToken(url)
	if token == "" {
		t.Fatal("没有 token")
	}

	request := func(header string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(http.MethodGet, "axon://asset/"+token+"/data.txt", nil)
		if header != "" {
			req.Header.Set("Range", header)
		}
		rec := httptest.NewRecorder()
		if !serveAsset(rec, req) {
			t.Fatal("serveAsset 没接手")
		}
		return rec
	}
	if rec := request(""); rec.Code != http.StatusOK || rec.Body.String() != string(body) {
		t.Fatalf("整段返回不对: %d %q", rec.Code, rec.Body.String())
	}
	if rec := request("bytes=2-4"); rec.Code != http.StatusPartialContent ||
		rec.Body.String() != "234" || rec.Header().Get("Content-Range") != "bytes 2-4/10" {
		t.Fatalf("Range 不对: %d %q %q", rec.Code, rec.Body.String(), rec.Header().Get("Content-Range"))
	}
	if rec := request("bytes=-3"); rec.Code != http.StatusPartialContent || rec.Body.String() != "789" {
		t.Fatalf("后缀 Range 不对: %d %q", rec.Code, rec.Body.String())
	}
	if rec := request("bytes=10-20"); rec.Code != http.StatusRequestedRangeNotSatisfiable ||
		rec.Header().Get("Content-Range") != "bytes */10" {
		t.Fatalf("越界 Range 应 416: %d %q", rec.Code, rec.Header().Get("Content-Range"))
	}
	if !ReleaseAsset(url) {
		t.Fatal("释放资产失败")
	}
	if rec := request(""); rec.Code != http.StatusNotFound {
		t.Fatalf("释放后应 404: %d", rec.Code)
	}
}
