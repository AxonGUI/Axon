// Package axon 用 Go 写 Axon 控制器。
//
// 用法（与 Node SDK 同形）：
//
//	type Shop struct{ Total float64 `axon:"total"` }
//	func (s *Shop) Add(a, b float64) float64 { return a + b }
//	func (s *Shop) Get_total() float64       { return s.Total }
//
//	func main() { axon.Serve(&Shop{}) } // stdin/stdout 上跑协议
//
// 前端侧不需要任何改动：`await Axon.Shop.add(1, 2)` 与 Python 控制器同语义。
// 线格式见仓库根 spec/controller.md。
package axon

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"reflect"
	"runtime/debug"
	"strings"
	"sync"
	"unicode"
)

// ProtocolVersion 是当前 SDK 实现的协议主版本。
const ProtocolVersion = 2

// Options 是 Serve 的可选参数；零值即 stdin/stdout。
type Options struct {
	Name string    // hello 里的显示名，默认取控制器类型名
	In   io.Reader // 默认 os.Stdin
	Out  io.Writer // 默认 os.Stdout
}

// Run 是 Serve 的旧名字，保留一个版本兼容。
//
// Deprecated: 用 Serve，和 Node SDK 的 serve() 同名同义。
func Run(args ...any) error { return Serve(args...) }

type request struct {
	ID         string          `json:"id"`
	Op         string          `json:"op"`
	Controller string          `json:"controller,omitempty"`
	Name       string          `json:"name,omitempty"`
	Args       []any           `json:"args,omitempty"`
	Kwargs     map[string]any  `json:"kwargs,omitempty"`
	Value      json.RawMessage `json:"value,omitempty"`
}

type errorPayload struct {
	Type      string `json:"type"`
	Message   string `json:"message"`
	Traceback string `json:"traceback,omitempty"`
}

type response struct {
	ID    string        `json:"id"`
	OK    bool          `json:"ok"`
	Value any           `json:"value"`
	Error *errorPayload `json:"error,omitempty"`
}

// TypedError 让控制器自定义回给前端的错误类型名（默认取 Go 类型名）。
type TypedError interface {
	error
	AxonType() string
}

// protocolError 是协议级错误的统一类型：AxonType 固定 "AxonInvokeError"，
// message 只放 "kind: name"，与 Node SDK 同形。
type protocolError struct {
	kind string
	name string
}

func (e *protocolError) Error() string    { return e.kind + ": " + e.name }
func (e *protocolError) AxonType() string { return "AxonInvokeError" }

type target struct {
	name  string
	kind  int // 0 = 方法, 1 = 属性
	fn    reflect.Value
	field reflect.Value
	typ   reflect.Type
}

