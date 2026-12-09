# 进程外控制器协议 v2（兼容 v1）

前端（Web 页面）不需要知道控制器跑在哪个进程、用哪种语言写。宿主（Python）
把外部进程注册成一个普通控制器后，`Axon.<控制器 id>` 与 Python 控制器完全同语义：
方法、属性读写、异常、事件、窗口绑定都不变。

本文件是**唯一**的线格式定义。语言绑定只允许实现它，不允许各自加方言；
兼容性由 `core-js/sdk/node/conformance.mjs`（各语言共用）与
`core-py/tests/run_web_tests.py` 的 `remote/*` 断言把关。

> 文件名沿用 `controller-v1.md` 是为了不打断既有链接；内容以 v2 为准。

## 传输与分帧

* 宿主与控制器之间用 **stdio**：控制器从 stdin 读请求、往 stdout 写响应。
* 一行一个 UTF-8 JSON 对象，`\n` 结尾（JSON 字符串内的换行会被转义，不会破坏分帧）。
* **stdout 只走协议**；日志、进度输出到 stderr（宿主原样转发到自己的 stderr）。
* 宿主与控制器是父子进程：宿主退出时关闭 stdin，控制器读到 EOF 即退出。

## 握手

控制器启动后**必须先**发一行 hello，宿主收到前不会转发任何调用。

v2（当前）：

```json
{"op":"hello","protocol":2,"controllers":{
  "Echo":{"methods":["add","echo"],"props":["total"]},
  "Math":{"methods":["mul"],"props":[]}
}}
```

* `protocol`：协议版本，当前 `2`；宿主同时接受 `1`（见下）。
* `controllers`：进程内所有控制器的暴露面，**一个进程可以挂多个控制器**。
  名字即前端 `Axon.<name>` 的 id；同一进程内重名直接拒绝启动。
* `methods` / `props`：可选的**自述**。缺失时宿主按「任意名字都可能是方法」处理，
  由控制器在调用时返回 `method_not_found`。自述存在时，宿主可以提前给出
  `unknown method` 错误，省一次往返。

v1（老 SDK，宿主仍接受）：

```json
{"op":"hello","protocol":1,"name":"Echo","methods":["add","echo"],"props":["total"]}
```

v1 等价于「进程里只有一个控制器，名字取 `name`」。

## 请求（宿主 → 控制器）

```json
{"id":"7","controller":"Echo","op":"call","name":"add","args":[1,2],"kwargs":{}}
{"id":"8","controller":"Echo","op":"get","name":"total"}
{"id":"9","controller":"Echo","op":"set","name":"total","value":3}
```

* `id`：宿主生成的字符串，响应必须原样带回。
* `controller`：目标控制器名（v2 必填；v1 进程可省略——宿主对 v1 不发这个字段，
  老 SDK 会忽略未知字段，所以新宿主调老 SDK 也安全）。
* `op`：`call` / `get` / `set`，对应前端的同名语义。
* `args`、`kwargs`（仅 `call`）：已解码的 JSON 值（压缩、编码都由宿主负责，
  控制器拿到的就是原始数据）。
* `value`（仅 `set`）：要写入的属性值。

## 响应（控制器 → 宿主）

```json
{"id":"7","ok":true,"value":3}
{"id":"8","ok":false,"error":{"type":"KeyError","message":"no such prop","traceback":"..."}}
```

* `ok:false` 时宿主把 `type` + `message` 作为错误消息、`traceback` 作为 detail
  抛给前端（前端 `AxonRemoteError.detail` 可见）。
* `type` 建议用该语言的异常类型名；`message` 一行；`traceback` 可选。

## 生命周期

* 宿主在**第一次**调用时才拉起进程（注册是零成本的）；多控制器进程在 `start()`
  时握手一次，按 hello 里的名字注册所有控制器。
* 同一进程里的控制器**共享生死**：进程退出或崩溃时全部在途请求失败，之后再调用
  会重新拉起（需要 `auto_restart=True`，默认开启；`channelLost` 语义保持不变）。
* 单个请求超时（默认 10s）只失败该请求，不影响进程；超时值注册时指定。

## 版本策略

协议版本独立于 `axon-gui` 包版本。向后兼容的字段新增不升版本；
语义不兼容（如改变 `op` 集合、`id` 类型、分帧方式）才升版本，并保留
「只与旧控制器通信」的降级分支至少一个小版本。

已知的兼容边界：v1 宿主（`axon-gui <= 5.8.10` 的 `RemoteController` 实现）拒绝
`protocol:2` 的 hello，报「协议版本是 2，宿主只支持 1」；v2 宿主接受 v1 与 v2。
