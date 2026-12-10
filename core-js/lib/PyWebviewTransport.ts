import type { IAxonTransport, SignalKind } from "./AxonTransport.ts";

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
export class PyWebviewTransport implements IAxonTransport {
  readonly name = "pywebview";

  private listeners = new Map<string, Set<(data: any) => void>>();
  private inbound: Array<(data: any) => void> = [];
  private installed = false;

  available(): boolean {
    if (typeof window === "undefined") return false;
    const pw = (window as any).pywebview;
    return !!(pw && pw.api);
  }

  async connect(target: Record<string, any>): Promise<void> {
    this.install();
    const hostCaps = ((window as any).__axonCaps as string[] | undefined) ?? [];
    const webName = ((window as any).__axonWebName as string | undefined) ?? "main";
    target.AxonEnv = {
      web_name: webName,
      supports_codec: false,
      supports_codec_ret: false,
      supports_protocol_version: 2,
      caps: hostCaps.slice(),
      codec(_enabled: boolean): void {
        // 宿主没实现压缩；调用是无害的
      },
      ready(): Promise<void> {
        return Promise.resolve();
      },
    };
    // AxonPYCall 是 Qt 通道对象（Python → JS 调用）。pywebview 暂时只做
    // JS → Python 方向，这里放一个空壳，让 AxonPYCallHandler.init() 能过；
    // 之后补 Python → JS 调用时，再把它接到 axon_handle 上的反向方法。
    const noop = { connect(): void {}, disconnect(): void {} };
    // 回包订阅走 transport.onSignal("reply")，这里只要让
    // AxonCall 的「通道存在」检查与 init() 的 connect/disconnect 能过。
    target.AxonJSCallHandler = {
      returnReceiverSignal: noop,
      returnReceiverBatchSignal: noop,
    };
    target.AxonPYCall = {
      onCallSignal: noop,
      hasControllerSignal: noop,
      returnReceiver(data: unknown): void {
        const api = (window as any).pywebview?.api;
        if (!api || typeof api.axon_return !== "function") return;
        Promise.resolve(api.axon_return(JSON.stringify(data))).catch(() => {});
      },
    };
  }

  send(payload: unknown): void {
    const api = (window as any).pywebview?.api;
    if (!api || typeof api.axon_handle !== "function") return;
    // pywebview 的 api 调用返回 Promise；结果从信号回来，这里只吞异常，
    // 不让它变成 unhandled rejection。
    Promise.resolve(api.axon_handle(JSON.stringify(payload))).catch((err: unknown) => {
      if (typeof console !== "undefined" && console.warn) {
        console.warn("[axon] pywebview 发送失败:", err);
      }
    });
  }

  /** Python → JS 调用入口：宿主 `evaluate_js` 调 `window.__axonInbound(json)`。 */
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

  /** 安装宿主唯一的回推入口：`window.__axonSignal(kind, json)`。 */
  private install(): void {
    if (this.installed) return;
    this.installed = true;
    (window as any).__axonInbound = (json: string): void => {
      let data: any;
      try {
        data = JSON.parse(json);
      } catch {
        return;
      }
      (window as any).__axonInboundCalls =
        ((window as any).__axonInboundCalls || 0) + 1;
      try {
        for (const cb of this.inbound) cb(data);
      } catch (error) {
        (window as any).__axonInboundError = String(error);
      }
    };
    (window as any).__axonSignal = (kind: string, json: string): void => {
      let data: any;
      try {
        data = JSON.parse(json);
      } catch {
        return;
      }
      this.listeners.get(kind)?.forEach((cb) => cb(data));
    };
  }
}
