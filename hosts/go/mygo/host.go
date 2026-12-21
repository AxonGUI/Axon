// Axon MyGo 宿主内核：把 Go SDK 的 Host 接到 MyGo 窗口/页面上。
//
// 语义与 Python / pywebview / Tauri 宿主一致（见 docs/design/host-protocol.md）：
// 前端传输发来的每条请求走 `axonHost.DispatchLineFor(web, raw)`，响应以
// `window.__axonSignal("reply"|"replyBatch", …)` 推回；跨窗口调用、就绪语义、
// 窗口状态/屏幕、store、JS 桥、页面加载记录与 AxonEvent 均在此实现。
package axonmygo

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	axon "github.com/AxonGUI/Axon/sdk/go"
	"github.com/egoist/mygo"
)

// notReadyMessage 未就绪窗口的统一错误文案（Python / pywebview / Tauri / MyGo 同文）。
func notReadyMessage(web string) string {
	return fmt.Sprintf("窗口 `%s` 还没有就绪（页面还没有完成 AxonInit）", web)
}

type loadInfo struct {
	OK  bool
	URL string
}

// Host 是一个 MyGo 宿主实例。
type Host struct {
	WebRoot string
	Codec   bool

	mainLabel string
	kernel    *axon.Host

	mu       sync.RWMutex
	windows  map[string]*mygo.Window
	byWindow map[*mygo.Window]string
	order    []string
	ready    map[string]bool
	lastLoad map[string]loadInfo
	caps     []string

	crossMu      sync.Mutex
	crossPending map[string]chan map[string]any
	crossSeq     atomic.Uint64

	evMu      sync.RWMutex
	listeners map[string][]func([]any)

	storeMu   sync.Mutex
	storeVals map[string]map[string]any
	storeWebs map[string][]string

	testMu   sync.Mutex
	counter  int64
	jsCodec  atomic.Bool
	pongLog  [][]any
	inbound  []string
	testMode bool

	pendingMu      sync.Mutex
	pendingInbound []any

	smokeMu    sync.Mutex
	smokeSink  func(ok bool, detail string)
	verifyMu   sync.Mutex
	verifySink func(ok bool, detail string)
}

// New 建宿主：登记控制器、跨窗口路由与 AxonEvent 总线，并把 webRoot 设为
// MyGo 内置前端（mygo://localhost/）。
func New(webRoot string, controllers ...any) (*Host, error) {
	codec := os.Getenv("AXON_CODEC") != "0"
	kernel, err := axon.NewHostWithCodec(codec, controllers...)
	if err != nil {
		return nil, err
	}
	abs, err := filepath.Abs(webRoot)
	if err != nil {
		abs = webRoot
	}
	h := &Host{
		WebRoot:      abs,
		Codec:        codec,
		kernel:       kernel,
		windows:      map[string]*mygo.Window{},
		byWindow:     map[*mygo.Window]string{},
		ready:        map[string]bool{},
		lastLoad:     map[string]loadInfo{},
		crossPending: map[string]chan map[string]any{},
		listeners:    map[string][]func([]any){},
		storeVals:    map[string]map[string]any{},
		storeWebs:    map[string][]string{},
		testMode:     os.Getenv("AXON_TEST_CONTROLLER") == "1",
	}
	if err := kernel.RegisterServer(&crossServer{h}); err != nil {
		return nil, err
	}
	if err := kernel.RegisterServer(&eventServer{h}); err != nil {
		return nil, err
	}
	h.mainLabel = MainLabelFromEnv()
	h.caps = h.baseCaps()
	info, err := os.Stat(abs)
	if err != nil || !info.IsDir() {
		if err == nil {
			err = fmt.Errorf("不是目录")
		}
		return nil, fmt.Errorf("axon mygo: webRoot %s: %w", abs, err)
	}
	mygo.SetFrontend(os.DirFS(abs))
	ProtocolOnce.Do(func() {
		_ = mygo.Protocol.HandleFunc("axon", func(w http.ResponseWriter, r *http.Request) {
			if !serveAsset(w, r) {
				http.NotFound(w, r)
			}
		})
	})
	mygo.BindAs("Axon", &axonService{h})
	mygo.BindAs("AxonHost", &axonHostService{h})
	return h, nil
}

// ProtocolOnce 保证 `axon://` 协议只注册一次（MyGo 的协议表是进程级的）。
var ProtocolOnce sync.Once

// axonService 把 MyGo 的 `Axon.Handle(raw)` 绑定转到宿主分发。
type axonService struct{ h *Host }

// Handle 接收前端传输发来的原始请求 JSON，返回 null。
func (s *axonService) Handle(ctx context.Context, raw string) (any, error) {
	s.h.HandleRaw(s.h.callerLabel(ctx), raw)
	return nil, nil
}

// axonHostService 暴露验收/窗口查询命令：`AxonHost.Command(op, arg)`。
type axonHostService struct{ h *Host }

// Command 执行宿主命令（windows/window_control/window_state/last_load/screens/
// verify_done/verify_progress）。
func (s *axonHostService) Command(ctx context.Context, op, arg string) (string, error) {
	return s.h.Command(s.h.callerLabel(ctx), op, arg)
}

func (h *Host) callerLabel(ctx context.Context) string {
	window := mygo.CallerWindow(ctx)
	if window != nil {
		h.mu.RLock()
		label := h.byWindow[window]
		h.mu.RUnlock()
		if label != "" {
			return label
		}
	}
	if h.mainLabel != "" {
		return h.mainLabel
	}
	return "main"
}

// queueInbound 把阿克塞宿主主动发给页面的请求排到下一次回包之后发出。
func (h *Host) queueInbound(event any) {
	h.pendingMu.Lock()
	h.pendingInbound = append(h.pendingInbound, event)
	h.pendingMu.Unlock()
}

// flushInbound 把排队的入站请求逐条推给当前窗口（在本次 reply 之后）。
func (h *Host) flushInbound(web string) {
	h.pendingMu.Lock()
	items := h.pendingInbound
	h.pendingInbound = nil
	h.pendingMu.Unlock()
	for _, item := range items {
		h.pushInbound(web, item)
	}
}

