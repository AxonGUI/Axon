# 新增宿主 / 新增语言：操作指引

这份文档写给两类改动：

- **新增宿主**（换窗口/事件循环/JS 通道，例如再加一个 WebView 框架）；
- **新增语言控制器 SDK**（让 Node/Go/C#/Rust 之外的语言也能写业务）。

两条路的共同底线：**语义只有一份**（`hosts/python` 的 `AxonController` 语义是参考实现），
新增的东西只做「翻译」，不重新实现一套语义。

---

## 一、先分清你要加什么

| 你想做的事 | 改哪里 |
| --- | --- |
| 换窗口框架（Qt → 别的 WebView） | 新宿主：Python 适配 / 前端传输 / 原生宿主（三选一或全做） |
| 用 Rust 写窗口 + 业务 | 现有 `hosts/rust/tauri` 是例子；控制器仍可复用任意 SDK |
| 让新语言能写控制器 | 新语言 SDK：实现控制器协议 + 跑一致性套件 |
| 只换皮肤（无边框/托盘） | 不动宿主，用现有 caps 与 `window.control` |

---

## 二、新增宿主

### 2.1 目录（必须三处成对）

| 语言 | 位置 |
| --- | --- |
| Python 适配层 | `hosts/python/<框架>/`（`__init__.py` 导出 `Pyside6Host` 这类类；wheel 里是 `axon.hosts.<框架>`） |
| 前端传输 | `core-js/lib/hosts/<框架>.ts`（实现 `IAxonTransport`） |
| 原生宿主 | `hosts/<语言>/<框架>/`（例如 `hosts/rust/tauri/`、`hosts/go/mygo/`） |

`hosts/README.md` 是索引表，新增后同步更新。

### 2.2 Python 适配要满足的契约

宿主只需要提供一个类，形状与 `hosts/python/pyside6/`、`hosts/python/pywebview/` 一致：

```python
class MyHost:
    name = "myhost"
    def caps(self) -> frozenset[str]: ...
    def open_window(self, name: str, url: str, options: Any = None) -> Any: ...
    def close_window(self, name: str) -> None: ...
    def windows(self) -> list[str]: ...
    def call_js(self, name: str, controller: str, method: str, *args) -> Any: ...
    def window_control(self, name: str, action: str) -> None: ...
```

- 开窗/关窗后要更新 `windows()`；多窗口用 `name` 区分；
- 前端发来的请求（`call`/`get`/`set`）转给 `AxonKernel`/`AxonJSCallHandler`，
  **不要自己解析语义**；结果一律异步回推（宿主主线程不能阻塞）；
- 最后 `set_active_host(host)`，让 `AxonGUI`/`AxonHost` 走同一份窗口表。

### 2.3 前端传输要满足的契约

`core-js/lib/AxonTransport.ts` 的 `IAxonTransport`：

```ts
send(payload): void;                          // 上行：call/get/set 请求
onSignal(kind, cb): () => void;              // 下行：reply / ready
```

- `kind` 目前是 `"reply"`、`"ready"`（`SignalKind`）；
- 传输要合成 `AxonEnv`（`web_name`、`caps`、`codec()`、`ready()`），
  没有压缩就声明 `supports_codec: false`——声明 `true` 而宿主不实现，前端发出的
  压缩块会被宿主当 JSON 解析，直接炸；
- 大字符串（≥256KB）的编码规则见 `spec/controller.md` §codec，前端与宿主必须一致。

### 2.4 能力声明（caps）

- 只列**已经实现并有断言**的能力。词表固定 11 个（单一真相源：`hosts/python/tests/run_host_caps_tests.py`
  的 `VOCAB`）：`asset`、`codec`、`renderCrash`、`scheme.range`、`tray`、`window.control`、
  `window.drag`、`window.frameless`、`window.menu`、`window.multi`、`window.screens`；
  其中 `tray` 只在托盘**真正创建成功**时条件声明（能力名是 `tray`，不是 `window.tray`）；
  `sync` 与 `devtools` 不在词表里，任何宿主都不许声明；
- Python 宿主在 `hosts/python/tests/run_host_caps_tests.py` 的 `EXPECTED` 里加你的集合——不加，
  CI 会红；加了但不实现，是你在骗自己；非 Python 宿主在自己的验证台用
  `__axonExpectedCaps` 的 `need` / `forbid` 断言同一份期望集；
