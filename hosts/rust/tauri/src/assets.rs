//! 资产注册表：`axon://asset/<token>/<name>`，与 Python 侧 `AxonAsset` 对齐。
//!
//! 内存字节 / 磁盘文件两类；文件在请求到达时才读。这里不做 TTL/预算回收——
//! 验证台只关心「能不能取到、Range 对不对、释放后是不是 404」。

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Mutex;

pub struct Asset {
    pub name: String,
    pub mime: String,
    pub data: Option<Vec<u8>>,
    pub path: Option<PathBuf>,
}

static ASSETS: Mutex<Option<HashMap<String, Asset>>> = Mutex::new(None);

fn with<R>(f: impl FnOnce(&mut HashMap<String, Asset>) -> R) -> R {
    let mut guard = ASSETS.lock().unwrap();
    let map = guard.get_or_insert_with(HashMap::new);
    f(map)
}

fn mime_of(name: &str) -> String {
    match name.rsplit('.').next().unwrap_or("") {
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "svg" => "image/svg+xml",
        "txt" => "text/plain; charset=utf-8",
        "html" => "text/html; charset=utf-8",
        "js" => "text/javascript; charset=utf-8",
        "json" => "application/json",
        _ => "application/octet-stream",
    }
    .to_string()
}

/// 资产 URL 前缀：Windows 上自定义协议映射成 `http://<scheme>.localhost`，其余平台是 `scheme://`。
fn asset_base() -> &'static str {
    #[cfg(windows)]
    {
        "http://axon.localhost/asset"
    }
    #[cfg(not(windows))]
    {
        "axon://asset"
    }
}

pub fn from_bytes(data: Vec<u8>, name: &str) -> String {
    let token = uuid::Uuid::new_v4().simple().to_string();
    let asset = Asset {
        name: name.to_string(),
        mime: mime_of(name),
        data: Some(data),
        path: None,
    };
    with(|map| map.insert(token.clone(), asset));
    format!("{}/{token}/{name}", asset_base())
}

pub fn from_file(path: PathBuf) -> String {
    let name = path
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| "file".into());
    let token = uuid::Uuid::new_v4().simple().to_string();
    let asset = Asset {
        name: name.clone(),
        mime: mime_of(&name),
        data: None,
        path: Some(path),
    };
    with(|map| map.insert(token.clone(), asset));
    format!("{}/{token}/{name}", asset_base())
}

pub fn token_from_url(url: &str) -> Option<String> {
    // Windows 上 `http://axon.localhost/asset/...` 会被 wry 的协议适配还原成
    // `axon://localhost/asset/...` 再交给协议处理函数（wry custom_protocol_workaround::revert_uri_work_around），
    // 所以两种写法都要认；只认前者会让 Windows 上所有资产请求都 404。
    let rest = url
        .strip_prefix("axon://asset/")
        .or_else(|| url.strip_prefix("axon://localhost/asset/"))
        .or_else(|| url.strip_prefix("http://axon.localhost/asset/"))
        .or_else(|| url.strip_prefix("https://axon.localhost/asset/"))?;
    let token = rest.split(['/', '?', '#']).next()?;
    if token.is_empty() {
        None
    } else {
        Some(token.to_string())
    }
}

pub fn release(url: &str) -> bool {
    let Some(token) = token_from_url(url) else {
        return false;
    };
    with(|map| map.remove(&token).is_some())
}

pub fn count() -> usize {
    with(|map| map.len())
}

fn parse_range(header: &str, size: u64) -> Option<Result<(u64, u64), ()>> {
    if size == 0 {
        return None;
    }
    let text = header.trim();
    if !text.to_ascii_lowercase().starts_with("bytes=") {
        return None;
    }
    let spec = text[6..].replace(' ', "");
    if spec.contains(',') {
        return None;
    }
    let (first, last) = spec.split_once('-')?;
    if first.is_empty() {
        let suffix: u64 = last.parse().ok()?;
        if suffix == 0 {
            return Some(Err(()));
        }
        let start = size.saturating_sub(suffix);
        return Some(Ok((start, size - start)));
    }
    let start: u64 = first.parse().ok()?;
    if start >= size {
        return Some(Err(()));
    }
    if last.is_empty() {
        return Some(Ok((start, size - start)));
    }
    let end: u64 = last.parse().ok()?;
    if end < start {
        return None;
    }
    let end = end.min(size - 1);
    Some(Ok((start, end - start + 1)))
}

