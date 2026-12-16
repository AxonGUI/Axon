import type { IAxonTransport, SignalKind } from "../AxonTransport.ts";
import type { HostEnvData } from "../AxonHostEnv.ts";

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
export class PyWebviewTransport implements IAxonTransport {
  readonly name = "pywebview";

  /**
   * 宿主环境是数据，不是对象：能力/协议版本/压缩开关由这里声明，
   * `AxonChannel` 统一物化（不再手搓 Qt 同形对象）。
   */
  private env: HostEnvData = {
    web_name: ((window as any).__axonWebName as string | undefined) ?? "main",
    host: "pywebview",
    protocol_version: 2,
    caps: ((window as any).__axonCaps as string[] | undefined) ?? [],
    supports_codec: true,
    supports_codec_ret: true,
  };

  get envData(): HostEnvData {
    return this.env;
  }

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
    // 宿主环境（caps / 协议版本）只能从后端问；失败就退回上面的静态默认值。
    const api = (window as any).pywebview?.api;
    if (api && typeof api.axon_env === "function") {
      try {
        const env = await api.axon_env();
        if (env && typeof env === "object") this.env = { ...this.env, ...env };
      } catch {
        /* 保持默认值 */
      }
    }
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
    // 「同 tick 合并」的载荷在这里拆回单条：pywebview 的 api 一次只接一条，
    // 回包走 `reply` 信号，前端按 call_id 各自 settle，不需要批回包的形状。
    if (payload && typeof payload === "object" && Array.isArray((payload as any).batch)) {
      for (const item of (payload as any).batch) this.send(item);
      return;
    }
    // pywebview 的 api 调用返回 Promise；结果从信号回来，这里只吞异常，
    // 不让它变成 unhandled rejection。
    // 回包 settle 的次数记在 `window.__axonHandleReplies`：Python 侧关窗时要等
    // 这一次 api 回包（pywebview 自己还会 evaluate_js 送回来）走完再 destroy，
    // 否则主循环先退出、回包的 evaluate_js 永远等不到回调（见 host._close_window）。
    const bump = (): void => {
      const w = window as any;
      w.__axonHandleReplies = (w.__axonHandleReplies || 0) + 1;
    };
    Promise.resolve(api.axon_handle(JSON.stringify(payload))).then(bump, (err: unknown) => {
      bump();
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