// Kernel 返回底层 SDK Host（应用自用/测试）。
func (h *Host) Kernel() *axon.Host { return h.kernel }

// MainLabel 报告当前取的主窗口名（AXON_MAIN_LABEL 可覆盖；默认 "main"）。
func (h *Host) MainLabel() string { return h.mainLabel }

func (h *Host) baseCaps() []string {
	caps := []string{"window.control", "asset", "scheme.range"}
	if h.Codec {
		caps = append(caps, "codec")
	}
	return caps
}

// computeCaps 在窗口创建前（主线程）补查屏幕能力；查询 Screen 依赖主循环，
// 不能在 New 里（可能不在主线程/UI 尚未启动）调用。
func (h *Host) computeCaps() []string {
	caps := h.baseCaps()
	if len(safeDisplays()) > 0 {
		caps = append(caps, "window.screens")
	}
	return caps
}

func safeDisplays() (out []mygo.Display) {
	defer func() {
		if recover() != nil {
			out = nil
		}
	}()
	return mygo.Screen.Displays()
}

func (h *Host) envJSON(label string) string {
	caps, _ := json.Marshal(h.caps)
	codec := "false"
	if h.Codec {
		codec = "true"
	}
	return fmt.Sprintf(
		`{"web_name":%q,"host":"mygo","protocol_version":2,"caps":%s,"supports_codec":%s,"supports_codec_ret":%s}`,
		label, caps, codec, codec,
	)
}

func verifyEnabled() bool { return os.Getenv("AXON_VERIFY") == "1" }

// envPreload 是窗口在 document start 拿到的环境脚本（MyGo PreloadScript 在
// bridge 之后、页面自身脚本之前执行）。
func (h *Host) envPreload(label string) string {
	verify := "false"
	if verifyEnabled() {
		verify = "true"
	}
	return fmt.Sprintf("window.__axonHostEnv = %s; window.__AXON_VERIFY = %s;",
		h.envJSON(label), verify)
}

// OpenWindow 创建并登记一个带标签的窗口。MyGo 窗口本身无名字，Axon 的
// 窗口名（web_name）就是这里的 label。opts.URL 为 MyGo 前端路径（"/index.html"）。
func (h *Host) OpenWindow(label string, opts mygo.WindowOptions) *mygo.Window {
	h.mu.Lock()
	h.caps = h.computeCaps()
	if h.windows == nil {
		h.windows = map[string]*mygo.Window{}
	}
	if h.byWindow == nil {
		h.byWindow = map[*mygo.Window]string{}
	}
	if h.ready == nil {
		h.ready = map[string]bool{}
	}
	if h.lastLoad == nil {
		h.lastLoad = map[string]loadInfo{}
	}
	h.mu.Unlock()

	if opts.Title == "" {
		opts.Title = "Axon"
	}
	opts.Page.PreloadScript = h.envPreload(label) + opts.Page.PreloadScript

	window := mygo.NewWindow(opts)
	h.registerWindow(label, window)
	h.attachPageEvents(label, window)
	return window
}

func (h *Host) registerWindow(label string, window *mygo.Window) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if _, exists := h.windows[label]; !exists {
		h.order = append(h.order, label)
	}
	h.windows[label] = window
	h.byWindow[window] = label
}

func (h *Host) unregisterWindow(label string) {
	h.mu.Lock()
	window := h.windows[label]
	delete(h.windows, label)
	if window != nil {
		delete(h.byWindow, window)
	}
	delete(h.ready, label)
	for i, item := range h.order {
		if item == label {
			h.order = append(h.order[:i], h.order[i+1:]...)
			break
		}
	}
	h.mu.Unlock()
}

func (h *Host) attachPageEvents(label string, window *mygo.Window) {
	page := window.Page()
	if page == nil {
		return
	}
	window.OnClosed(func() {
		h.unregisterWindow(label)
	})
	page.OnDidNavigate(func(u string) {
		if os.Getenv("AXON_DEBUG") == "1" {
			fmt.Fprintf(os.Stderr, "[axon] navigate %s %s\n", label, u)
		}
		h.markNotReady(label)
	})
	page.OnDidFailLoad(func(loadErr *mygo.LoadError) {
		if os.Getenv("AXON_DEBUG") == "1" {
			fmt.Fprintf(os.Stderr, "[axon] fail %s url=%s code=%d desc=%s\n", label, loadErr.URL, loadErr.Code, loadErr.Description)
		}
		h.markNotReady(label)
		h.recordLoad(label, false, loadErr.URL)
		go h.pushLoadEvent(label, false, loadErr.URL)
	})
	page.OnDidFinishLoad(func() {
		// Eval 会等待主循环上的回调；页面事件本身在主线程，直接 Eval 会卡死。
		go h.onFinished(label, window)
	})
}

func (h *Host) onFinished(label string, window *mygo.Window) {
	if os.Getenv("AXON_DEBUG") == "1" {
		fmt.Fprintf(os.Stderr, "[axon] finished %s\n", label)
	}
	page := window.Page()
	if page == nil {
		return
	}
	if !h.isRegistered(label, window) {
		h.registerWindow(label, window)
	}
	verify := "false"
	if verifyEnabled() {
		verify = "true"
	}
	if _, err := page.Eval(fmt.Sprintf(
		"(() => { window.__axonHostEnv = %s; window.__AXON_VERIFY = %s; return true; })()",
		h.envJSON(label), verify,
	)); err != nil && os.Getenv("AXON_DEBUG") == "1" {
		fmt.Fprintf(os.Stderr, "[axon] env eval err: %v\n", err)
	}
	if verifyEnabled() {
		if path := os.Getenv("AXON_VERIFY_JS"); path != "" {
			if script, err := os.ReadFile(path); err == nil {
				_, _ = page.Eval(string(script))
			} else {
				fmt.Fprintf(os.Stderr, "AXON_VERIFY_JS 读不到 %s: %v\n", path, err)
			}
		}
		_, _ = page.Eval(verifyScript)
	}
	url := page.URL()
	ok := h.resolveLoadOK(url)
	h.recordLoad(label, ok, url)
	h.pushLoadEvent(label, ok, url)
}

func (h *Host) isRegistered(label string, window *mygo.Window) bool {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return h.windows[label] == window
}

