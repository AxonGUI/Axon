import { IAxonTransport, SignalKind } from '../AxonTransport.ts';
import { HostEnvData } from '../AxonHostEnv.ts';
/**
 * pywebview 传输（Step 2，S4c-1）。
 *
 * 与 QWebChannel 的本质差别：没有 Qt 对象表、没有同步属性、调用返回 Promise。
 * 所以这里要做两件事：
 *
 * 1. **宿主环境是数据**：`envData` 只声明能力/协议版本/压缩开关，
 *    `AxonChannel` 负责物化；不再手搓一个「和 Qt QObject 同形」的对象。
 * 2. **把双向通道压成一条**：上行 `window.pywebview.api.axon_handle(json)`，
 *    下行由宿主 `evaluate_js('window.__axonSignal(kind, json)')` 推回来。
 *
 * 压缩已接通：Python 侧 `AxonBridge` 用 `AxonCodec` 解入站参数、压出站结果，
 * 因此声明 `supports_codec`/`supports_codec_ret`。
 */
export declare class PyWebviewTransport implements IAxonTransport {
    readonly name = "pywebview";
    /**
     * 宿主环境是数据，不是对象：能力/协议版本/压缩开关由这里声明，
     * `AxonChannel` 统一物化（不再手搓 Qt 同形对象）。
     */
    private env;
    get envData(): HostEnvData;
    private listeners;
    private inbound;
    private installed;
    available(): boolean;
    connect(target: Record<string, any>): Promise<void>;
    send(payload: unknown): void;
    /** Python → JS 调用入口：宿主 `evaluate_js` 调 `window.__axonInbound(json)`。 */
    onInbound(cb: (data: any) => void): () => void;
    onSignal(kind: SignalKind, cb: (data: any) => void): () => void;
    disconnect(): void;
    /** 安装宿主唯一的回推入口：`window.__axonSignal(kind, json)`。 */
    private install;
}
