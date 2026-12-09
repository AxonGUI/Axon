# Go SDK（协议 v1）

用 Go 写 Axon 控制器，接法与 Node SDK 同形：导出方法/字段自动登记，
前端 `Axon.<控制器 id>.<方法>()` 一行不用改。

```go
package main

import axon "github.com/AxonGUI/Axon/sdk/go"

type Shop struct {
	Total float64 `axon:"total"` // 属性名 = total
}

func (s *Shop) Add(a, b float64) float64 { return a + b }
func (s *Shop) Get_total() float64       { return s.Total }

func main() { axon.Serve(&Shop{}) }
```

* 导出方法/字段名首字母转小写（`Add` → `add`）；`axon:"名字"` 可改字段登记名。
* 返回 `error` 的方法在前端是异常；想让错误类型可控，实现 `axon.TypedError`。
* 参数支持 `string` / 数字 / `bool` / 切片 / `map[string]T` / `any`，按方法签名转换。

注册（宿主侧）：

```python
from axon import AxonController, RemoteController

AxonController.register(
    RemoteController("Shop", "go", ["run", "./shop"]),  # 或编译好的二进制
    id="Shop",
)
```

验证线格式（不依赖 Qt）：

```bash
node core-js/sdk/node/conformance.mjs go -C sdk/go run ./echo
```

模块路径 `github.com/AxonGUI/Axon/sdk/go`，按 `sdk/go/vX.Y.Z` 打标签。
