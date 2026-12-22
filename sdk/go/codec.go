package axon

import (
	"bytes"
	"compress/gzip"
	"encoding/base64"
	"io"
)

// 跨端大字符串压缩，规则与 hosts/python/axon/AxonCodec.py 逐条对齐：
//
//   - 只压 str，长度 >= GZThreshold，且压完（含 base64）比原串小 10% 以上；
//   - 压过的串换成 {"__axon_gz": "<base64>"}；
//   - 数据里本来就有 __axon_gz 键时包一层 {"__axon_esc": ...}；
//   - 解码是逆过程，认不出的形状原样返回。

const (
	// GZThreshold 是压缩门槛：短于它的字符串原样传。
	GZThreshold = 256 * 1024
	gzKey       = "__axon_gz"
	escKey      = "__axon_esc"
	minRatio    = 0.9
)

// CodecEncode 返回 value 的压缩版 JSON 树（string → 包装对象），不改入参。
func CodecEncode(value any) any {
	switch v := value.(type) {
	case string:
		return encodeString(v)
	case []any:
		out := make([]any, len(v))
		for i, item := range v {
			out[i] = CodecEncode(item)
		}
		return out
	case map[string]any:
		if _, exists := v[gzKey]; exists {
			return map[string]any{escKey: value}
		}
		out := make(map[string]any, len(v))
		for k, item := range v {
			out[k] = CodecEncode(item)
		}
		return out
	default:
		return value
	}
}

func encodeString(text string) any {
	if len(text) < GZThreshold {
		return text
	}
	var buffer bytes.Buffer
	writer, err := gzip.NewWriterLevel(&buffer, gzip.BestSpeed)
	if err != nil {
		return text
	}
	if _, err := writer.Write([]byte(text)); err != nil {
		return text
	}
	if err := writer.Close(); err != nil {
		return text
	}
	packed := base64.StdEncoding.EncodeToString(buffer.Bytes())
	if float64(len(packed)) < float64(len(text))*minRatio {
		return map[string]any{gzKey: packed}
	}
	return text
}

// CodecDecode 还原 CodecEncode 的输出；认不出的形状原样返回。
func CodecDecode(value any) any {
	switch v := value.(type) {
	case []any:
		out := make([]any, len(v))
		for i, item := range v {
			out[i] = CodecDecode(item)
		}
		return out
	case map[string]any:
		if decoded, ok := decodeStringMap(v); ok {
			return decoded
		}
		out := make(map[string]any, len(v))
		for k, item := range v {
			out[k] = CodecDecode(item)
		}
		return out
	default:
		return value
	}
}

func decodeStringMap(m map[string]any) (any, bool) {
	if len(m) != 1 {
		return nil, false
	}
	if packed, ok := m[gzKey].(string); ok {
		bytesValue, err := base64.StdEncoding.DecodeString(packed)
		if err != nil {
			return nil, false
		}
		reader, err := gzip.NewReader(bytes.NewReader(bytesValue))
		if err != nil {
			return nil, false
		}
		defer reader.Close()
		var buffer bytes.Buffer
		if _, err := io.Copy(&buffer, reader); err != nil {
			return nil, false
		}
		return buffer.String(), true
	}
	if escaped, exists := m[escKey]; exists {
		return escaped, true
	}
	return nil, false
}