// resolveLoadOK：mygo 前端协议或 axon 资产协议上的页面要看磁盘文件是否存在，
// 不存在的路径是 404（错误页照样 Finish，不能洗成 ok）。
func (h *Host) resolveLoadOK(rawURL string) bool {
	u := rawURL
	switch {
	case strings.HasPrefix(rawURL, "axon://asset/"):
		u = "asset/" + strings.TrimPrefix(rawURL, "axon://asset/")
	case strings.HasPrefix(rawURL, "axon://localhost/asset/"):
		u = "asset/" + strings.TrimPrefix(rawURL, "axon://localhost/asset/")
	case strings.HasPrefix(rawURL, "http://axon.localhost/asset/"):
		u = "asset/" + strings.TrimPrefix(rawURL, "http://axon.localhost/asset/")
	case strings.HasPrefix(rawURL, "https://axon.localhost/asset/"):
		u = "asset/" + strings.TrimPrefix(rawURL, "https://axon.localhost/asset/")
	default:
		u = strings.TrimPrefix(u, "mygo://localhost")
		u = strings.TrimPrefix(u, "http://mygo.localhost")
		u = strings.TrimPrefix(u, "axon://localhost")
		u = strings.TrimPrefix(u, "http://axon.localhost")
		u = strings.TrimPrefix(u, "axon://")
		u = strings.TrimPrefix(u, "http://axon.localhost")
	}
	u = strings.TrimPrefix(u, "about:")
	u = strings.TrimPrefix(u, "data:")
	if u == rawURL || strings.HasPrefix(rawURL, "data:") || strings.HasPrefix(rawURL, "about:") {
		return true
	}
	if i := strings.IndexAny(u, "?#"); i >= 0 {
		u = u[:i]
	}
	path := strings.TrimPrefix(u, "/")
	if path == "" {
		path = "index.html"
	}
	if strings.HasPrefix(path, "asset/") {
		token := strings.SplitN(strings.TrimPrefix(path, "asset/"), "/", 2)[0]
		assetsMu.Lock()
		a := assets[token]
		assetsMu.Unlock()
		if a == nil {
			return false
		}
		if a.data != nil {
			return true
		}
		_, err := os.Stat(a.path)
		return err == nil
	}
	info, err := os.Stat(filepath.Join(h.WebRoot, filepath.FromSlash(path)))
	return err == nil && !info.IsDir()
}

const verifyScript = `(() => {
  if (window.__AXON_VERIFY_STARTED) return;
  window.__AXON_VERIFY_STARTED = true;
  const t0 = Date.now();
  const iv = setInterval(() => {
    const fn = window.__axonVerify;
    if (fn) {
      clearInterval(iv);
      Promise.resolve().then(fn).then((ok) => window.mygo.call("AxonHost.Command", "verify_done", JSON.stringify({ok: !!ok, detail: JSON.stringify(ok)})))
        .catch((e) => window.mygo.call("AxonHost.Command", "verify_done", JSON.stringify({ok: false, detail: String(e)})));
    } else if (Date.now() - t0 > 20000) {
      clearInterval(iv);
      window.mygo.call("AxonHost.Command", "verify_done", JSON.stringify({ok: false, detail: "no __axonVerify"}));
    }
  }, 100);
})();`

// PageScriptsEnv 返回用于测试页/应用的预加载环境（供测试或扩展）。
func (h *Host) PageScriptsEnv(label string) string { return h.envPreload(label) }

func (h *Host) recordLoad(label string, ok bool, url string) {
	h.mu.Lock()
	if h.lastLoad == nil {
		h.lastLoad = map[string]loadInfo{}
	}
	h.lastLoad[label] = loadInfo{OK: ok, URL: url}
	h.mu.Unlock()
}

// LastLoad 返回某窗口最近一次页面加载结果（不存在时 ok=false）。
func (h *Host) LastLoad(label string) (loadInfo, bool) {
	h.mu.RLock()
	defer h.mu.RUnlock()
	info, ok := h.lastLoad[label]
	return info, ok
}

func (h *Host) pushLoadEvent(label string, ok bool, url string) {
	var event map[string]any
	if ok {
		event = map[string]any{
			"type":          "call",
			"controller_id": "AxonEvent",
			"prop":          "dispatchEvent",
			"args":          []any{"loadFinished"},
			"web_name":      label,
		}
	} else {
		event = map[string]any{
			"type":          "call",
			"controller_id": "AxonEvent",
			"prop":          "dispatchEvent",
			"args":          []any{"loadFailed", map[string]any{"webName": label, "url": url}},
			"web_name":      label,
		}
	}
	h.pushInbound(label, event)
}

func marshalJSON(v any) string {
	data, err := json.Marshal(v)
	if err != nil {
		return "null"
	}
	return string(data)
}

// pushInbound 把一条请求推给窗口的 `window.__axonInbound`（异步发，不等回包）。
func (h *Host) pushInbound(label string, event any) {
	window := h.window(label)
	if window == nil || window.Page() == nil {
		return
	}
	payload := marshalJSON(event)
	quoted := marshalJSON(payload)
	_, _ = window.Page().Eval(fmt.Sprintf("window.__axonInbound && window.__axonInbound(%s);", quoted))
}

func (h *Host) window(label string) *mygo.Window {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return h.windows[label]
}

func (h *Host) hasWindow(label string) bool { return h.window(label) != nil }

// Labels 返回当前窗口名（排序，与 Rust Tauri 宿主同）。
func (h *Host) Labels() []string {
	h.mu.RLock()
	defer h.mu.RUnlock()
	labels := make([]string, 0, len(h.windows))
	for label := range h.windows {
		labels = append(labels, label)
	}
	sort.Strings(labels)
	return labels
}

// MarkReady 记录窗口已完成 AxonInit（AxonEnv.ready）。
func (h *Host) MarkReady(label string) {
	h.mu.Lock()
	if h.ready == nil {
		h.ready = map[string]bool{}
	}
	if _, ok := h.windows[label]; ok {
		h.ready[label] = true
	}
	h.mu.Unlock()
}

// MarkNotReady 页面开始加载/重载、窗口销毁：回到未就绪。
func (h *Host) MarkNotReady(label string) { h.markNotReady(label) }

