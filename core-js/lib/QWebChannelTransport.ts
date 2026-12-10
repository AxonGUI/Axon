import promiseRetry from "promise-retry";
import { QWebChannel } from "qwebchannel/qwebchannel.js";
import type { IAxonTransport } from "./AxonTransport.ts";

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
    return promiseRetry(
      () =>
        new Promise<void>((resolve) => {
          new QWebChannel((window as any).qt.webChannelTransport, function (
            channel: any,
          ) {
            Object.assign(target, channel.objects);
            resolve();
          });
        }),
      { retries: 50, minTimeout: 10, maxTimeout: 10 },
    );
  }

  disconnect(): void {
    // QWebChannel 没有显式关闭方法；页面卸载即断开。
  }
}
