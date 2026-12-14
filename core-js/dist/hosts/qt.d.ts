import { IAxonTransport, SignalKind } from '../AxonTransport.ts';
/**
 * QWebChannel 传输：PySide6 / Qt C++ 宿主。
 *
 * 同步对象桥是 Qt 独有的能力（调用直接返回，不包 Promise），也是当前默认宿主。
 * 页面里没有 `window.qt`（普通浏览器、pywebview、Tauri）时 `available()` 为 false。
 */
export declare class QWebChannelTransport implements IAxonTransport {
    readonly name = "qwebchannel";
    available(): boolean;
    connect(target: Record<string, any>): Promise<void>;
    disconnect(): void;
    /** QWebChannel 的调用入口是 Python 对象的 Slot（同步返回布尔，结果走信号）。 */
    send(payload: unknown): void;
    onSignal(kind: SignalKind, cb: (data: any) => void): () => void;
    private target?;
}