func (h *Host) markNotReady(label string) {
	h.mu.Lock()
	delete(h.ready, label)
	h.mu.Unlock()
}

// IsReady 报告窗口是否已就绪（完成 AxonInit）。
func (h *Host) IsReady(label string) bool {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return h.ready[label]
}

// pushSignal 用 `window.__axonSignal(kind, payloadJSON)` 推一条响应。
func (h *Host) pushSignal(label, kind string, payload any) {
	window := h.window(label)
	if window == nil || window.Page() == nil {
		return
	}
	kindJSON := marshalJSON(kind)
	payloadJSON := marshalJSON(marshalJSON(payload))
	_, _ = window.Page().Eval(fmt.Sprintf(
		"window.__axonSignal && window.__axonSignal(%s, %s);", kindJSON, payloadJSON))
}

func replyTuple(response string) ([]any, error) {
	var parsed map[string]any
	if err := json.Unmarshal([]byte(response), &parsed); err != nil {
		return []any{nil, "reject", "AxonInvokeError: bad_reply: " + err.Error()}, err
	}
	id := parsed["id"]
	if ok, _ := parsed["ok"].(bool); ok {
		return []any{id, "resolve", parsed["value"]}, nil
	}
	errObj, _ := parsed["error"].(map[string]any)
	kind, _ := errObj["type"].(string)
	message, _ := errObj["message"].(string)
	if kind == "" {
		kind = "AxonInvokeError"
	}
	text := kind + ": " + message
	if traceback, _ := errObj["traceback"].(string); traceback != "" {
		text += "\n" + traceback
	}
	return []any{id, "reject", text}, nil
}

// HandleRaw 是前端 `window.mygo.call("Axon.Handle", raw)` 的入口：
// 回包（{call_id,state}）先给 JS 桥/跨窗口等待表；其余请求走协议分发。
func (h *Host) HandleRaw(web, raw string) {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal([]byte(raw), &fields); err == nil {
		if batchRaw, hasBatch := fields["batch"]; hasBatch {
			var items []json.RawMessage
			if err := json.Unmarshal(batchRaw, &items); err == nil {
				tuples := make([]any, 0, len(items))
				for _, item := range items {
					response := h.dispatch(web, string(item))
					tuple, _ := replyTuple(response)
					tuples = append(tuples, tuple)
				}
				h.pushSignal(web, "replyBatch", tuples)
				h.flushInbound(web)
				return
			}
		}
		if _, hasType := fields["type"]; !hasType {
			if _, hasState := fields["state"]; hasState {
				h.resolveReturn(raw)
				h.flushInbound(web)
				return
			}
		}
	}
	response := h.dispatch(web, raw)
	h.emitReply(web, response)
	h.flushInbound(web)
}

func (h *Host) resolveReturn(raw string) {
	if axon.JSResolveReturn(raw) {
		// 仍可能同时是跨窗口回包（call_id 唯一）；继续尝试。
	}
	if h.resolveCross(raw) {
		return
	}
	h.testMu.Lock()
	if h.testMode {
		h.inbound = append(h.inbound, raw)
	}
	h.testMu.Unlock()
}

func (h *Host) dispatch(web, raw string) string {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal([]byte(raw), &fields); err != nil {
		return raw
	}
	idRaw := fields["call_id"]
	if len(idRaw) == 0 {
		idRaw = fields["id"]
	}
	var id any
	if len(idRaw) > 0 {
		_ = json.Unmarshal(idRaw, &id)
	}
	controller := fieldString(fields, "controller_id")
	prop := fieldString(fields, "prop")
	op := fieldString(fields, "type")
	if op == "" {
		op = "call"
	}
	// 宿主内建路由（不暴露给普通控制器）。
	if controller == "AxonEnv" {
		switch prop {
		case "codec":
			args := decodeArgsRaw(fields["args"])
			if len(args) > 0 {
				if enabled, ok := args[0].(bool); ok {
					h.jsCodec.Store(enabled)
				}
			}
			return marshalResponseJSON(id, true, nil, nil)
		case "ready":
			h.MarkReady(web)
			return marshalResponseJSON(id, true, nil, nil)
		}
	}
	if controller == "PYAxonStoreSyncManager" {
		switch prop {
		case "createStore":
			args := decodeArgsRaw(fields["args"])
			if len(args) >= 2 {
				h.storeCreate(str(args[0]), str(args[1]))
			}
			return marshalResponseJSON(id, true, nil, nil)
		case "deleteStore":
			args := decodeArgsRaw(fields["args"])
			if len(args) >= 2 {
				h.storeRemove(str(args[0]), str(args[1]))
			}
			return marshalResponseJSON(id, true, nil, nil)
		}
	}
	if strings.HasPrefix(controller, "__AxonStore_") && strings.HasSuffix(controller, "__") && op == "call" && prop == "set" {
		storeID := strings.TrimSuffix(strings.TrimPrefix(controller, "__AxonStore_"), "__")
		args := decodeArgsRaw(fields["args"])
		if len(args) >= 2 {
			h.storeWrite(storeID, str(args[0]), args[1])
			return marshalResponseJSON(id, true, nil, nil)
		}
		return marshalResponseJSON(id, false, nil, &protoError{Type: "RuntimeError", Message: "store 写缺少参数"})
	}
	// 走内核分发；内核对 Web 窗口的协议错误做 Python 风格翻译。
	response := h.kernel.DispatchLineFor(web, raw)
	return response
}

type protoError struct {
	Type      string
	Message   string
	Traceback string
}

func (e *protoError) Error() string { return e.Message }

func marshalResponseJSON(id any, ok bool, value any, err error) string {
	body := map[string]any{"id": id, "ok": ok}
	if ok {
		body["value"] = value
	} else {
		var pe *protoError
		if errors.As(err, &pe) {
			obj := map[string]any{"type": pe.Type, "message": pe.Message}
			if pe.Traceback != "" {
				obj["traceback"] = pe.Traceback
			}
			body["error"] = obj
		} else {
			body["error"] = map[string]any{"type": "AxonInvokeError", "message": err.Error()}
		}
	}
	return marshalJSON(body)
}

