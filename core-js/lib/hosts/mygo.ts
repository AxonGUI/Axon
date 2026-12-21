import type { IAxonTransport, SignalKind } from "../AxonTransport.ts";
import type { HostEnvData } from "../AxonHostEnv.ts";

/**
 * MyGo 传输（Go 宿主）。
 *
 * 上行：`window.mygo.call("Axon.Handle", rawJSON)`（由 MyGo 的 Go 绑定路由到宿主
 * 的 Handle）。下行由宿主 `Page.Eval("window.__axonSignal(kind, json)")` 推回，
 * 与 Tauri / pywebview 同形。宿主在页面加载完成时注入 `window.__axonHostEnv`
 * （web_name / caps / 压缩开关）。
 */
export class MyGoTransport implements IAxonTransport {
  readonly name = "mygo";

  private env: HostEnvData = {
    web_name: "MainView",
    host: "mygo",
    protocol_version: 2,
    caps: [],
    supports_codec: false,
    supports_codec_ret: false,
  };

  get envData(): HostEnvData {
    const injected = (window as any).__axonHostEnv as Partial<HostEnvData> | undefined;
    return injected ? { ...this.env, ...injected } : this.env;
  }

  private listeners = new Map<string, Set<(data: any) => void>>();
  private inbound: Array<(data: any) => void> = [];
  private installed = false;

  available(): boolean {
    if (typeof window === "undefined") return false;
    return typeof (window as any).mygo?.call === "function";
  }

  async connect(target: Record<string, any>): Promise<void> {
    this.install();
    const noop = { connect(): void {}, disconnect(): void {} };
    target.AxonJSCallHandler = {
      returnReceiverSignal: noop,
      returnReceiverBatchSignal: noop,
    };
    target.AxonPYCall = {
      onCallSignal: noop,
      hasControllerSignal: noop,
      returnReceiver(data: unknown): void {
        if (typeof (window as any).mygo?.call !== "function") return;
        Promise.resolve(
          (window as any).mygo.call("Axon.Handle", JSON.stringify(data)),
        ).catch(() => {});
      },
    };
  }

  send(payload: unknown): void {
    const call = (window as any).mygo?.call;
    if (typeof call !== "function") return;
    Promise.resolve(call("Axon.Handle", JSON.stringify(payload))).catch(
      (err: unknown) => {
        if (typeof console !== "undefined" && console.warn) {
          console.warn("[axon] mygo 发送失败:", err);
        }
      },
    );
  }

  onInbound(cb: (data: any) => void): () => void {
    this.install();
    this.inbound.push(cb);
    return () => {
      this.inbound = this.inbound.filter((fn) => fn !== cb);
    };
  }

  onSignal(kind: SignalKind, cb: (data: any) => void): () => void {
    this.install();
    let set = this.listeners.get(kind);
    if (!set) {
      set = new Set();
      this.listeners.set(kind, set);
    }
    set.add(cb);
    return () => {
      set!.delete(cb);
    };
  }

  disconnect(): void {
    this.listeners.clear();
  }

  private install(): void {
    if (this.installed) return;
    this.installed = true;
    (window as any).__axonInbound = (json: string): void => {
      try {
        const data = JSON.parse(json);
        (window as any).__axonInboundCalls =
          ((window as any).__axonInboundCalls || 0) + 1;
        for (const cb of this.inbound) cb(data);
      } catch {
        /* 忽略坏包 */
      }
    };
    (window as any).__axonSignal = (kind: string, json: string): void => {
      let data: any;
      try {
        data = JSON.parse(json);
      } catch {
        return;
      }
      try {
        for (const cb of this.listeners.get(kind) ?? []) cb(data);
      } catch (error) {
        (window as any).__axonSignalError = String(error);
      }
    };
  }
}
