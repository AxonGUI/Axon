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