func decodeArgsRaw(raw json.RawMessage) []any {
	if len(raw) == 0 {
		return nil
	}
	var args []any
	if err := json.Unmarshal(raw, &args); err != nil {
		return nil
	}
	for i := range args {
		args[i] = axon.CodecDecode(args[i])
	}
	return args
}

func fieldString(fields map[string]json.RawMessage, key string) string {
	raw, ok := fields[key]
	if !ok || len(raw) == 0 {
		return ""
	}
	var s string
	if err := json.Unmarshal(raw, &s); err == nil {
		return s
	}
	return ""
}

func str(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return fmt.Sprint(v)
}

func (h *Host) emitReply(web, response string) {
	tuple, _ := replyTuple(response)
	h.pushSignal(web, "reply", tuple)
}

// consumeInbound 供给兼容层的“未认领回包”队列（测试控制器模拟 Python 宿主行为）。
func (h *Host) consumeInbound() []string {
	h.testMu.Lock()
	defer h.testMu.Unlock()
	items := h.inbound
	h.inbound = nil
	return items
}

// ---- 跨窗口 ----

func (h *Host) resolveCross(raw string) bool {
	var value map[string]any
	if err := json.Unmarshal([]byte(raw), &value); err != nil {
		return false
	}
	callID, _ := value["call_id"].(string)
	if callID == "" {
		return false
	}
	h.crossMu.Lock()
	ch := h.crossPending[callID]
	if ch != nil {
		delete(h.crossPending, callID)
	}
	h.crossMu.Unlock()
	if ch == nil {
		return false
	}
	select {
	case ch <- value:
	default:
	}
	return true
}

func (h *Host) sendInbound(label, kind, controller, prop string, args []any, kwargs map[string]any, timeout time.Duration) (any, error) {
	window := h.window(label)
	if window == nil {
		return nil, fmt.Errorf("unknown_window:%s", label)
	}
	if !h.IsReady(label) {
		return nil, fmt.Errorf("window_not_ready:%s", label)
	}
	if window.Page() == nil {
		return nil, fmt.Errorf("window_not_loaded:%s", label)
	}
	if args == nil {
		args = []any{}
	}
	if kwargs == nil {
		kwargs = map[string]any{}
	}
	callID := fmt.Sprintf("cross-%d", h.crossSeq.Add(1))
	ch := make(chan map[string]any, 1)
	h.crossMu.Lock()
	h.crossPending[callID] = ch
	h.crossMu.Unlock()
	payload := map[string]any{
		"call_id":       callID,
		"controller_id": controller,
		"type":          kind,
		"prop":          prop,
		"args":          args,
		"kwargs":        kwargs,
	}
	payloadJSON := marshalJSON(payload)
	quoted := marshalJSON(payloadJSON)
	_, _ = window.Page().Eval(fmt.Sprintf(
		"window.__axonInbound && window.__axonInbound(%s);", quoted))
	select {
	case reply := <-ch:
		state, _ := reply["state"].(string)
		data := reply["data"]
		if state == "resolve" {
			return data, nil
		}
		text, _ := data.(string)
		if text == "" {
			text = "远程调用失败"
		}
		return nil, errors.New(text)
	case <-time.After(timeout):
		h.crossMu.Lock()
		delete(h.crossPending, callID)
		h.crossMu.Unlock()
		return nil, fmt.Errorf("%s.%s 在 %s 内没有回包", controller, prop, timeout)
	}
}

func (h *Host) callWindow(web, controller, fn string, args []any, kwargs map[string]any, timeout time.Duration) (any, error) {
	if h.window(web) == nil {
		return nil, fmt.Errorf("unknown_window:%s", web)
	}
	return h.sendInbound(web, "call", controller, fn, args, kwargs, timeout)
}

func (h *Host) emitAll(event string, extra []any, exclude []string, timeout time.Duration) int {
	count := 0
	for _, web := range h.Labels() {
		skip := false
		for _, x := range exclude {
			if x == web {
				skip = true
				break
			}
		}
		if skip || h.window(web) == nil {
			continue
		}
		args := append([]any{event}, extra...)
		if _, err := h.sendInbound(web, "call", "AxonEvent", "dispatchEvent", args, nil, timeout); err == nil {
			count++
		}
	}
	return count
}

func (h *Host) emitTo(web, event string, extra []any, timeout time.Duration) (any, error) {
	if h.window(web) == nil {
		return nil, fmt.Errorf("unknown_window:%s", web)
	}
	args := append([]any{event}, extra...)
	return h.sendInbound(web, "call", "AxonEvent", "dispatchEvent", args, nil, timeout)
}

type crossServer struct{ h *Host }

func (s *crossServer) Name() string      { return "AxonCrossCallHandler" }
func (s *crossServer) Methods() []string { return []string{"onCall"} }
func (s *crossServer) Props() []string   { return nil }
func (s *crossServer) Get(prop string) (any, error) {
	return nil, &axonProtoError{kind: "unknown_property", name: prop}
}
func (s *crossServer) Set(prop string, value any) error {
	return &axonProtoError{kind: "unknown_property", name: prop}
}

// axonProtoError 在 SDK 里按 AxonInvokeError 回包（protocolPayload）。
// Host 的 Server 接口错误会被 describeHostError 转成 errorPayload；为保持
// "unknown_action: x" 这样的协议错误形状，需要实现 TypedError 但保留 message。
type axonProtoError struct{ kind, name string }

func (e *axonProtoError) Error() string    { return e.kind + ": " + e.name }
func (e *axonProtoError) AxonType() string { return "AxonInvokeError" }