/// 取资产。返回 (状态码, 附加头, 响应体)。
pub type AssetResponse = (u16, Vec<(String, String)>, Vec<u8>);

pub fn serve(url: &str, range_header: Option<&str>) -> Option<AssetResponse> {
    let token = token_from_url(url)?;
    let asset = with(|map| {
        map.get(&token).map(|a| {
            let bytes = match &a.data {
                Some(d) => Some(d.clone()),
                None => a.path.as_ref().and_then(|p| std::fs::read(p).ok()),
            };
            (a.mime.clone(), bytes)
        })
    })?;
    let (mime, bytes) = asset;
    let Some(bytes) = bytes else {
        return Some((404, Vec::new(), b"not found".to_vec()));
    };
    let mut headers = vec![
        ("content-type".to_string(), mime),
        ("access-control-allow-origin".to_string(), "*".to_string()),
        ("cache-control".to_string(), "no-store".to_string()),
        ("accept-ranges".to_string(), "bytes".to_string()),
    ];
    let size = bytes.len() as u64;
    if let Some(range) = range_header.and_then(|h| parse_range(h, size)) {
        match range {
            Err(()) => {
                headers.push(("content-range".to_string(), format!("bytes */{size}")));
                return Some((416, headers, Vec::new()));
            }
            Ok((start, len)) => {
                let end = start + len - 1;
                headers.push((
                    "content-range".to_string(),
                    format!("bytes {start}-{end}/{size}"),
                ));
                headers.push(("content-length".to_string(), len.to_string()));
                let slice = bytes[start as usize..(start + len) as usize].to_vec();
                return Some((206, headers, slice));
            }
        }
    }
    headers.push(("content-length".to_string(), size.to_string()));
    Some((200, headers, bytes))
}

/// 32x16 的纯色 PNG（与 Python 测试的 `_tiny_png` 同尺寸/同色）。
pub const TINY_PNG_B64: &str = "iVBORw0KGgoAAAANSUhEUgAAACAAAAAQCAIAAAD4YuoOAAAAHUlEQVR4nGMwCdxEU8QwasGoBaMWjFowasFQsAAA6HRuH7IAL9sAAAAASUVORK5CYII=";

#[cfg(test)]
mod tests {
    use super::*;

    /// Windows 上 wry 把 `http://axon.localhost/asset/x` 还原成 `axon://localhost/asset/x`
    /// 再交给协议处理函数——这一形态也必须认出 token。
    #[test]
    fn token_from_url_accepts_windows_reverted_form() {
        for url in [
            "axon://asset/abc123/blob.bin",
            "axon://localhost/asset/abc123/blob.bin",
            "http://axon.localhost/asset/abc123/blob.bin",
            "https://axon.localhost/asset/abc123/blob.bin",
        ] {
            assert_eq!(token_from_url(url).as_deref(), Some("abc123"), "{url}");
        }
    }

    #[test]
    fn serve_reads_bytes_after_windows_revert() {
        let url = from_bytes(vec![1, 2, 3, 4], "blob.bin");
        let token = token_from_url(&url).expect("登记的 URL 能解析");
        let reverted = format!("axon://localhost/asset/{token}/blob.bin");
        let (status, headers, body) = serve(&reverted, None).expect("命中资产");
        assert_eq!(status, 200);
        assert_eq!(body, vec![1, 2, 3, 4]);
        assert!(headers
            .iter()
            .any(|(k, v)| k == "content-length" && v == "4"));
        assert!(release(&reverted));
        assert!(serve(&reverted, None).is_none());
    }
}