- 文档矩阵 `AxonDocs/web/guide/hosts.md`（中英）同步；
- 不支持的操作抛 `AxonCapabilityError`，不要静默 no-op。

### 2.5 验收（缺一层不算过）

1. 无 GUI 单元测试：照 `hosts/python/tests/run_pywebview_host_tests.py` 的写法（假窗口 + 断言 caps/分派）；
2. 真窗口冒烟：照 `hosts/python/tests/run_pywebview_smoke.py`、`hosts/rust/tauri/smoke` 与 `hosts/go/mygo` 的写法，
   断言 `hello → call → reply` 与 codec 往返；
3. CI 作业：至少 Linux 真窗口（xvfb/offscreen），WebView 类宿主尽量加 Windows/macOS；
4. 文档：`AxonDocs/web/guide/hosts.md` 中英矩阵 + `notes/verified.md` 读数。

---

## 三、新增语言控制器 SDK

控制器协议见 `spec/controller.md`（**只写当前形状，不写版本号**）。一句话概括：

```
hello   {"type":"hello","name":...,"controllers":{"Echo":{...},"Math":{...}}}
request {"type":"call"|"get"|"set","controller":str,"method"|"prop":...,"args":[...],"kwargs":{}}
reply   {"type":"reply"|"error","result":...|{"value":..,"kind":..,"code":..},"id":...}
```

### 3.1 必须做到

- 读 stdin 逐行 JSON，写 stdout 一行一 JSON；**stdout 不能有调试输出**；
- `hello.controllers` 给全每个控制器的 `methods`/`properties`；
- 一个进程多个控制器；`request.controller` 缺省时，只有一个候选才回退；
- 方法名 `lowerFirst`；属性 `get`/`set`；`get` 不存在的属性要报错（不能返回 `null`）；
- `set` 落在方法名上要报错（不能静默覆盖）；
- 错误统一形状 `{"value": msg, "kind": name}`（TypeError/ValueError/RangeError/...），
  栈信息放 `detail`；
- 大字符串压缩与转义严格按 `spec/controller.md`（客户端与服务端两侧都要）；
- 异步并发：请求可并行，回复用 `id` 对应；退出/EOF 干净收尾。

### 3.2 一致性套件（唯一验收标准）

```bash
node sdk/node/conformance.mjs <你的可执行文件>                 # 22 条
AXON_CONFORMANCE_MULTI="<你的多控制器可执行文件>" \
  node sdk/node/conformance.mjs <单控制器可执行文件>            # 再加 5 条（27）
```

- 单控制器 22 条：方法/属性/错误类型/大字符串/转义/并发同步；
- 多控制器 27 条：`hello.controllers`、按 `controller` 路由、未知控制器报错、
  多实例同名隔离、进程退出失败面；
- 语言差异只允许一处：`AXON_CONFORMANCE_PROFILE=<lang>` 放宽栈断言（例如 Go 的栈不含
  `Echo.boom` 的行；Rust 的 panic 栈）。**别为了过测试改套件**。

### 3.3 目录与 CI

```
sdk/<lang>/            # 控制器运行时（尽量单文件或少量文件）
  README.md            # 五分钟接入 + 开发时怎么跑
  echo/ multi/         # 套件用的示例（单控制器 / 多控制器）
```

- CI 加一个 `-sdk` 作业：`build`（warn-as-error）→ 单控制器套件 → 多控制器套件；
- 示例进 `hosts/python/tests/run_web_tests.py` 的 `controllers.py`（`AXON_REMOTE_<LANG>` 开关），
  让真窗口验证台也能用你的语言跑控制器；
- 文档：`AxonDocs/web/guide/controllers/<lang>.md` 中英 + 侧栏 + `notes/verified.md`。

---

## 四、发版与同步（宿主/语言改动同样适用）

1. 框架版本 `hosts/python/pyproject.toml` + `core-js/package.json` 同步改，**再**重建 `dist`；
2. 四仓配套：templates 的 pins/lock、AxonShell 依赖与 CI、AxonDocs 的 notes 与矩阵、
   README 徽章与版本表；
3. 四仓 `grep` 旧版本号必须 0 命中；
4. 汇报里写清：测过哪些平台（Linux/macOS/Windows）、哪些没测、第三层在哪台 runner 上。