func (s *crossServer) Call(method string, args []any, kwargs map[string]any) (any, error) {
	if method != "onCall" {
		return nil, &axonProtoError{kind: "unknown_method", name: method}
	}
	var data map[string]any
	if len(args) > 0 {
		if m, ok := args[0].(map[string]any); ok {
			data = m
		}
	}
	if data == nil {
		data = map[string]any{}
	}
	action, _ := data["action"].(string)
	if action == "" {
		action = "call"
	}
	timeout := 10 * time.Second
	if ms, ok := data["timeout"].(float64); ok {
		timeout = time.Duration(max64(int64(ms), 0)) * time.Millisecond
	}
	timeout = timeoutFrom(data, timeout)
	switch action {
	case "windows":
		return s.h.Labels(), nil
	case "call":
		web, _ := data["web_name"].(string)
		if s.h.window(web) == nil {
			return nil, newCrossError("AxonNotConnectedError", fmt.Sprintf("web `%s` not found", web))
		}
		controller, _ := data["controller_id"].(string)
		fn, _ := data["func"].(string)
		argsAny := toSlice(data["args"])
		kwargsAny := toMap(data["kwargs"])
		value, err := s.h.callWindow(web, controller, fn, argsAny, kwargsAny, timeout)
		if err != nil {
			if strings.HasPrefix(err.Error(), "window_not_ready:") {
				return nil, newCrossError("AxonWindowNotReadyError", notReadyMessage(web))
			}
			if strings.HasPrefix(err.Error(), "unknown_window:") {
				return nil, newCrossError("AxonNotConnectedError", fmt.Sprintf("web `%s` not found", web))
			}
			return nil, err
		}
		return value, nil
	case "broadcast":
		controller, _ := data["controller_id"].(string)
		fn, _ := data["func"].(string)
		argsAny := toSlice(data["args"])
		kwargsAny := toMap(data["kwargs"])
		exclude := toStrSlice(data["exclude"])
		results := []any{}
		for _, web := range s.h.Labels() {
			skip := false
			for _, x := range exclude {
				if x == web {
					skip = true
					break
				}
			}
			if skip {
				continue
			}
			if !s.h.IsReady(web) {
				results = append(results, map[string]any{
					"web": web, "ok": false,
					"error": "AxonWindowNotReadyError: " + notReadyMessage(web),
				})
				continue
			}
			value, err := s.h.callWindow(web, controller, fn, argsAny, kwargsAny, timeout)
			if err == nil {
				results = append(results, map[string]any{"web": web, "ok": true, "value": value})
			} else {
				results = append(results, map[string]any{"web": web, "ok": false, "error": err.Error()})
			}
		}
		return results, nil
	case "emit":
		event, _ := data["type"].(string)
		extra := toSlice(data["args"])
		return map[string]any{"count": s.h.emitAll(event, extra, nil, timeout)}, nil
	case "emitTo":
		web, _ := data["web_name"].(string)
		if s.h.window(web) == nil {
			return nil, newCrossError("AxonNotConnectedError", fmt.Sprintf("web `%s` not found", web))
		}
		event, _ := data["type"].(string)
		extra := toSlice(data["args"])
		value, err := s.h.emitTo(web, event, extra, timeout)
		if err != nil {
			if strings.HasPrefix(err.Error(), "window_not_ready:") {
				return nil, newCrossError("AxonWindowNotReadyError", notReadyMessage(web))
			}
			return nil, err
		}
		return value, nil
	default:
		return nil, &axonProtoError{kind: "unknown_action", name: action}
	}
}

func timeoutFrom(data map[string]any, fallback time.Duration) time.Duration {
	if ms, ok := data["timeout"].(float64); ok && ms > 0 {
		return time.Duration(int64(ms)) * time.Millisecond
	}
	return fallback
}

type crossError struct{ typeName, message string }

func newCrossError(typeName, message string) error {
	return &crossError{typeName: typeName, message: message}
}

func (e *crossError) Error() string    { return e.message }
func (e *crossError) AxonType() string { return e.typeName }

func toSlice(v any) []any {
	if s, ok := v.([]any); ok {
		return s
	}
	return nil
}

func toMap(v any) map[string]any {
	if m, ok := v.(map[string]any); ok {
		return m
	}
	return nil
}

func toStrSlice(v any) []string {
	items, _ := v.([]any)
	out := make([]string, 0, len(items))
	for _, item := range items {
		if s, ok := item.(string); ok {
			out = append(out, s)
		}
	}
	return out
}

func max64(a, b int64) int64 {
	if a > b {
		return a
	}
	return b
}

// ---- 事件总线 ----

// OnEvent 登记宿主侧事件监听器（与 SDK Python/Rust 同义，供应用与测试用）。
func (h *Host) OnEvent(event string, listener func(args []any)) {
	h.evMu.Lock()
	h.listeners[event] = append(h.listeners[event], listener)
	h.evMu.Unlock()
}

type eventServer struct{ h *Host }

func (s *eventServer) Name() string      { return "AxonEvent" }
func (s *eventServer) Methods() []string { return []string{"dispatch_event", "dispatchEvent"} }
func (s *eventServer) Props() []string   { return nil }
func (s *eventServer) Get(prop string) (any, error) {
	return nil, &axonProtoError{kind: "unknown_property", name: prop}
}
func (s *eventServer) Set(prop string, value any) error {
	return &axonProtoError{kind: "unknown_property", name: prop}
}

func (s *eventServer) Call(method string, args []any, kwargs map[string]any) (any, error) {
	if method != "dispatch_event" && method != "dispatchEvent" {
		return nil, &axonProtoError{kind: "unknown_method", name: method}
	}
	if len(args) == 0 {
		return 0, nil
	}
	eventType := str(args[0])
	rest := append([]any{}, args[1:]...)
	if eventType == "pong" {
		s.h.testMu.Lock()
		s.h.pongLog = append(s.h.pongLog, rest)
		s.h.testMu.Unlock()
	}
	s.h.evMu.RLock()
	listeners := append([]func([]any){}, s.h.listeners[eventType]...)
	s.h.evMu.RUnlock()
	for _, fn := range listeners {
		fn(rest)
	}
	return len(listeners), nil
}

// ---- store ----

func (h *Host) storeCreate(id, web string) {
	h.storeMu.Lock()
	defer h.storeMu.Unlock()
	if h.storeVals[id] == nil {
		h.storeVals[id] = map[string]any{}
	}
	for _, w := range h.storeWebs[id] {
		if w == web {
			return
		}
	}
	h.storeWebs[id] = append(h.storeWebs[id], web)
}

