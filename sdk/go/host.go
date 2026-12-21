package axon

import (
	"encoding/json"
	"errors"
	"fmt"
	"runtime/debug"
	"strings"
	"sync"
	"sync/atomic"
)

// Host 把若干控制器（本地 Server + 远程子进程）挂到同一套协议上：
// 图形宿主收到前端的调用后交给 DispatchLine / DispatchLineFor，
// 再把结果发回前端。stdio 服务（Serve）不经过 Host，但协议一致。
type Host struct {
	mu      sync.RWMutex
	servers []Server
	byName  map[string]Server
	remotes []*Remote
	codec   bool
	seq     atomic.Uint64
}

// NewHost 建一个启用大字符串压缩（与 Python/Rust 宿主约定一致）的 Host。
func NewHost(controllers ...any) (*Host, error) {
	return NewHostWithCodec(true, controllers...)
}

// NewHostWithCodec 建 Host；codec=false 时前端不应启用压缩（hello 不声明）。
func NewHostWithCodec(codec bool, controllers ...any) (*Host, error) {
	host := &Host{byName: map[string]Server{}, codec: codec}
	for _, controller := range controllers {
		if err := host.Register(controller); err != nil {
			return nil, err
		}
	}
	return host, nil
}

// CodecEnabled 报告 Host 是否对 args/kwargs/返回值做压缩编解码。
func (h *Host) CodecEnabled() bool { return h.codec }

// Register 登记一个控制器：实现了 Server 的直接用，否则反射结构体指针。
func (h *Host) Register(controller any, opts ...ServerOption) error {
	server, err := ServerOf(controller, opts...)
	if err != nil {
		return err
	}
	return h.RegisterServer(server)
}

