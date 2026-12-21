package axon

import (
	"encoding/json"
	"fmt"
	"sync"
	"sync/atomic"
	"time"
)

// JS 桥：Go 控制器 → 前端的调用。宿主启动时调 InstallJS 安装一个推送函数
// （把一条 JSON 请求塞给页面，例如 eval("window.__axonInbound(...)")）。
// 前端执行完把 {call_id, state, data} 交回来，宿主调 JSResolveReturn 唤醒等待者。
//
// 与 stdio 控制器无关：没装桥时调用直接报错，不阻塞。

// DefaultJSTimeout 是未指定超时时等前端回包的默认时间。
const DefaultJSTimeout = 10 * time.Second

type jsResult struct {
	value  any
	err    string
	failed bool
}

type jsBridge struct {
	pusher  func(pushJSON string)
	mu      sync.Mutex
	pending map[string]chan jsResult
	seq     atomic.Uint64
}

var (
	bridgeMu sync.RWMutex
	bridge   *jsBridge
)

// InstallJS 安装推送函数（宿主启动时调一次；重复安装忽略后一次，与 Rust 一致）。
func InstallJS(pusher func(pushJSON string)) error {
	if pusher == nil {
		return fmt.Errorf("axon: InstallJS 需要非 nil 的推送函数")
	}
	bridgeMu.Lock()
	defer bridgeMu.Unlock()
	if bridge != nil {
		return nil
	}
	bridge = &jsBridge{pusher: pusher, pending: map[string]chan jsResult{}}
	return nil
}

// JSBridgeInstalled 报告 JS 桥是否已安装。
func JSBridgeInstalled() bool {
	bridgeMu.RLock()
	defer bridgeMu.RUnlock()
	return bridge != nil
}

func currentBridge() *jsBridge {
	bridgeMu.RLock()
	defer bridgeMu.RUnlock()
	return bridge
}

// JSCall 调前端对象上的一个方法，阻塞到回包或超时。
func JSCall(controller, prop string, args []any, timeout time.Duration) (any, error) {
	return JSCallWithKwargs(controller, prop, args, nil, timeout)
}

// JSCallWithKwargs 带关键字参数调前端方法（kwargs 以 JSON 对象发过去）。
func JSCallWithKwargs(controller, prop string, args []any, kwargs map[string]any, timeout time.Duration) (any, error) {
	return jsRequest(controller, "call", prop, args, kwargs, timeout)
}

// JSGet 读前端对象属性（type: "get"）。
func JSGet(controller, prop string, timeout time.Duration) (any, error) {
	return jsRequest(controller, "get", prop, nil, nil, timeout)
}

// JSSet 写前端对象属性（type: "set"）。载荷按前端约定放 args:[value]。
func JSSet(controller, prop string, value any, timeout time.Duration) (any, error) {
	return jsRequest(controller, "set", prop, []any{value}, nil, timeout)
}

func jsRequest(controller, kind, prop string, args []any, kwargs map[string]any, timeout time.Duration) (any, error) {
	active := currentBridge()
	if active == nil {
		return nil, fmt.Errorf("JS 桥未安装（宿主没有调 install）")
	}
	if timeout <= 0 {
		timeout = DefaultJSTimeout
	}
	callID := fmt.Sprintf("js-%d", active.seq.Add(1))
	ch := make(chan jsResult, 1)
	active.mu.Lock()
	active.pending[callID] = ch
	active.mu.Unlock()
	if args == nil {
		args = []any{}
	}
	if kwargs == nil {
		kwargs = map[string]any{}
	}
	request := map[string]any{
		"call_id":       callID,
		"controller_id": controller,
		"type":          kind,
		"prop":          prop,
		"args":          args,
		"kwargs":        kwargs,
	}
	line, err := json.Marshal(request)
	if err != nil {
		active.remove(callID)
		return nil, err
	}
	active.pusher(string(line))
	select {
	case result := <-ch:
		if result.failed {
			return nil, fmt.Errorf("%s", result.err)
		}
		return result.value, nil
	case <-time.After(timeout):
		active.remove(callID)
		return nil, fmt.Errorf("前端 %s.%s 在 %dms 内没有回包", controller, prop, timeout.Milliseconds())
	}
}

func (b *jsBridge) remove(callID string) {
	b.mu.Lock()
	delete(b.pending, callID)
	b.mu.Unlock()
}

// JSResolveReturn 处理前端回包入口：{call_id, state, data}。返回是否认领了这条回包。
func JSResolveReturn(raw string) bool {
	active := currentBridge()
	if active == nil {
		return false
	}
	var data map[string]any
	if err := json.Unmarshal([]byte(raw), &data); err != nil {
		return false
	}
	callID, ok := data["call_id"].(string)
	if !ok {
		return false
	}
	active.mu.Lock()
	ch := active.pending[callID]
	if ch != nil {
		delete(active.pending, callID)
	}
	active.mu.Unlock()
	if ch == nil {
		return false
	}
	state, _ := data["state"].(string)
	if state == "" {
		state = "reject"
	}
	payload := data["data"]
	if state == "resolve" {
		ch <- jsResult{value: payload}
	} else {
		text, ok := payload.(string)
		if !ok {
			if payload == nil {
				text = "null"
			} else if encoded, err := json.Marshal(payload); err == nil {
				text = string(encoded)
			} else {
				text = fmt.Sprint(payload)
			}
		}
		ch <- jsResult{err: text, failed: true}
	}
	return true
}
