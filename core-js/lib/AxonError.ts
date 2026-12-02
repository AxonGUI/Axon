/**
 * Axon 的错误基类：两端抛出来的错误都从这里派生，`instanceof` 才可用。
 *
 * 之前有几处直接 `reject("字符串")`，`catch (e) { e.message }` 会得到 undefined。
 */
export class AxonError extends Error {
  /** 稳定的机器可读错误码，便于在 catch 里分流而不是匹配文案。 */
  readonly code: string;

  constructor(message: string, options: { code?: string; name?: string; cause?: unknown } = {}) {
    super(message);
    // 打包后类名会被压缩，所以名字显式传进来，不靠 new.target.name
    this.name = options.name ?? "AxonError";
    this.code = options.code ?? "AXON";
    if (options.cause !== undefined) (this as { cause?: unknown }).cause = options.cause;
  }
}

/** 等不到 Python 回包（`timeout` 到期）。 */
export class AxonTimeoutError extends AxonError {
  constructor(message = "Python 没有在给定时间内返回") {
    super(message, { code: "TIMEOUT", name: "AxonTimeoutError" });
  }
}

/** 通道还没连上就发起了调用。 */
export class AxonNotConnectedError extends AxonError {
  constructor(message = "Axon 通道还没有连上，先 await AxonInit()") {
    super(message, { code: "NOT_CONNECTED", name: "AxonNotConnectedError" });
  }
}

/** 通道**中途**断开：页面卸载、渲染进程退出。
 *
 * 和 `AxonNotConnectedError` 的区别是「有没有连上过」：那个是调用根本发不出去，
 * 这个是调用已经发出去了、回包永远不会来。以前这种 Promise 永远悬着。
 */
export class AxonChannelLostError extends AxonError {
  constructor(message = "Axon 通道已断开（页面卸载或渲染进程退出），未完成的调用已中止") {
    super(message, { code: "CHANNEL_LOST", name: "AxonChannelLostError" });
  }
}

/** Python 侧抛出的异常，被转成 JS 错误。
 *
 * Python 送过来的是「一行摘要 + 换行 + 完整 traceback」：`message` 只留首行
 * （`e.message` 在日志里能直接读），完整 traceback 放在 `detail`。
 */
export class AxonRemoteError extends AxonError {
  /** Python 侧的完整 traceback（`message` 里只有一行摘要）。 */
  readonly detail: string;

  constructor(payload: string, cause?: unknown) {
    const [head, ...rest] = String(payload).split("\n");
    super(head || "远程调用失败", { code: "REMOTE", name: "AxonRemoteError", cause });
    this.detail = rest.join("\n").trim();
  }
}
