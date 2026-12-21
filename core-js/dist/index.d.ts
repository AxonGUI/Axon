import { IAxonChannelStatus } from './AxonChannel.js';
export type * from './Axon.js';
export type { AxonControllers, AxonFacade } from './Axon.js';
export { Axon } from './Axon.js';
export { AxonCross } from './AxonCross.js';
export type { AxonCrossBroadcastOptions, AxonCrossCallOptions, AxonCrossResult, } from './AxonCross.js';
export { AxonChannels, AxonChannelStatus, getTransport, initChannels, isAxonConnected, markChannelDisconnected, setTransport, } from './AxonChannel.js';
export type { IAxonChannelStatus } from './AxonChannel.js';
export type * from './AxonEvent.js';
export { AxonEvent } from './AxonEvent.js';
export type * from './AxonEventQt.js';
export type * from './AxonJSCall.js';
export { AxonCall } from './AxonJSCall.js';
export { AxonChannelLostError, AxonError, AxonNotConnectedError, AxonRemoteError, AxonTimeoutError, } from './AxonError.js';
export { AxonController } from './AxonPYCallHandler.js';
export { AxonStore } from './AxonStore.js';
export { PyWebviewTransport } from './hosts/pywebview.js';
export { Pyside6Transport } from './hosts/pyside6.js';
/** AxonInit 的返回值 —— 前端据此决定"交互模式"还是"纯文档模式"。 */
/** 当前页面跑在哪种形态里：`app` = 有 Python 后端，`web` = 纯网页。 */
export type AxonMode = "app" | "web";
export interface IAxonInitResult {
    /**
     * 一句话判断形态：`mode === "app"` 就是能用后端，`"web"` 就是纯网页。
     *
     * 它就是 `ready ? "app" : "web"` 的糖——想区分「通道通了但对象没齐」
     * 这种中间态，再看 `connected` / `reason`。
     */
    mode: AxonMode;
    /** 通道是否连通 */
    connected: boolean;
    /** 全链路（通道 + 双向调用 + store）是否就绪 */
    ready: boolean;
    /** 连接失败原因 */
    reason?: IAxonChannelStatus["reason"];
    /** 后端对象名 */
    objects: string[];
    error?: string;
}
/**
 * 初始化 Axon JS 侧。
 *
 * 返回状态而不是抛错: 普通浏览器里调用会得到 `{connected:false, ready:false}`,
 * 页面可以据此退化成纯静态说明书。
 */
export declare function AxonInit(): Promise<IAxonInitResult>;
/** 同步查询是否已就绪。 */
export declare function isAxonReady(): boolean;
export { TauriTransport } from './hosts/tauri.js';
export { MyGoTransport } from './hosts/mygo.js';
