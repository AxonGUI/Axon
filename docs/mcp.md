# MCP 适配（`axon-gui[mcp]`）

把 AxonGUI 控制器上显式标注 `@tool` 的方法暴露为 [MCP](https://modelcontextprotocol.io/)
工具的适配层。核心 `axon.tools` 只做「控制器 → 工具」投影，MCP 协议、传输、认证与审计
都在这个可选模块里；安装 `pip install "axon-gui[mcp]"` 后可用。核心运行不依赖第三方 MCP SDK，`axon-gui-mcp` 命令随安装提供。

```python
from axon import tool

class Files:
    @tool(id="files.read_text", group="files", read_only=True)
    def read_text(self, path: str, limit: int = 200) -> str:
        """Read a UTF-8 text file."""
        ...
```

启动 stdio（默认）或回环 HTTP：

```bash
axon-gui mcp --app myapp:Files --transport stdio
axon-gui mcp --app myapp:make_registry --transport http --port 8765
```

`--app` 可以是：控制器实例、控制器类、`ToolRegistry`、返回它们的函数，或控制器列表。
HTTP 默认绑定 `127.0.0.1`，要求 Bearer token（`--token-file` 不存在时生成并以 0600 写入，
只打印路径不打印 token）。
