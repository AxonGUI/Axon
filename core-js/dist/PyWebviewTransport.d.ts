import { IAxonTransport, SignalKind } from './AxonTransport.js';
/**
 * pywebview 传输（Step 2，S4c-1）。
 *
 * 与 QWebChannel 的本质差别：没有 Qt 对象表、没有同步属性、调用返回 Promise。
 * 所以这里要做两件事：
 *
 * 1. **合成 `AxonEnv`**：`web_name`/`caps`/`codec()`/`ready()` 本来是 Python 侧
 *    的 QObject，pywebview 没有，前端自己补一个形状相同的普通对象。
 * 2. **把双向通道压成一条**：上行 `window.pywebview.api.axon_handle(json)`，
 *    下行由宿主 `evaluate_js('window.__axonSignal(kind, json)')` 推回来。
 *
 * MVP 先声明 `supports_codec: false`：宿主侧还没实现压缩/解压，声明 true 会让
 * 前端发压缩块、宿主当 JSON 解析直接炸。
 */
export declare class PyWebviewTransport implements IAxonTransport {
    readonly name = "pywebview";
    private listeners;
    private installed;
    available(): boolean;
    connect(target: Record<string, any>): Promise<void>;
    send(payload: unknown): void;
    onSignal(kind: SignalKind, cb: (data: any) => void): () => void;
    disconnect(): void;
    /** 安装宿主唯一的回推入口：`window.__axonSignal(kind, json)`。 */
    private install;
}