// Serve 在 in/out 上提供控制器服务，阻塞直到输入 EOF。
//
// 与 Node SDK 的 serve() 同名同义：都是「把控制器挂到 stdio 上」。
// Node 的 serve() 返回句柄（事件循环自己活着），Go 这里直接阻塞。
func Serve(args ...any) error {
	var opts Options
	controllers := make([]any, 0, len(args))
	for _, arg := range args {
		switch v := arg.(type) {
		case Options:
			opts = v
		case *Options:
			if v != nil {
				opts = *v
			}
		default:
			controllers = append(controllers, arg)
		}
	}
	if len(controllers) == 0 {
		return errors.New("axon: Serve 需要至少一个控制器")
	}
	if opts.Name != "" && len(controllers) > 1 {
		return errors.New("axon: 多控制器时不能用 Options.Name（名字取自各控制器类型名）")
	}

	byName := make(map[string]map[string]*target, len(controllers))
	for _, controller := range controllers {
		value := reflect.ValueOf(controller)
		if value.Kind() != reflect.Ptr {
			return fmt.Errorf("axon: 控制器必须传指针（*T），拿到 %T", controller)
		}
		for value.Kind() == reflect.Ptr {
			if value.IsNil() {
				return errors.New("axon: 控制器不能是 nil")
			}
			value = value.Elem()
		}
		if value.Kind() != reflect.Struct {
			return fmt.Errorf("axon: 控制器必须是结构体（或结构体指针），拿到 %s", value.Kind())
		}
		targets, err := indexTargets(value)
		if err != nil {
			return err
		}
		if targets == nil {
			return errors.New("axon: 控制器没有可暴露的方法或字段")
		}
		name := value.Type().Name()
		if opts.Name != "" {
			name = opts.Name
		}
		if _, dup := byName[name]; dup {
			return fmt.Errorf("axon: 控制器名 %q 重复", name)
		}
		byName[name] = targets
	}

	in := opts.In
	if in == nil {
		in = os.Stdin
	}
	out := opts.Out
	if out == nil {
		out = os.Stdout
	}

	var writeMu sync.Mutex
	send := func(payload response) {
		line, err := json.Marshal(payload)
		if err != nil {
			line, _ = json.Marshal(response{ID: payload.ID, OK: false, Error: &errorPayload{Type: "AxonEncodeError", Message: err.Error()}})
		}
		writeMu.Lock()
		defer writeMu.Unlock()
		_, _ = out.Write(append(line, '\n'))
	}

	hello := make(map[string]any, len(byName))
	for name, targets := range byName {
		methods := make([]string, 0, len(targets))
		props := make([]string, 0, len(targets))
		for _, t := range targets {
			if t.kind == 0 {
				methods = append(methods, t.name)
			} else {
				props = append(props, t.name)
			}
		}
		hello[name] = map[string]any{"methods": methods, "props": props}
	}
	line, _ := json.Marshal(map[string]any{
		"op": "hello", "protocol": ProtocolVersion, "controllers": hello,
	})
	writeMu.Lock()
	_, _ = out.Write(append(line, '\n'))
	writeMu.Unlock()

	only := ""
	if len(byName) == 1 {
		for name := range byName {
			only = name
		}
	}

	scanner := bufio.NewScanner(in)
	scanner.Buffer(make([]byte, 0, 64*1024), 16*1024*1024)
	var wg sync.WaitGroup
	for scanner.Scan() {
		input := strings.TrimSpace(scanner.Text())
		if input == "" {
			continue
		}
		var msg request
		if err := json.Unmarshal([]byte(input), &msg); err != nil {
			continue // 协议之外的行忽略；日志应写 stderr
		}
		wg.Add(1)
		go func(m request) {
			defer wg.Done()
			defer func() {
				if r := recover(); r != nil {
					send(response{ID: m.ID, OK: false, Error: &errorPayload{
						Type: "AxonPanic", Message: fmt.Sprint(r), Traceback: string(debug.Stack()),
					}})
				}
			}()
			controllerName := m.Controller
			if controllerName == "" {
				controllerName = only
			}
			targets := byName[controllerName]
			if targets == nil {
				send(response{ID: m.ID, OK: false, Error: &errorPayload{
					Type: "AxonInvokeError", Message: (&protocolError{"unknown_controller", controllerName}).Error(),
				}})
				return
			}
			t, ok := targets[m.Name]
			if !ok {
				kind := "property_not_found"
				if m.Op == "call" {
					kind = "method_not_found"
				}
				send(response{ID: m.ID, OK: false, Error: &errorPayload{
					Type: "AxonInvokeError", Message: (&protocolError{kind, m.Name}).Error(),
				}})
				return
			}
			if t.kind == 0 && m.Op != "call" {
				send(response{ID: m.ID, OK: false, Error: &errorPayload{
					Type: "AxonInvokeError", Message: (&protocolError{"property_is_method", m.Name}).Error(),
				}})
				return
			}
			value, err := t.invoke(msg)
			if err != nil {
				send(response{ID: m.ID, OK: false, Error: describe(err)})
				return
			}
			send(response{ID: m.ID, OK: true, Value: value})
		}(msg)
	}
	wg.Wait() // stdin 关闭后等在途请求写完，避免最后一条响应被进程退出吞掉
	return scanner.Err()
}

func describe(err error) *errorPayload {
	var typed TypedError
	typeName := "AxonInvokeError"
	if errors.As(err, &typed) {
		typeName = typed.AxonType()
	}
	return &errorPayload{Type: typeName, Message: err.Error(), Traceback: string(debug.Stack())}
}

func (t *target) invoke(msg request) (any, error) {
	if t.kind == 1 {
		if msg.Op != "get" && msg.Op != "set" {
			return nil, fmt.Errorf("%s: 属性只支持 get/set", t.name)
		}
		if msg.Op == "get" {
			return t.getValue()
		}
		var raw any
		if len(msg.Value) > 0 {
			if err := json.Unmarshal(msg.Value, &raw); err != nil {
				return nil, fmt.Errorf("AxonInvokeError: 读不懂 value: %w", err)
			}
		}
		return nil, t.setValue(raw)
	}
	return t.callValue(msg.Args, msg.Kwargs)
}

func (t *target) getValue() (any, error) {
	return t.field.Interface(), nil
}

func (t *target) setValue(raw any) error {
	converted, err := coerce(raw, t.typ)
	if err != nil {
		return err
	}
	t.field.Set(converted)
	return nil
}

