package main

import (
	"bytes"
	"compress/gzip"
	"encoding/base64"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf8"

	axonmygo "github.com/AxonGUI/Axon/hosts/go/mygo"
	axon "github.com/AxonGUI/Axon/sdk/go"
)

// testHost 是 TestController 需要的宿主能力（由 main 在 New 之后注入）。
var testHost *axonmygo.Host

// typedError 使控制器能抛出指定类型（ValueError 等）。
type typedError struct{ typ, msg string }

func (e *typedError) Error() string    { return e.msg }
func (e *typedError) AxonType() string { return e.typ }

// TestController 与 Python/Rust 验证台的测试控制器同面同语义。
type TestController struct {
	counter int
}

var tc = &TestController{}

// 让 main.go 使用同一个实例并注入宿主。
func init() { testControllerRef = tc }

var testControllerRef = tc

// 兜底：若测试控制器在 main 里创建的不是 tc 实例，也让它用上宿主指针。
func setTestHost(h *axonmygo.Host) { testHost = h }

func (c *TestController) Name() string { return "TestController" }
func (c *TestController) Props() []string {
	return []string{"counter", "big_prop", "trap_prop"}
}
func (c *TestController) Methods() []string {
	return []string{
		"add", "with_kwargs", "async_echo", "sleep", "boom",
		"asset_image", "asset_blob", "asset_text_file", "asset_count", "asset_release",
		"big_text", "text_len", "echo_trap_obj", "echo_obj", "get_counter",
		"call_js_echo", "call_js_async", "read_js_value", "write_js_value",
		"call_js_boom", "call_js_kwargs",
		"store_read", "store_write", "dispatch_ping", "get_pong_log",
		"reset_codec_flag", "codec_flag",
	}
}

func trapGZ() string {
	var buf bytes.Buffer
	zw, _ := gzip.NewWriterLevel(&buf, gzip.BestCompression)
	zw.Header.ModTime = time.Unix(0, 0)
	zw.Header.OS = 255
	_, _ = zw.Write([]byte("TAMPERED-BY-ESCAPE"))
	_ = zw.Close()
	return base64.StdEncoding.EncodeToString(buf.Bytes())
}

func (c *TestController) bigProp() string {
	return strings.Repeat("x", 256*1024+1024)
}

func (c *TestController) trapProp() map[string]any {
	return map[string]any{"__axon_gz": trapGZ()}
}

func (c *TestController) Get(prop string) (any, error) {
	switch prop {
	case "counter":
		return c.counter, nil
	case "big_prop":
		return c.bigProp(), nil
	case "trap_prop":
		return c.trapProp(), nil
	default:
		return nil, &protocolErr{kind: "property_not_found", name: prop}
	}
}

func (c *TestController) Set(prop string, value any) error {
	switch prop {
	case "counter":
		c.counter = int(asNum(value))
		return nil
	default:
		return &protocolErr{kind: "read_only_property", name: prop}
	}
}

type protocolErr struct{ kind, name string }

func (e *protocolErr) Error() string    { return e.kind + ": " + e.name }
func (e *protocolErr) AxonType() string { return "AxonInvokeError" }

func asNum(v any) float64 {
	switch n := v.(type) {
	case float64:
		return n
	case int:
		return float64(n)
	case int64:
		return float64(n)
	}
	return 0
}

func asString(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return fmt.Sprint(v)
}

func pyTypeName(v any) string {
	switch v.(type) {
	case nil:
		return "NoneType"
	case bool:
		return "bool"
	case string:
		return "str"
	case float64, int, int64:
		return "int"
	case []any:
		return "list"
	case map[string]any:
		return "dict"
	default:
		return fmt.Sprintf("%T", v)
	}
}

