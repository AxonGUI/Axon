# 自举：用 AxonGUI 管 AxonGUI

> 研究文档（2026-12-14）。结论先行，证据按「现在能做到 / 缺口 / 不值得做」三档列。

## 0. 结论

- **值得做 L1 + L2，不值得做 L3。**
  - L1 **dogfood**：把框架的验收、模板验证、发布清单包成 GUI，用一个窗口跑完。
  - L2 **cockpit（Axon Lab）**：单窗口多面板，替代散落的 shell 与 CI 页面。
  - L3 生成式（按 spec 自动生成代码/测试）：收益与风险不匹配，不做。
- 今天就能做 MVP 的主体：控制器跑子进程 + 事件流输出 + 多窗口 + 编解码。
- 真正缺的只有两个**通用缝**：`PTY`（伪终端）与 `AxonProcess`（进程监管）。其余都能用现有能力拼。

## 1. 什么叫「自举」

编译器的自举是「用自己编译自己」。对框架而言，可落地的是三层：

| 层 | 形态 | 现在能不能 |
| --- | --- | --- |
| L1 dogfood | 验收/模板/发布脚本包成 AxonGUI 应用 | 能，缺进程监管封装 |
| L2 cockpit | 单窗口多面板：套件、模板矩阵、发布、能力/环境 | 能，同上 |
| L3 生成式 | 由 spec 生成代码与测试并自验证 | 不做 |

## 2. 现状盘点（可用的原料）

- **多窗口与跨窗口**：`AxonGUI.windows()`、`AxonCross.windows()`、跨窗口调用与广播（6.0.5 验收 85 / 87 条）。
- **控制器**：Python 进程内；Node / Go / C# / Rust 进程外，同一协议。
- **事件流**：`AxonEvent` 的 CLIENT / UNICAST / HOST 三类，窗口与控制器都有生命周期事件。
- **编解码**：256KB 以上压缩，宿主诚实声明 `codec` 能力。
- **子进程**：控制器里 `subprocess` 直接可用（模板生成器的 `pywebview` 变体就是这么做的）。
- **打包**：PyInstaller（Windows/macOS 已验收）、deb（Tauri）。

## 3. 真正的缺口（按优先级）

1. **PTY**：现在只有管道，没有 TTY 尺寸与交互式 shell。xterm.js 要真终端就必须有 PTY（Linux/macOS `pty`，Windows ConPTY）。
2. **进程监管**：起停、信号、超时、输出背压、退出码——`subprocess` 能做，但没有统一封装，每个工具各写一遍。
3. **结构化报告**：pytest JSON / 验收脚本输出目前是文本，cockpit 需要统一 schema（suite、case、status、duration、log）。
4. **文件树与监听**：`watchdog` 可行，但没封装；大仓库要节流。
5. **热重载**：Vite dev server 可跑；宿主侧 reload 有 `AxonGUI.reload()`，但没有「改文件即刷新」的约定。

这五项里，**PTY 与进程监管是框架级通用缝**，其余是应用层实现。

## 4. Axon Lab（L2 MVP）

一个窗口、四个标签页：

1. **验收面板**：选择套件（web / multi / resilience / media / pywebview / host-caps / conformance / rust / go / dotnet / sea），实时事件流输出，结束时展示 PASS/FAIL 计数并落 `last_report.json`。
2. **模板矩阵**：10 个模板 × 3 宿主（PySide6 / pywebview / Tauri）的生成、构建、验证状态；单模板或全矩阵一键跑（调 `templates/tools`）。
3. **发布面板**：版本 lockstep 检查、四处 pin 扫描、tag/PyPI/npm 读数、发布清单勾选（把 `AGENT.md` 的清单变成可执行状态机）。
4. **能力/环境**：四个宿主的 caps、环境版本（PySide6 / PyGObject / WebKit / WebView2 / Rust / Go / .NET）、文档入口。

技术选型：Python 控制器 + 事件流 + 子进程；前端任一模板；宿主先用 PySide6（维护者桌面最稳），再用 Tauri 版本验证跨平台宿主。

## 5. 支持这件事的框架缝（先加什么）

- `axon.Pty`：跨平台伪终端，事件流输出。
- `axon.AxonProcess`：启动/停止/状态/流式输出/退出码，统一截断与背压。
- `spec/test-report.md`：统一报告 schema（cockpit 与 CI 共用）。
- `AxonFS.watch()`：可选。

## 6. 里程碑

- **M0**：`AxonProcess` + 报告 schema + 验收面板（先跑 web 套件）。
- **M1**：模板矩阵面板（复用 `templates/tools` 的验证器）。
- **M2**：发布面板（把发版清单脚本化）。
- **M3**：PTY + 终端面板；Tauri 宿主版本。

每步的验收就是「cockpit 自己跑自己」——dogfood 闭环。

## 7. 风险与不做的理由

- **不做 IDE**：编辑器、语言服务、调试器的成本远超收益，VS Code 已经存在。
- **不替代 CI**：cockpit 只做本地单机加速与可视化；CI 仍是权威。
- **WebKit 兼容**：CodeMirror/xterm 在 WebKitGTK/WKWebView 上要真机验证，不能只看 Qt。
- **大日志**：10MB 级输出要分块 + 节流，不能一次性塞进事件。
- **安全**：cockpit 能执行任意命令，必须默认只监听本机、不暴露网络端口。
