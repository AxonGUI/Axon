import { IAxonTransport, SignalKind } from '../AxonTransport.ts';
import { HostEnvData } from '../AxonHostEnv.ts';
/**
 * MyGo 传输（Go 宿主）。
 *
 * 上行：`window.mygo.call("Axon.Handle", rawJSON)`（由 MyGo 的 Go 绑定路由到宿主
 * 的 Handle）。下行由宿主 `Page.Eval("window.__axonSignal(kind, json)")` 推回，
 * 与 Tauri / pywebview 同形。宿主在页面加载完成时注入 `window.__axonHostEnv`
 * （web_name / caps / 压缩开关）。
 */
export declare class MyGoTransport implements IAxonTransport {
    readonly name = "mygo";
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
