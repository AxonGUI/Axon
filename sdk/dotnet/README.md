# Axon .NET 控制器 SDK

```csharp
using Axon;

public sealed class Echo
{
    public int Total { get; set; }
    public int Add(int a, int b) => a + b;
}

public static class Program
{
    public static int Main() => Controller.Serve(new Echo());
}
```

```bash
dotnet build -c Release
dotnet bin/Release/net8.0/echo.dll     # 或直接运行 bin/Release/net8.0/echo
```

Python 侧：

```python
from axon.AxonGUI import AxonGUI

from axon import AxonController, RemoteController

AxonController.register(
    RemoteController("Echo", "dotnet", ["sdk/dotnet/echo/bin/Release/net8.0/echo"])
)
```

## 约定

| 协议 | 实现 |
| --- | --- |
| 控制器名 | 类型名（`Echo`）|
| 方法名 | 首字母小写（`Add` → `add`），需要别的名字用 `[AxonName("...")]` |
| 属性名 | 首字母小写（`Total` → `total`）|
| 参数类型 | 按 JSON 显式转换：整数不收小数、字符串/布尔/枚举可转 |
| 关键字参数 | 按参数名绑定（`Kw(text: "hi")`），未知名字显式报错 |
| 异常 | `type` 取异常类名（`RangeError`），`message` 原样，`traceback` 带栈 |
| 协议级错误 | `type` 固定 `AxonInvokeError`，message 形如 `property_not_found: total` |
| 多控制器 | `Controller.Serve(new Echo(), new Math())`，同进程共享生死 |

## 一致性检查

```bash
dotnet build -c Release sdk/dotnet/echo/echo.csproj
AXON_CONFORMANCE_PROFILE=csharp node sdk/node/conformance.mjs sdk/dotnet/echo/bin/Release/net8.0/echo
AXON_CONFORMANCE_PROFILE=csharp AXON_CONFORMANCE_MULTI="sdk/dotnet/multi/bin/Release/net8.0/multi" \
  node sdk/node/conformance.mjs sdk/dotnet/echo/bin/Release/net8.0/echo
```

注意 `dotnet run` 会把构建输出混进 stdout，控制器协议会被污染；先 `dotnet build` 再运行二进制。