func (t *target) callValue(argsIn []any, kwargs map[string]any) (any, error) {
	if t.kind != 0 {
		return nil, fmt.Errorf("%s: 不是方法", t.name)
	}
	fnType := t.fn.Type()
	if fnType.IsVariadic() {
		return nil, &protocolError{"variadic_unsupported", t.name}
	}
	if len(kwargs) > 0 {
		return nil, &protocolError{"kwargs_unsupported", t.name}
	}
	args := make([]reflect.Value, fnType.NumIn())
	for i := 0; i < fnType.NumIn(); i++ {
		var raw any
		if i < len(argsIn) {
			raw = argsIn[i]
		}
		converted, err := coerce(raw, fnType.In(i))
		if err != nil {
			return nil, fmt.Errorf("AxonInvokeError: 第 %d 个参数: %w", i+1, err)
		}
		args[i] = converted
	}
	outs := t.fn.Call(args)
	if n := len(outs); n > 0 {
		if last := outs[n-1]; last.Type().Implements(reflect.TypeOf((*error)(nil)).Elem()) && !last.IsNil() {
			return nil, last.Interface().(error)
		}
		return outs[0].Interface(), nil
	}
	return nil, nil
}

func indexTargets(value reflect.Value) (map[string]*target, error) {
	out := map[string]*target{}
	typ := value.Type()
	for i := 0; i < typ.NumField(); i++ {
		field := typ.Field(i)
		if field.PkgPath != "" {
			continue // 未导出
		}
		name := field.Tag.Get("axon")
		if name == "-" {
			continue
		}
		if name == "" {
			name = lowerFirst(field.Name)
		}
		fieldValue := value.Field(i)
		if !fieldValue.CanSet() {
			continue
		}
		out[name] = &target{name: name, kind: 1, field: fieldValue, typ: field.Type}
	}
	ptr := value.Addr()
	for i := 0; i < ptr.NumMethod(); i++ {
		method := ptr.Type().Method(i)
		if !unicode.IsUpper(rune(method.Name[0])) {
			continue
		}
		name := lowerFirst(method.Name)
		if _, exists := out[name]; exists {
			return nil, fmt.Errorf("axon: 字段与同名方法冲突（%s），改名或给字段加 axon:\"-\"", name)
		}
		out[name] = &target{name: name, kind: 0, fn: ptr.Method(i)}
	}
	if len(out) == 0 {
		return nil, nil
	}
	return out, nil
}

func lowerFirst(s string) string {
	if s == "" {
		return s
	}
	r := []rune(s)
	r[0] = unicode.ToLower(r[0])
	return string(r)
}

func coerce(raw any, want reflect.Type) (reflect.Value, error) {
	if raw == nil {
		switch want.Kind() {
		case reflect.Pointer, reflect.Interface, reflect.Slice, reflect.Map:
			return reflect.Zero(want), nil
		}
		return reflect.Value{}, fmt.Errorf("不能把 null 传给 %s", want)
	}
	got := reflect.ValueOf(raw)
	if got.Type().AssignableTo(want) {
		return got, nil
	}
	switch want.Kind() {
	case reflect.Interface:
		return got, nil
	case reflect.String:
		if s, ok := raw.(string); ok {
			return reflect.ValueOf(s).Convert(want), nil
		}
	case reflect.Bool:
		if b, ok := raw.(bool); ok {
			return reflect.ValueOf(b), nil
		}
	case reflect.Float64, reflect.Float32:
		if n, ok := raw.(float64); ok {
			return reflect.ValueOf(n).Convert(want), nil
		}
	case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
		if n, ok := raw.(float64); ok {
			if n != math.Trunc(n) {
				return reflect.Value{}, fmt.Errorf("期望 %s，拿到 %v（小数不能传给整数参数）", want, n)
			}
			return reflect.ValueOf(int64(n)).Convert(want), nil
		}
	case reflect.Slice:
		if items, ok := raw.([]any); ok {
			result := reflect.MakeSlice(want, len(items), len(items))
			for i, item := range items {
				converted, err := coerce(item, want.Elem())
				if err != nil {
					return reflect.Value{}, err
				}
				result.Index(i).Set(converted)
			}
			return result, nil
		}
	case reflect.Map:
		if items, ok := raw.(map[string]any); ok && want.Key().Kind() == reflect.String {
			result := reflect.MakeMapWithSize(want, len(items))
			for k, item := range items {
				converted, err := coerce(item, want.Elem())
				if err != nil {
					return reflect.Value{}, err
				}
				result.SetMapIndex(reflect.ValueOf(k).Convert(want.Key()), converted)
			}
			return result, nil
		}
	}
	return reflect.Value{}, fmt.Errorf("期望 %s，拿到 %T", want, raw)
}
