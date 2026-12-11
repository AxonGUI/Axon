import { HostEnvData } from './AxonHostEnv.js';
export type SignalKind = "reply" | "replyBatch" | "event" | "pycall";
export interface IAxonTransport {
    /** 传输名，用于状态与排错。 */
    readonly name: string;
    /**
     * 宿主环境（能力/协议版本/压缩开关）。传输只声明数据，
     * 由 `AxonChannel` 物化成 `AxonChannels.AxonEnv`（Qt 侧由 QWebChannel 注入真实 QObject，
     * 不提供本字段）。
     */
    readonly envData?: HostEnvData;
    /** 当前页面里是否存在宿主注入的传输对象（普通浏览器里没有）。 */
    available(): boolean;
    /** 建立通道；成功后把宿主对象写入 `target`。失败时 reject。 */
    connect(target: Record<string, any>): Promise<void>;
    /** 页面卸载 / 通道断开；只改状态，不抛错。 */
    disconnect(): void;
    /**
     * 发一条上行消息（调用/属性读写）。**不返回结果**——结果从 `onSignal` 回来。
     *
     * QWebChannel 同步返回一个布尔；pywebview 返回 Promise。调用方两者都不 await，
     * 所以签名是 `void`，实现里该吞的 Promise 自己吞（不许让它变成 unhandled rejection）。
     */
    send(payload: unknown): void;
    /**
     * 订阅下行消息。`kind` 对应宿主侧的信号名：
     *
     * - `reply`：一条调用结果 `[call_id, "resolve"|"reject", data]`
     * - `replyBatch`：一批结果
     * - `event`：宿主派发的 Axon 事件
     * - `pycall`：Python 调 JS 的注册/生命周期信号
     *
     * 返回解除订阅的函数。
     */
    onSignal(kind: SignalKind, cb: (data: any) => void): () => void;
}