func (h *Host) storeRemove(id, web string) {
	h.storeMu.Lock()
	defer h.storeMu.Unlock()
	list := h.storeWebs[id]
	filtered := list[:0]
	for _, w := range list {
		if w != web {
			filtered = append(filtered, w)
		}
	}
	if len(filtered) == 0 {
		delete(h.storeWebs, id)
		delete(h.storeVals, id)
	} else {
		h.storeWebs[id] = filtered
	}
}

func (h *Host) storeRead(id, key string) any {
	h.storeMu.Lock()
	defer h.storeMu.Unlock()
	if h.storeVals[id] == nil {
		return nil
	}
	return h.storeVals[id][key]
}

func (h *Host) storeWrite(id, key string, value any) {
	h.storeMu.Lock()
	if h.storeVals[id] == nil {
		h.storeVals[id] = map[string]any{}
	}
	h.storeVals[id][key] = value
	webs := append([]string{}, h.storeWebs[id]...)
	h.storeMu.Unlock()
	if len(webs) == 0 {
		return
	}
	controller := fmt.Sprintf("__AxonStore_%s__", id)
	for _, web := range webs {
		if h.window(web) == nil {
			continue
		}
		_, _ = h.sendInbound(web, "call", controller, "setFromPeer",
			[]any{key, value}, nil, 1500*time.Millisecond)
	}
}

// StoreRead 读宿主 store（供控制器测试用）。
func (h *Host) StoreRead(id, key string) any { return h.storeRead(id, key) }

// StoreWrite 写宿主 store 并同步给持有窗口。
func (h *Host) StoreWrite(id, key string, value any) { h.storeWrite(id, key, value) }

// ---- JS 桥/测试钩子 ----

func (h *Host) JSInstall() error {
	return axon.InstallJS(func(pushJSON string) {
		if h.mainLabel == "" {
			return
		}
		window := h.window(h.mainLabel)
		if window == nil || window.Page() == nil {
			return
		}
		literal := marshalJSON(pushJSON)
		_, _ = window.Page().Eval(fmt.Sprintf(
			"window.__axonInbound && window.__axonInbound(%s);", literal))
	})
}

func (h *Host) JSCodec() bool { return h.jsCodec.Load() }

func (h *Host) PongLog() [][]any {
	h.testMu.Lock()
	defer h.testMu.Unlock()
	out := make([][]any, len(h.pongLog))
	copy(out, h.pongLog)
	return out
}

// PushEventInbound 在测试/应用侧把 AxonEvent 请求直接送入页面（经 __axonInbound）。
func (h *Host) PushEventInbound(web, event string, args ...any) {
	h.pushInbound(web, map[string]any{
		"call_id":       fmt.Sprintf("evt-%d", h.crossSeq.Add(1)),
		"type":          "call",
		"controller_id": "AxonEvent",
		"prop":          "dispatchEvent",
		"args":          append([]any{event}, args...),
		"kwargs":        map[string]any{},
	})
}

func (h *Host) nextCounter() int64 {
	h.testMu.Lock()
	defer h.testMu.Unlock()
	h.counter++
	return h.counter
}

func (h *Host) getCounter() int64 {
	h.testMu.Lock()
	defer h.testMu.Unlock()
	return h.counter
}

func (h *Host) setCounter(v int64) {
	h.testMu.Lock()
	h.counter = v
	h.testMu.Unlock()
}

// ---- 宿主命令 ----

// WindowState 是窗口状态快照（与 Tauri axon_window_state 同形）。
type WindowState struct {
	Visible     bool `json:"visible"`
	Minimized   bool `json:"minimized"`
	Maximized   bool `json:"maximized"`
	FullScreen  bool `json:"fullscreen"`
	Focused     bool `json:"focused"`
	AlwaysOnTop bool `json:"alwaysOnTop"`
	Resizable   bool `json:"resizable"`
	X           int  `json:"x"`
	Y           int  `json:"y"`
	Width       int  `json:"width"`
	Height      int  `json:"height"`
}

// WindowStateOf 返回某窗口当前状态。
func (h *Host) WindowStateOf(label string) (WindowState, error) {
	window := h.window(label)
	if window == nil {
		return WindowState{}, fmt.Errorf("窗口 %s 不存在", label)
	}
	rect := window.Bounds()
	return WindowState{
		Visible:     window.IsVisible(),
		Minimized:   window.IsMinimized(),
		Maximized:   window.IsMaximized(),
		FullScreen:  window.IsFullScreen(),
		Focused:     window.IsFocused(),
		AlwaysOnTop: window.IsAlwaysOnTop(),
		Resizable:   window.IsResizable(),
		X:           rect.X,
		Y:           rect.Y,
		Width:       rect.Width,
		Height:      rect.Height,
	}, nil
}

// WindowControl 执行窗口控制操作：close/minimize/maximize/unmaximize/fullscreen/
// unfullscreen/focus/hide/show。
func (h *Host) WindowControl(label, op string) error {
	window := h.window(label)
	if window == nil {
		return fmt.Errorf("窗口 %s 不存在", label)
	}
	switch op {
	case "close":
		window.Close()
	case "minimize":
		window.Minimize()
	case "maximize":
		window.Maximize()
	case "unmaximize":
		window.Unmaximize()
	case "fullscreen":
		window.SetFullScreen(true)
	case "unfullscreen":
		window.SetFullScreen(false)
	case "focus":
		window.Focus()
	case "hide":
		window.Hide()
	case "show":
		window.Show()
	default:
		return fmt.Errorf("未知窗口操作 %s", op)
	}
	return nil
}

// Screens 返回显示器列表（字段名与 Tauri axon_screens 同形）。
func (h *Host) Screens() []map[string]any {
	displays := mygo.Screen.Displays()
	out := make([]map[string]any, 0, len(displays))
	for _, d := range displays {
		scale := d.ScaleFactor
		if scale <= 0 {
			scale = 1
		}
		out = append(out, map[string]any{
			"x":       d.Bounds.X,
			"y":       d.Bounds.Y,
			"width":   d.Bounds.Width,
			"height":  d.Bounds.Height,
			"scale":   scale,
			"primary": d.Primary,
		})
	}
	return out
}

