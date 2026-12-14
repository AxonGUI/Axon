import { IAxonTransport, SignalKind } from '../AxonTransport.ts';
import { HostEnvData } from '../AxonHostEnv.ts';
/**
 * Tauri 2 传输（宿主 #1）。
 *
 * 形状与 pywebview 一致：上行 `invoke("axon_handle", {raw})`，下行由宿主
 * `eval("window.__axonSignal(kind, json)")` 推回。宿主环境由 Rust 侧在页面
 * setup 时注入 `window.__axonHostEnv`（web_name / caps / 压缩开关）。
 *
 * MVP 不声明压缩（`supports_codec=false`）：Rust 内核还没实现编解码，
 * 声明 true 会让前端发压缩块、宿主按 JSON 解析直接炸。
 */
export declare class TauriTransport implements IAxonTransport {
    readonly name = "tauri";
    private env;
    get envData(): HostEnvData;
    private listeners;
    private inbound;
    private installed;
    available(): boolean;
    connect(target: Record<string, any>): Promise<void>;
    send(payload: unknown): void;
    onInbound(cb: (data: any) => void): () => void;
    onSignal(kind: SignalKind, cb: (data: any) => void): () => void;
    disconnect(): void;
    private install;
}
