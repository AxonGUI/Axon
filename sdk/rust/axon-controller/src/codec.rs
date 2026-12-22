//! 跨端大字符串压缩，规则与 `hosts/python/axon/AxonCodec.py` 逐条对齐：
//!
//! - 只压 `str`，长度 ≥ [`GZ_THRESHOLD`]，且压完（含 base64）比原串小 10% 以上；
//! - 压过的串换成 `{"__axon_gz": "<base64>"}`；
//! - 数据里本来就有 `__axon_gz` 键时包一层 `{"__axon_esc": ...}`；
//! - 解码是逆过程，认不出的形状原样返回。

use base64::engine::general_purpose::STANDARD as B64;
use base64::Engine;
use flate2::write::GzEncoder;
use flate2::Compression;
use serde_json::{Map, Value};
use std::io::Write;

pub const GZ_THRESHOLD: usize = 256 * 1024;
const MIN_RATIO: f64 = 0.9;
const GZ_KEY: &str = "__axon_gz";
const ESC_KEY: &str = "__axon_esc";

fn encode_str(value: &str) -> Value {
    if value.len() < GZ_THRESHOLD {
        return Value::String(value.to_string());
    }
    let mut encoder = GzEncoder::new(Vec::new(), Compression::fast());
    if encoder.write_all(value.as_bytes()).is_err() {
        return Value::String(value.to_string());
    }
    let Ok(bytes) = encoder.finish() else {
        return Value::String(value.to_string());
    };
    let packed = B64.encode(bytes);
    if (packed.len() as f64) < (value.len() as f64) * MIN_RATIO {
        let mut map = Map::new();
        map.insert(GZ_KEY.into(), Value::String(packed));
        return Value::Object(map);
    }
    Value::String(value.to_string())
}

pub fn encode(value: &Value) -> Value {
    match value {
        Value::String(text) => encode_str(text),
        Value::Object(map) => {
            if map.contains_key(GZ_KEY) {
                let mut wrapped = Map::new();
                wrapped.insert(ESC_KEY.into(), value.clone());
                return Value::Object(wrapped);
            }
            Value::Object(map.iter().map(|(k, v)| (k.clone(), encode(v))).collect())
        }
        Value::Array(items) => Value::Array(items.iter().map(encode).collect()),
        other => other.clone(),
    }
}

fn decode_str(map: &Map<String, Value>) -> Option<Value> {
    if map.len() != 1 {
        return None;
    }
    if let Some(Value::String(packed)) = map.get(GZ_KEY) {
        let Ok(bytes) = B64.decode(packed) else {
            return None;
        };
        let mut decoder = flate2::read::GzDecoder::new(bytes.as_slice());
        let mut text = String::new();
        use std::io::Read;
        if decoder.read_to_string(&mut text).is_err() {
            return None;
        }
        return Some(Value::String(text));
    }
    map.get(ESC_KEY).cloned()
}

pub fn decode(value: &Value) -> Value {
    match value {
        Value::Object(map) => {
            if let Some(decoded) = decode_str(map) {
                return decoded;
            }
            Value::Object(map.iter().map(|(k, v)| (k.clone(), decode(v))).collect())
        }
        Value::Array(items) => Value::Array(items.iter().map(decode).collect()),
        other => other.clone(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn big_string_roundtrip() {
        let text = "x".repeat(GZ_THRESHOLD + 1);
        let encoded = encode(&Value::String(text.clone()));
        assert!(encoded.get(GZ_KEY).is_some(), "大字符串应被压缩");
        assert_eq!(decode(&encoded), Value::String(text));
    }

    #[test]
    fn short_string_untouched() {
        let value = Value::String("hello".into());
        assert_eq!(encode(&value), value);
    }

    #[test]
    fn escape_key_roundtrip() {
        let mut map = Map::new();
        map.insert(GZ_KEY.into(), Value::String("user-data".into()));
        let value = Value::Object(map);
        let encoded = encode(&value);
        assert!(encoded.get(ESC_KEY).is_some(), "带 __axon_gz 的对象应转义");
        assert_eq!(decode(&encoded), value);
    }

    #[test]
    fn unknown_shape_untouched() {
        let mut map = Map::new();
        map.insert("a".into(), Value::from(1));
        map.insert(GZ_KEY.into(), Value::from(2));
        let value = Value::Object(map);
        assert_eq!(decode(&value), value);
    }
}