// Command 处理 `AxonHost.Command(op, arg)`：宿主内部查询/控制（验收与测试页用）。
func (h *Host) Command(web, op, arg string) (string, error) {
	switch op {
	case "windows":
		return marshalJSON(h.Labels()), nil
	case "window_control":
		var req struct {
			Label string `json:"label"`
			Op    string `json:"op"`
		}
		if err := json.Unmarshal([]byte(arg), &req); err != nil {
			return "", err
		}
		if err := h.WindowControl(req.Label, req.Op); err != nil {
			return "", err
		}
		return `{"ok":true}`, nil
	case "window_state":
		var req struct {
			Label string `json:"label"`
		}
		if err := json.Unmarshal([]byte(arg), &req); err != nil {
			return "", err
		}
		state, err := h.WindowStateOf(req.Label)
		if err != nil {
			return "", err
		}
		return marshalJSON(state), nil
	case "last_load":
		var req struct {
			Label string `json:"label"`
		}
		if err := json.Unmarshal([]byte(arg), &req); err != nil {
			return "", err
		}
		info, ok := h.LastLoad(req.Label)
		if !ok {
			return `{"ok":null,"url":""}`, nil
		}
		return marshalJSON(map[string]any{"ok": info.OK, "url": info.URL}), nil
	case "screens":
		return marshalJSON(h.Screens()), nil
	case "smoke_done":
		var req struct {
			OK     bool   `json:"ok"`
			Detail string `json:"detail"`
		}
		if err := json.Unmarshal([]byte(arg), &req); err != nil {
			return "", err
		}
		h.SmokeDone(req.OK, req.Detail)
		return `{"ok":true}`, nil
	case "verify_done":
		var req struct {
			OK     bool   `json:"ok"`
			Detail string `json:"detail"`
		}
		if err := json.Unmarshal([]byte(arg), &req); err != nil {
			return "", err
		}
		h.VerifyDone(req.OK, req.Detail)
		return `{"ok":true}`, nil
	case "verify_progress":
		var req struct {
			Name string `json:"name"`
			OK   *bool  `json:"ok"`
		}
		if err := json.Unmarshal([]byte(arg), &req); err != nil {
			return "", err
		}
		fmt.Printf("REC %s %v\n", req.Name, req.OK != nil && *req.OK)
		return `{"ok":true}`, nil
	default:
		return "", fmt.Errorf("未知宿主命令 %s", op)
	}
}

// VerifyDone 输出验收结果并退出进程（对应 Tauri 的 axon_verify_done）。
func (h *Host) VerifyDone(ok bool, detail string) {
	h.printVerify(ok, detail)
	mygo.App.Exit(exitCode(ok))
}

func (h *Host) printVerify(ok bool, detail string) {
	h.verifyMu.Lock()
	sink := h.verifySink
	h.verifyMu.Unlock()
	if sink != nil {
		sink(ok, detail)
		return
	}
	if ok {
		fmt.Printf("VERIFY PASS %s\n", detail)
	} else {
		fmt.Printf("VERIFY FAIL %s\n", detail)
	}
}

// SetVerifySink 测试用：替换 VerifyDone 的默认打印+退出行为（不退出进程）。
func (h *Host) SetVerifySink(fn func(ok bool, detail string)) {
	h.verifyMu.Lock()
	h.verifySink = fn
	h.verifyMu.Unlock()
}

// SmokeDone 输出冒烟结果并退出进程（对应 Tauri 的 axon_smoke_done）。
func (h *Host) SmokeDone(ok bool, detail string) {
	h.printSmoke(ok, detail)
	mygo.App.Exit(exitCode(ok))
}

func (h *Host) printSmoke(ok bool, detail string) {
	h.smokeMu.Lock()
	sink := h.smokeSink
	h.smokeMu.Unlock()
	if sink != nil {
		sink(ok, detail)
		return
	}
	if ok {
		fmt.Printf("SMOKE PASS %s\n", detail)
	} else {
		fmt.Printf("SMOKE FAIL %s\n", detail)
	}
}

// SetSmokeSink 测试用：替换 SmokeDone 的默认打印+退出行为。
func (h *Host) SetSmokeSink(fn func(ok bool, detail string)) {
	h.smokeMu.Lock()
	h.smokeSink = fn
	h.smokeMu.Unlock()
}

func exitCode(ok bool) int {
	if ok {
		return 0
	}
	return 1
}

// WebRootFromEnv 读取 AXON_WEB_ROOT；为空时返回 fallback。
func WebRootFromEnv(fallback string) string {
	if root := os.Getenv("AXON_WEB_ROOT"); root != "" {
		return root
	}
	return fallback
}

// MainLabelFromEnv 读取主窗口名：AXON_MAIN_LABEL > "main"。
func MainLabelFromEnv() string {
	if label := os.Getenv("AXON_MAIN_LABEL"); label != "" {
		return label
	}
	return "main"
}

// FrontendURL 把页面名（index.html）转成 MyGo 前端 URL（/index.html）。
func FrontendURL(page string) string {
	page = strings.TrimSpace(page)
	if page == "" {
		page = "index.html"
	}
	if strings.HasPrefix(page, "/") {
		if page == "/index.html" {
			return "/"
		}
		return page
	}
	if page == "index.html" {
		return "/"
	}
	return "/" + page
}

// DefaultPage 读取验收台的 AXON_PAGE（默认 index.html）。
func DefaultPage() string {
	if page := os.Getenv("AXON_PAGE"); page != "" {
		return FrontendURL(page)
	}
	return "/"
}

// unused keep fs import for callers that embed fs (SetFrontend uses os.DirFS)
var _ fs.FS = os.DirFS(".")

// SetJSCodec 设置「前端也会解压/压缩」标志（验收台 mixed_handshake 用）。
func (h *Host) SetJSCodec(enabled bool) { h.jsCodec.Store(enabled) }

// QueueAxonEvent 排一条 AxonEvent 事件，在本次回包之后推给调用窗口。
func (h *Host) QueueAxonEvent(event string, args ...any) {
	callArgs := append([]any{event}, args...)
	h.queueInbound(map[string]any{
		"call_id":       fmt.Sprintf("evt-%d", h.crossSeq.Add(1)),
		"type":          "call",
		"controller_id": "AxonEvent",
		"prop":          "dispatchEvent",
		"args":          callArgs,
		"kwargs":        map[string]any{},
	})
}