// RegisterServer 登记一个 Server 实例；名字重复会报错。
func (h *Host) RegisterServer(server Server) error {
	if server == nil {
		return errors.New("axon: 控制器不能是 nil")
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	name := server.Name()
	if name == "" {
		return errors.New("axon: 控制器名不能为空")
	}
	if _, dup := h.byName[name]; dup {
		return fmt.Errorf("axon: 控制器名 %q 重复", name)
	}
	h.byName[name] = server
	h.servers = append(h.servers, server)
	return nil
}

// Server 按名字取回已登记的控制器（没有则返回 nil）。
func (h *Host) Server(name string) Server {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return h.byName[name]
}

// Hello 返回协议握手对象（与 stdio 服务的首行同形）。
func (h *Host) Hello() map[string]any {
	h.mu.RLock()
	defer h.mu.RUnlock()
	controllers := make(map[string]any, len(h.servers))
	for _, server := range h.servers {
		controllers[server.Name()] = map[string]any{
			"methods": nonNilStrings(server.Methods()),
			"props":   nonNilStrings(server.Props()),
		}
	}
	return map[string]any{
		"op":          "hello",
		"protocol":    ProtocolVersion,
		"controllers": controllers,
	}
}

func nonNilStrings(items []string) []string {
	if items == nil {
		return []string{}
	}
	return items
}

// SpawnRemote 启动一个 stdio 控制器子进程并接入路由，返回它声明的控制器名。
func (h *Host) SpawnRemote(command string, args []string, envs map[string]string) ([]string, error) {
	remote, err := SpawnRemote(command, args, envs)
	if err != nil {
		return nil, err
	}
	h.mu.Lock()
	h.remotes = append(h.remotes, remote)
	h.mu.Unlock()
	return remote.Controllers(), nil
}

// TakeRemoteEvents 取走所有远程进程推上来的事件行（`{op:"event", ...}`）。
func (h *Host) TakeRemoteEvents() []map[string]any {
	h.mu.RLock()
	remotes := append([]*Remote(nil), h.remotes...)
	h.mu.RUnlock()
	var events []map[string]any
	for _, remote := range remotes {
		events = append(events, remote.TakeEvents()...)
	}
	return events
}

// Close 结束所有远程子进程。
func (h *Host) Close() {
	h.mu.Lock()
	remotes := h.remotes
	h.remotes = nil
	h.mu.Unlock()
	for _, remote := range remotes {
		remote.Close()
	}
}

// DispatchLine 处理一条请求并返回一条响应 JSON（不含换行），错误保持内核原样。
func (h *Host) DispatchLine(line string) string {
	return h.dispatch(line, "", false)
}

// DispatchLineFor 处理某个窗口（web）发来的请求，并把「方法/属性/控制器不存在」
// 翻成 Python 侧同形的 RuntimeError（带完整 traceback），与 Tauri 宿主一致。
func (h *Host) DispatchLineFor(web, line string) string {
	return h.dispatch(line, web, true)
}

func (h *Host) dispatch(line, web string, compat bool) string {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal([]byte(line), &fields); err != nil {
		return marshalResponse(json.RawMessage("null"), false, nil, &errorPayload{
			Type: "AxonInvokeError", Message: "bad_request: " + err.Error(),
		})
	}
	id := idField(fields)
	response := h.dispatchFields(fields, id, web, compat)
	return response
}

func idField(fields map[string]json.RawMessage) json.RawMessage {
	for _, key := range []string{"call_id", "id"} {
		if raw, ok := fields[key]; ok && len(raw) > 0 && string(raw) != "null" {
			return raw
		}
	}
	return json.RawMessage("null")
}

func fieldString(fields map[string]json.RawMessage, keys ...string) string {
	for _, key := range keys {
		raw, ok := fields[key]
		if !ok || len(raw) == 0 {
			continue
		}
		var value string
		if err := json.Unmarshal(raw, &value); err == nil {
			return value
		}
	}
	return ""
}

func (h *Host) dispatchFields(fields map[string]json.RawMessage, id json.RawMessage, web string, compat bool) string {
	controller := fieldString(fields, "controller_id", "controller")
	op := fieldString(fields, "type", "op")
	target := fieldString(fields, "prop", "name")

	// 远程控制器按 controller 字段路由；本地先查。
	h.mu.RLock()
	server := h.byName[controller]
	localCount := len(h.servers)
	var localOnly Server
	if localCount == 1 {
		localOnly = h.servers[0]
	}
	var remote *Remote
	if server == nil && controller != "" {
		for _, candidate := range h.remotes {
			if candidate.Has(controller) {
				remote = candidate
				break
			}
		}
	}
	h.mu.RUnlock()

	if controller == "" && localCount == 1 && server == nil && remote == nil {
		server = localOnly
		controller = server.Name()
	}

	if server == nil && remote == nil {
		detail := controller
		if detail == "" {
			detail = fmt.Sprintf("未指定 controller（进程内 %d 个）", localCount)
		}
		response := marshalResponse(id, false, nil, protocolPayload("unknown_controller", detail))
		if compat && web != "" {
			response = pythonCompat(fields, response)
		}
		return response
	}

	if remote != nil {
		// 用前端 call_id 当远程 id；前端 id 不是字符串时生成内部 id，回包再换回原 id。
		remoteID := ""
		var idString string
		if err := json.Unmarshal(id, &idString); err == nil && idString != "" {
			remoteID = idString
		} else {
			remoteID = fmt.Sprintf("r%d", h.seq.Add(1))
		}
		reply, err := remote.Request(remoteID, controller, op, target,
			rawOrNil(fields["args"]), rawOrNil(fields["kwargs"]), rawOrNil(fields["value"]))
		if err != nil {
			response := marshalResponse(id, false, nil, protocolPayload("remote_unavailable", err.Error()))
			if compat && web != "" {
				response = pythonCompat(fields, response)
			}
			return response
		}
		reply["id"] = id
		data, marshalErr := json.Marshal(reply)
		if marshalErr != nil {
			return marshalResponse(id, false, nil, &errorPayload{
				Type: "AxonEncodeError", Message: marshalErr.Error(),
			})
		}
		if compat && web != "" {
			return pythonCompat(fields, string(data))
		}
		return string(data)
	}

	// 本地控制器。
	if op == "set" {
		for _, method := range server.Methods() {
			if method == target {
				response := marshalResponse(id, false, nil, protocolPayload("property_is_method", target))
				if compat && web != "" {
					response = pythonCompat(fields, response)
				}
				return response
			}
		}
	}
	args := decodeArgs(fields["args"])
	kwargs := decodeKwargs(fields["kwargs"])
	if h.codec {
		for i := range args {
			args[i] = CodecDecode(args[i])
		}
		for key, value := range kwargs {
			kwargs[key] = CodecDecode(value)
		}
	}
	var value any
	var err error
	func() {
		defer func() {
			if recovered := recover(); recovered != nil {
				err = &panicError{value: fmt.Sprint(recovered), stack: string(debug.Stack())}
			}
		}()
		switch op {
		case "call":
			value, err = server.Call(target, args, kwargs)
		case "get":
			value, err = server.Get(target)
		case "set":
			value, err = h.setValue(server, target, fields, args)
		default:
			err = &protocolError{"unknown_op", op}
		}
	}()
	if err != nil {
		response := marshalResponse(id, false, nil, describeHostError(err))
		if compat && web != "" {
			response = pythonCompat(fields, response)
		}
		return response
	}
	if h.codec {
		value = CodecEncode(value)
	}
	return marshalResponse(id, true, value, nil)
}

// setValue 取 set 的载荷：优先 `value` 字段，没有就用 args[0]（前端 set 与 call 同形）。
func (h *Host) setValue(server Server, target string, fields map[string]json.RawMessage, args []any) (any, error) {
	var value any
	if raw := rawOrNil(fields["value"]); len(raw) > 0 {
		if err := json.Unmarshal(raw, &value); err != nil {
			return nil, fmt.Errorf("bad_request: 读不懂 value: %w", err)
		}
	} else if len(args) > 0 {
		value = args[0]
	}
	return nil, server.Set(target, value)
}

func rawOrNil(raw json.RawMessage) json.RawMessage {
	if len(raw) == 0 || string(raw) == "null" {
		return nil
	}
	return raw
}

func decodeArgs(raw json.RawMessage) []any {
	if len(raw) == 0 || string(raw) == "null" {
		return nil
	}
	var args []any
	if err := json.Unmarshal(raw, &args); err != nil {
		return nil
	}
	return args
}

func decodeKwargs(raw json.RawMessage) map[string]any {
	if len(raw) == 0 || string(raw) == "null" {
		return map[string]any{}
	}
	var kwargs map[string]any
	if err := json.Unmarshal(raw, &kwargs); err != nil || kwargs == nil {
		return map[string]any{}
	}
	return kwargs
}

type panicError struct {
	value string
	stack string
}

func (e *panicError) Error() string { return e.value }

func protocolPayload(kind, name string) *errorPayload {
	return &errorPayload{Type: "AxonInvokeError", Message: kind + ": " + name}
}

func describeHostError(err error) *errorPayload {
	if proto, ok := err.(*protocolError); ok {
		return protocolPayload(proto.kind, proto.name)
	}
	if panicErr, ok := err.(*panicError); ok {
		return &errorPayload{
			Type: "AxonPanic", Message: panicErr.value, Traceback: panicErr.stack,
		}
	}
	typeName := "AxonInvokeError"
	if typed, ok := err.(TypedError); ok {
		typeName = typed.AxonType()
	}
	var typed TypedError
	if errors.As(err, &typed) {
		typeName = typed.AxonType()
	}
	return &errorPayload{
		Type: typeName, Message: err.Error(), Traceback: tracebackFor(err),
	}
}

func tracebackFor(err error) string {
	_ = err
	return string(debug.Stack())
}

func marshalResponse(id json.RawMessage, ok bool, value any, err *errorPayload) string {
	body := map[string]any{"id": id, "ok": ok}
	if ok {
		body["value"] = value
	} else {
		body["error"] = err
	}
	data, marshalErr := json.Marshal(body)
	if marshalErr != nil {
		fallback, _ := json.Marshal(map[string]any{
			"id": id, "ok": false,
			"error": &errorPayload{Type: "AxonEncodeError", Message: marshalErr.Error()},
		})
		return string(fallback)
	}
	return string(data)
}

// pythonCompat 把内核的 AxonInvokeError 协议错误翻成 Python 侧同形的
// RuntimeError（带完整 traceback），消息格式与 Tauri 宿主一致。
func pythonCompat(fields map[string]json.RawMessage, response string) string {
	var value map[string]any
	if err := json.Unmarshal([]byte(response), &value); err != nil {
		return response
	}
	if ok, _ := value["ok"].(bool); ok {
		return response
	}
	errorObj, _ := value["error"].(map[string]any)
	if errorObj == nil {
		return response
	}
	kind, _ := errorObj["type"].(string)
	if kind != "AxonInvokeError" {
		return response
	}
	message, _ := errorObj["message"].(string)
	web := fieldString(fields, "web_name")
	controller := fieldString(fields, "controller_id", "controller")
	var text string
	switch {
	case strings.HasPrefix(message, "method_not_found: "):
		prop := strings.TrimPrefix(message, "method_not_found: ")
		text = fmt.Sprintf("Property %s of Controller %s of Web %s not found", prop, controller, web)
	case strings.HasPrefix(message, "property_not_found: "):
		prop := strings.TrimPrefix(message, "property_not_found: ")
		text = fmt.Sprintf("Property %s of Controller %s of Web %s not found", prop, controller, web)
	case strings.HasPrefix(message, "unknown_controller: "):
		rest := strings.TrimPrefix(message, "unknown_controller: ")
		if rest == "" || strings.HasPrefix(rest, "未指定") {
			return response
		}
		text = fmt.Sprintf("Controller %s of Web %s not found", rest, web)
	default:
		return response
	}
	value["error"] = map[string]any{
		"type":    "RuntimeError",
		"message": text,
		"traceback": "Traceback (most recent call last):\n" +
			"  File \"<go host>\", line 0, in dispatch\n" +
			"RuntimeError: " + text,
	}
	data, err := json.Marshal(value)
	if err != nil {
		return response
	}
	return string(data)
}
