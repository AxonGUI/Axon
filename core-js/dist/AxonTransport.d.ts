/**
 * 宿主传输契约（Step 0 形态）。
 *
 * 现在只抽象「宿主把对象表暴露给前端」这一层：QWebChannel 把 Python 侧对象
 * 以 Qt 信号/槽的形式放进 `channel.objects`，`AxonChannels` 就是这张表。
 *
 * 为什么先不把 `call`/`onSignal` 收进来：目前只有 QWebChannel 一个实现，
 * 在没有第二个实现之前先发明抽象，多半会在接 pywebview/Tauri 时推翻重写。
 * 等 Step 2 真正接入 Promise 型传输时，再把调用与信号通道收进本接口。
 */
export interface IAxonTransport {
    /** 传输名，用于状态与排错。 */
    readonly name: string;
    /** 当前页面里是否存在宿主注入的传输对象（普通浏览器里没有）。 */
    available(): boolean;
    /** 建立通道；成功后把宿主对象写入 `target`。失败时 reject。 */
    connect(target: Record<string, any>): Promise<void>;
    /** 页面卸载 / 通道断开；只改状态，不抛错。 */
    disconnect(): void;
}
