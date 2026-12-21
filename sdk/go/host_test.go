package axon

import (
	"encoding/json"
	"strings"
	"testing"
)

type sampleController struct {
	Value string
}

func (s *sampleController) Echo(text string) string { return text }
func (s *sampleController) Add(a, b int) int       { return a + b }

func decodeReply(t *testing.T, raw string) map[string]any {
	t.Helper()
	var reply map[string]any
	if err := json.Unmarshal([]byte(raw), &reply); err != nil {
		t.Fatalf("响应不是 JSON: %v (%s)", err, raw)
	}
	return reply
}

func TestCodecRoundTrip(t *testing.T) {
	small := "short"
	if got := CodecEncode(small); got != small {
		t.Fatalf("短字符串不该压缩，拿到 %#v", got)
	}
	big := strings.Repeat("x", GZThreshold+1024)
	encoded := CodecEncode(big)
	wrapped, ok := encoded.(map[string]any)
	if !ok || wrapped[gzKey] == nil {
		t.Fatalf("长字符串应压成 __axon_gz，拿到 %T", encoded)
	}
	if got := CodecDecode(encoded); got != big {
		t.Fatalf("压缩往返不一致，长度 %v", got)
	}
	withKey := map[string]any{gzKey: "user-data", "n": float64(1)}
	encoded = CodecEncode(withKey)
	outer, ok := encoded.(map[string]any)
	if !ok || outer[escKey] == nil {
		t.Fatalf("带 __axon_gz 键的对象应包 __axon_esc，拿到 %#v", encoded)
	}
	decoded := CodecDecode(encoded).(map[string]any)
	if decoded[gzKey] != "user-data" {
		t.Fatalf("转义往返不一致: %#v", decoded)
	}
}

func TestHostDispatchAndCodec(t *testing.T) {
	host, err := NewHostWithCodec(true, &sampleController{})
	if err != nil {
		t.Fatal(err)
	}
	defer host.Close()

	hello := host.Hello()
	controllers := hello["controllers"].(map[string]any)
	sample, ok := controllers["sampleController"].(map[string]any)
	if !ok {
		t.Fatalf("hello 缺少控制器: %#v", hello)
	}
	methods := sample["methods"].([]string)
	if len(methods) != 2 || methods[0] != "add" || methods[1] != "echo" {
		t.Fatalf("方法表不对: %#v", methods)
	}

	reply := decodeReply(t, host.DispatchLine(
		`{"call_id":"1","controller_id":"sampleController","type":"call","prop":"add","args":[2,3]}`))
	if reply["ok"] != true || reply["value"] != float64(5) {
		t.Fatalf("调用回包不对: %#v", reply)
	}

	big := strings.Repeat("x", GZThreshold+1024)
	payload, _ := json.Marshal(map[string]any{
		"call_id": "2", "controller_id": "sampleController", "type": "call", "prop": "echo",
		"args": []any{big},
	})
	reply = decodeReply(t, host.DispatchLine(string(payload)))
	if reply["ok"] != true {
		t.Fatalf("大字符串回包失败: %#v", reply)
	}
	wrapped, ok := reply["value"].(map[string]any)
	if !ok || wrapped[gzKey] == nil {
		t.Fatalf("大字符串回包没压缩: %T", reply["value"])
	}
	if got := CodecDecode(wrapped); got != big {
		t.Fatalf("解压长度不对: %v", got)
	}

	reply = decodeReply(t, host.DispatchLine(
		`{"call_id":"3","controller_id":"missing","type":"call","prop":"x","args":[]}`))
	errObj := reply["error"].(map[string]any)
	if reply["ok"] != false || errObj["type"] != "AxonInvokeError" ||
		errObj["message"] != "unknown_controller: missing" {
		t.Fatalf("未知控制器回包不对: %#v", reply)
	}
}

func TestPythonCompatErrorText(t *testing.T) {
	host, err := NewHostWithCodec(false, &sampleController{})
	if err != nil {
		t.Fatal(err)
	}
	defer host.Close()
	reply := decodeReply(t, host.DispatchLineFor("main",
		`{"call_id":"1","web_name":"main","controller_id":"sampleController","type":"call","prop":"nope","args":[]}`))
	errObj := reply["error"].(map[string]any)
	if reply["ok"] != false || errObj["type"] != "RuntimeError" {
		t.Fatalf("兼容错误形状不对: %#v", reply)
	}
	want := "Property nope of Controller sampleController of Web main not found"
	if errObj["message"] != want {
		t.Fatalf("错误文案不对: %v", errObj["message"])
	}
	if tb, _ := errObj["traceback"].(string); !strings.Contains(tb, "RuntimeError: "+want) {
		t.Fatalf("traceback 不对: %v", errObj["traceback"])
	}
}
