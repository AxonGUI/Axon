# axon-controller（Node.js 控制器 SDK）

把普通 JavaScript 对象里的方法/属性暴露给 AxonGUI 窗口，宿主按属性访问的语义调用它——
效果接近在 Python 宿主里写 `@AxonController`。

```bash
npm install axon-controller
```

```js
import { serve } from "axon-controller";

class Echo {
  constructor() { this.total = 0; }
  add(amount) { this.total += amount; return this.total; }
  boom() { throw new RangeError("boom"); }
  get total() { return this._total ?? 0; }
  set total(v) { this._total = v; }
}

serve(new Echo());
```

宿主侧：

```python
from axon import AxonController, RemoteController
AxonController.register(RemoteController("Echo", "node", ["echo.mjs"]))
```

`serve(new Echo(), new Math())` 可让一个进程挂多个控制器（协议 v2，需要 axon-gui ≥ 5.8.11）。
一致性套件：

```bash
node conformance.mjs node echo.mjs                       # 15 条
AXON_CONFORMANCE_MULTI="node multi.mjs" node conformance.mjs node multi.mjs   # 19 条
```

协议规范见仓库 `spec/controller-v1.md`。

## 打包成单文件可执行（Node SEA，等价于 `go build`）

不想让目标机器装 Node 时，把控制器打成自带运行时的单文件可执行：

```bash
node build-sea.mjs --entry echo.mjs --out dist/sea/echo
node build-sea.mjs --entry multi.mjs --out dist/sea/multi
```

产物（本机 Linux x64 实测约 121 MB）不依赖 `node`，宿主直接按普通可执行文件注册：

```python
from axon import AxonController, RemoteController, RemoteControllers

# 单控制器
AxonController.register(RemoteController("Echo", "/opt/myapp/bin/echo", []))

# 一个二进制挂多个控制器（协议 v2）
AxonController.register(RemoteControllers("/opt/myapp/bin/multi", []))
```

要点：

- 构建需要 **esbuild**（默认取仓库 `core-js/node_modules/.bin/esbuild`，可用 `--esbuild` 指定）与 **postject**（首次 `npx` 拉取，离线环境用 `--postject-bin` 指到本地可执行）。
- 产物平台 = 构建机平台；交叉编译不做（Node SEA 不支持），要 Windows 产物就在 Windows 上构建，Linux/macOS 同理。
- macOS 注入后原签名失效，脚本会自动 `codesign -s -` 做 ad-hoc 签名；要正式分发仍需开发者证书签名与公证。
- 脚本会从 `node` 二进制里读出 `NODE_SEA_FUSE_…` 再注入，不写死版本相关常量。
- 打包与一致性：`node conformance.mjs ./dist/sea/echo` 对产物同样适用（15/0）。

### 验收示例（本机读数）

```console
$ node build-sea.mjs --entry echo.mjs --out dist/sea/echo
[4/4] 完成: .../dist/sea/echo (121.1 MB)
$ node conformance.mjs ./dist/sea/echo
共 15 条, 失败 0 条
$ AXON_REMOTE_ECHO=dist/sea/echo AXON_REMOTE_MULTI=dist/sea/multi \
    xvfb-run -a python tests/run_web_tests.py
共 74 条, 失败 0 条
```
