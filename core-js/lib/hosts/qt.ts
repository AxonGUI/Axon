import promiseRetry from "promise-retry";
import { QWebChannel } from "qwebchannel/qwebchannel.js";
import type { IAxonTransport, SignalKind } from "../AxonTransport.ts";

/**
 * QWebChannel 传输：PySide6 / Qt C++ 宿主。
 *
 * 同步对象桥是 Qt 独有的能力（调用直接返回，不包 Promise），也是当前默认宿主。
 * 页面里没有 `window.qt`（普通浏览器、pywebview、Tauri）时 `available()` 为 false。
 */
export class QWebChannelTransport implements IAxonTransport {
  readonly name = "qwebchannel";

  available(): boolean {
    return typeof window !== "undefined" && !!(window as any).qt;
  }

  connect(target: Record<string, any>): Promise<void> {
    const self = this;
    return promiseRetry(
      () =>
        new Promise<void>((resolve) => {
          new QWebChannel((window as any).qt.webChannelTransport, function (
            channel: any,
          ) {
            Object.assign(target, channel.objects);
            self.target = target;
            resolve();
          });
        }),
      { retries: 50, minTimeout: 10, maxTimeout: 10 },
    );
  }

  disconnect(): void {
    // QWebChannel 没有显式关闭方法；页面卸载即断开。
  }

  /** QWebChannel 的调用入口是 Python 对象的 Slot（同步返回布尔，结果走信号）。 */
  send(payload: unknown): void {
    const handler = this.target?.AxonJSCallHandler;
    handler?.onCall(payload as never);
  }

  onSignal(kind: SignalKind, cb: (data: any) => void): () => void {
    const handler = this.target?.AxonJSCallHandler;
    const signal =
      kind === "reply"
        ? handler?.returnReceiverSignal
        : kind === "replyBatch"
          ? handler?.returnReceiverBatchSignal
          : undefined;
    if (!signal?.connect) return () => {};
    signal.connect(cb);
    return () => {
      try {
        signal.disconnect(cb);
      } catch {
        // 已断开/不支持断开，忽略
      }
    };
  }

  private target?: Record<string, any>;
}