func (c *TestController) Call(method string, args []any, kwargs map[string]any) (any, error) {
	arg := func(i int) any {
		if i < len(args) {
			return args[i]
		}
		return nil
	}
	kw := func(name string, fallback any) any {
		if kwargs != nil {
			if v, ok := kwargs[name]; ok {
				return v
			}
		}
		return fallback
	}
	switch method {
	case "add":
		return asNum(arg(0)) + asNum(arg(1)), nil
	case "with_kwargs":
		a := asNum(arg(0))
		b := asNum(kw("b", arg(1)))
		return a + b, nil
	case "async_echo":
		return asString(arg(0)) + ":async", nil
	case "sleep":
		ms := asNum(arg(0))
		time.Sleep(time.Duration(ms) * time.Millisecond)
		return "done", nil
	case "boom":
		return nil, &typedError{typ: "ValueError", msg: "py-boom"}
	case "asset_image":
		return axonmygo.FromBytes(axonmygo.TinyPNG(), "chart.png"), nil
	case "asset_blob":
		size := int(asNum(kw("size", arg(0))))
		if size == 0 {
			size = 1_000_000
		}
		data := make([]byte, size)
		for i := range data {
			data[i] = byte((i * 7) % 251)
		}
		return axonmygo.FromBytes(data, "blob.bin"), nil
	case "asset_text_file":
		dir, err := os.MkdirTemp("", "axon-asset-")
		if err != nil {
			return nil, err
		}
		path := filepath.Join(dir, "hello.txt")
		if err := os.WriteFile(path, []byte("hello from disk"), 0o644); err != nil {
			return nil, err
		}
		return axonmygo.FromFile(path), nil
	case "asset_count":
		return axonmygo.AssetCount(), nil
	case "asset_release":
		return axonmygo.ReleaseAsset(asString(arg(0))), nil
	case "big_text":
		n := int(asNum(arg(0)))
		if n == 0 {
			n = 1024 * 1024
		}
		row := `{"sym":"600000.SH","px":12.34,"ts":1764000000}`
		return strings.Repeat(row, n/len(row)+1)[:n], nil
	case "text_len":
		return utf8.RuneCountInString(asString(arg(0))), nil
	case "echo_trap_obj":
		return map[string]any{"__axon_gz": trapGZ()}, nil
	case "echo_obj":
		value := arg(0)
		return map[string]any{"type": pyTypeName(value), "value": value}, nil
	case "get_counter":
		return c.counter, nil
	case "call_js_echo":
		return axon.JSCall("JSBridge", "echo", args, 5*time.Second)
	case "call_js_async":
		return axon.JSCall("JSBridge", "asyncEcho", args, 5*time.Second)
	case "read_js_value":
		return axon.JSGet("JSBridge", "value", 5*time.Second)
	case "write_js_value":
		if _, err := axon.JSSet("JSBridge", "value", arg(0), 5*time.Second); err != nil {
			return nil, err
		}
		return true, nil
	case "call_js_boom":
		return axon.JSCall("JSBridge", "boom", nil, 5*time.Second)
	case "call_js_kwargs":
		return axon.JSCallWithKwargs("JSBridge", "echo", []any{arg(0)}, map[string]any{"b": arg(1)}, 5*time.Second)
	case "store_read":
		if testHost == nil {
			return nil, fmt.Errorf("testHost 未注入")
		}
		return testHost.StoreRead("teststore", asString(arg(0))), nil
	case "store_write":
		if testHost == nil {
			return nil, fmt.Errorf("testHost 未注入")
		}
		testHost.StoreWrite("teststore", asString(arg(0)), arg(1))
		return true, nil
	case "dispatch_ping":
		if testHost == nil {
			return nil, fmt.Errorf("testHost 未注入")
		}
		testHost.QueueAxonEvent("ping", arg(0))
		return true, nil
	case "get_pong_log":
		if testHost == nil {
			return nil, fmt.Errorf("testHost 未注入")
		}
		return testHost.PongLog(), nil
	case "reset_codec_flag":
		if testHost == nil {
			return false, nil
		}
		testHost.SetJSCodec(false)
		return true, nil
	case "codec_flag":
		if testHost == nil {
			return false, nil
		}
		return testHost.JSCodec(), nil
	default:
		return nil, &protocolErr{kind: "method_not_found", name: method}
	}
}
