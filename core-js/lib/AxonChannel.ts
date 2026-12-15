import type { IAxonTransport } from "./AxonTransport.ts";
import { Pyside6Transport } from "./hosts/pyside6.ts";
import { WebName } from "./types";
import { setHostCaps } from "./AxonCaps.ts";
import { createHostEnv } from "./AxonHostEnv.ts";

export interface IAxonChannels {
  AxonEnv: {
    web_name: WebName;
  };
}

export const AxonChannels = {} as IAxonChannels;

/** 通道连接的当前状态 —— 供「检测到 Python 后台」这类双模式页面判断。 */
export interface IAxonChannelStatus {
  /** 是否真的连上了 QWebChannel */
  connected: boolean;
  /** 失败原因: 没有 qt 传输对象 / 重试耗尽 / 页面卸载（连上过，后来断了） */
  reason?: "no-qt-transport" | "retry-exhausted" | "page-unloaded";
  /** 后端注册的对象名, 例如 ["AxonEnv", "AxonJSCallHandler", "AxonPYCall"] */
  objects: string[];
  error?: string;
}

export let AxonChannelStatus: IAxonChannelStatus = {
  connected: false,
  objects: [],
};

let initPromise: Promise<IAxonChannelStatus> | undefined;

// 当前宿主传输。第一个实现是 QWebChannel；后续宿主在 AxonInit 前注入。
let transport: IAxonTransport = new Pyside6Transport();

/** 替换宿主传输（供后续宿主/测试使用；必须在第一次 initChannels 之前调用）。 */
export function setTransport(next: IAxonTransport): void {
  transport = next;
  initPromise = undefined;
}

export function getTransport(): IAxonTransport {
  return transport;
}

/**
 * 初始化 QWebChannel。
 *
 * 与旧版不同: 失败不再抛异常, 而是返回状态对象。这样同一份前端代码可以
 * 既跑在 AxonGUI 里（有 window.qt.webChannelTransport）, 也跑在普通浏览器里
 * （当作纯静态文档）。
 */
export function initChannels(): Promise<IAxonChannelStatus> {
  if (initPromise) return initPromise;
  initPromise = (async (): Promise<IAxonChannelStatus> => {
    if (!transport.available()) {
      AxonChannelStatus = {
        connected: false,
        reason: "no-qt-transport",
        objects: [],
      };
      return AxonChannelStatus;
    }
    try {
      await transport.connect(AxonChannels as Record<string, any>);
      if (transport.envData) {
        (AxonChannels as any).AxonEnv = createHostEnv(transport.envData, (prop, args) => {
        // 握手走同一条上行通道：宿主按 call_id 回一条 resolve 即可。
        transport.send({
          call_id: `env-${Date.now()}-${Math.random().toString(36).slice(2)}`,
          controller_id: "AxonEnv",
          type: "call",
          prop,
          args,
          kwargs: {},
        });
      });
      }
      // 宿主能力：老后端没有 caps 属性（读到 undefined），缓存成空数组。
      setHostCaps((AxonChannels as any).AxonEnv?.caps);
      AxonChannelStatus = {
        connected: true,
        objects: Object.keys(AxonChannels),
      };
    } catch (err: any) {
      AxonChannelStatus = {
        connected: false,
        reason: "retry-exhausted",
        objects: [],
        error: err?.message || String(err),
      };
      console.error(
        `[AxonChannel] ${transport.name} 初始化彻底失败。 - 重试次数: 50 - 错误信息: ${AxonChannelStatus.error}`,
      );
    }
    return AxonChannelStatus;
  })();
  return initPromise;
}

/**
 * 通道中途断开（页面即将卸载）：把状态改回「未连接」。
 *
 * 页面卸载是正常生命周期的一部分，但**在飞的调用**不会再有回包，
 * 所以状态也必须跟着变——否则 UI 仍以为后端在线，继续发永远等不到的调用。
 */
export function markChannelDisconnected(reason: "page-unloaded"): void {
  transport.disconnect();
  AxonChannelStatus = { connected: false, reason, objects: [] };
}

/** 是否已连上 Python 后台（同步查询, 需在 initChannels/AxonInit 之后调用）。 */
export function isAxonConnected(): boolean {
  return AxonChannelStatus.connected;
}
