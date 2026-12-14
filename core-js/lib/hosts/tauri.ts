import type { IAxonTransport, SignalKind } from "../AxonTransport.ts";
import type { HostEnvData } from "../AxonHostEnv.ts";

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
export class TauriTransport implements IAxonTransport {
  readonly name = "tauri";

  private env: HostEnvData = {
    web_name: "MainView",
    host: "tauri",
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
    return !!((window as any).__TAURI__?.core?.invoke);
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
        const invoke = (window as any).__TAURI__?.core?.invoke;
        if (!invoke) return;
        Promise.resolve(invoke("axon_return", { raw: JSON.stringify(data) })).catch(
          () => {},
        );
      },
    };
  }

  send(payload: unknown): void {
    const invoke = (window as any).__TAURI__?.core?.invoke;
    if (!invoke) return;
    Promise.resolve(invoke("axon_handle", { raw: JSON.stringify(payload) })).catch(
      (err: unknown) => {
        if (typeof console !== "undefined" && console.warn) {
          console.warn("[axon] tauri 发送失败:", err);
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
