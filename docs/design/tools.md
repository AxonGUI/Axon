# 工具投影层与 MCP 适配

> 状态：已实现（7.2.0；7.3.0 起 MCP 适配并入主包 `axon.mcp`，经 `axon-gui[mcp]` 安装）· 读者：框架维护者；用户文档见 AxonDocs「MCP 工具」。

## 结论

- **控制器就是工具源**：控制器的 Python 方法加 `@tool` 即成为工具；工具 id、参数 JSON Schema、描述与注解都从方法与类型注解推导，不再维护第二套 schema。
- **内核不依赖 MCP**：`axon.tools` 是零第三方依赖的工具投影层，负责注册、Schema、参数校验、调用、超时、取消、进度与结果归一；任何适配器（MCP、HTTP、CLI）都只消费 `ToolRegistry`。
- **MCP 是内置可选功能**：`pip install "axon-gui[mcp]"`；代码在 `axon.mcp`，核心运行不依赖任何第三方 MCP SDK；它把 `ToolRegistry` 投影为 MCP 的 `tools/list` / `tools/call`，支持 stdio 与带 Bearer 鉴权的本地 HTTP。
- **权限默认保守**：`dangerous=True` 的工具默认拒绝，HTTP 默认只监听 `127.0.0.1` 并强制 token；不在工具 schema 中暴露 `ctx` 参数。

## 分层

| 层 | 位置 | 职责 |
| --- | --- | --- |
| 工具投影 | `hosts/python/axon/tools.py` | `@tool`、`ToolRegistry`、Schema、校验、调用、取消/进度、结果截断 |
| MCP 协议 | `hosts/python/axon/mcp/server.py` / `protocol.py` | JSON-RPC 2.0、`initialize`、`tools/*`、`notifications/*`、审计 |
| 传输 | `hosts/python/axon/mcp/transports.py` | stdio 一行一消息；HTTP `POST` + Bearer，`GET`/其他方法 405 |
| 入口 | `hosts/python/axon/mcp/cli.py` | `--app module:attr` 发现控制器/注册表并启动 |

## 公开 API

```python
from axon import tool, ToolRegistry, ToolCallContext, ToolResult

class Files:
    @tool(id="files.read", group="files", read_only=True, timeout_ms=10_000)
    def read(self, path: str, ctx: ToolCallContext) -> ToolResult:
        ctx.report_progress(0.2, "reading")
        return ToolResult(text="...", structured={"path": path})
```

- `ToolRegistry.register(controller, *, controller_id=None)` 扫描带 `@tool` 的方法；`unregister` 支持控制器实例或工具 id/前缀；`list_tools(groups=...)` 返回 `ToolSpec`。
- `invoke(tool_id, arguments, *, context=None)` 统一返回 `ToolResult`；参数错误、超时、异常都折成 `is_error=True` 的可序列化结果。
- `ToolCallContext` 由装饰了 `ctx: ToolCallContext` 的参数接收（该参数不出现在 inputSchema）；提供 `report_progress` / `cancelled` / `cancel`。
- `ToolRegistry.add_listener` 监听注册变化（MCP 以 `notifications/tools/list_changed` 转发）。
- MCP `tools/call` 的 `structuredContent` 来自 `ToolResult.structured`；`outputSchema` 来自返回值注解。

## 边界

- MCP 包不依赖 PySide6；不改变控制器分发协议与前端传输。
- 多语言 SDK（Rust / Go / JS）目前没有 `@tool` 等价物；它们仍可经 sidecar 控制器协议接入，后续在各自 SDK 增加工具元数据后复用同一 `ToolRegistry` 语义。
