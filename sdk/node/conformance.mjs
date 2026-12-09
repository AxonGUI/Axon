#!/usr/bin/env node
/**
 * 一致性套件（不依赖 Qt）：拉起一个控制器子进程，按 spec 逐条断言。
 *
 * 任何语言的 SDK 只要让 `node conformance.mjs <命令> [参数...]` 全绿，
 * 就算接上了 —— Python 侧的 `remote/*` 断言验的是同一套语义。
 *
 * 多控制器：设 `AXON_CONFORMANCE_MULTI="<命令> [参数...]"`，会再拉一个进程，
 * 断言同一个进程里 Echo 与 Math 两个控制器都能调用。
 */
import { spawn } from "node:child_process";
import readline from "node:readline";

// 各语言 echo 的 traceback 形态不同：Node 是 "at Echo.boom"，
// Go 是 "main.(*Echo).Boom" —— 只对 traceback 的「含具体方法名」放宽，
// 其余断言（protocol/methods/props/call/get/set/error type+message）各语言一致。
const profile = process.env.AXON_CONFORMANCE_PROFILE ?? "node";
const command = process.argv[2];
const args = process.argv.slice(3);
const usage = `用法: node conformance.mjs <命令> [参数...]

环境变量:
  AXON_CONFORMANCE_PROFILE   node | go | csharp | rust（默认 node）
  AXON_CONFORMANCE_MULTI     多控制器进程的命令（含参数），例如 "sdk/go/multi"`;
if (!command || command === "--help" || command === "-h") {
  (command ? console.log : console.error)(usage);
  process.exit(command ? 0 : 2);
}

const results = [];
const record = (name, ok, detail = "") => {
  results.push({ name, ok, detail });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? "  " + detail : ""}`);
};

/** 拉起一个子进程并返回 { call, hello, kill }。 */
function connect(cmd, cmdArgs) {
  const child = spawn(cmd, cmdArgs, { stdio: ["pipe", "pipe", "inherit"] });
  child.on("error", (error) => {
    console.error(`无法启动控制器 "${[cmd, ...cmdArgs].join(" ")}": ${error.message}`);
    process.exit(2);
  });
  const lines = readline.createInterface({ input: child.stdout, crlfDelay: Infinity });
  let hello = null;
  let seq = 0;
  let warned = false;
  const pending = new Map();
  lines.on("line", (line) => {
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      if (!warned) {
        warned = true;
        console.error(`[conformance] 忽略非协议输出（构建日志混进了 stdout？）: ${line.slice(0, 120)}`);
      }
      return;
    }
    const waiting = pending.get(String(message.id));
    if (waiting) {
      pending.delete(String(message.id));
      message.ok ? waiting.resolve(message.value) : waiting.reject(message.error ?? {});
    } else if (message.op === "hello") {
      hello = message;
    }
  });
  const call = (payload) =>
    new Promise((resolve, reject) => {
      const id = String(++seq);
      pending.set(id, { resolve, reject });
      child.stdin.write(JSON.stringify({ id, ...payload }) + "\n");
    });
  return { call, child, get hello() { return hello; } };
}

const waitHello = async (conn) => {
  // 冷启动（.NET / Rust 首次运行、CI 冷缓存）可能超过 2s；给 20s 窗口。
  for (let i = 0; i < 1000 && !conn.hello; i += 1) await new Promise((r) => setTimeout(r, 20));
  return conn.hello;
};

/** 单控制器进程的断言（Echo）。 */
async function checkSingle() {
  const conn = connect(command, args);
  try {
    const h = await waitHello(conn);
    const names = Object.keys(h?.controllers ?? {});
    record("hello/arrives", !!h, JSON.stringify(h));
    record("hello/protocol", h?.protocol === 2, `protocol=${h?.protocol}`);
    record("hello/controllers", names.includes("Echo"), JSON.stringify(names));
    const info = h?.controllers?.Echo ?? {};
    record("hello/methods", (info.methods ?? []).includes("add"), JSON.stringify(info.methods ?? []));
    record("hello/props", (info.props ?? []).includes("total"), JSON.stringify(info.props ?? []));

    const controller = "Echo";
    const call = (payload) => conn.call({ controller, ...payload });
    record("call/add", (await call({ op: "call", name: "add", args: [2, 3], kwargs: {} })) === 5);
    record("call/echo", (await call({ op: "call", name: "echo", args: ["hi"] })) === "remote:hi");
    record("get/prop", (await call({ op: "get", name: "total" })) === 0);
    await call({ op: "set", name: "total", value: 9 });
    record("set/then-get", (await call({ op: "get", name: "total" })) === 9);
    record(
      "routing/default_controller",
      (await call({ op: "call", name: "add", args: [5, 6] })) === 11,
    );

    record("set/visible-to-method", (await call({ op: "call", name: "get_total", args: [] })) === 9);
    record("call/slow", (await call({ op: "call", name: "slow", args: [30] })) === "done");

    const err = await call({ op: "call", name: "boom", args: [] }).then(
      () => null,
      (e) => e
    );
    record("error/type", err?.type === "RangeError", JSON.stringify(err?.type));
    record("error/message", err?.message === "remote-boom", JSON.stringify(err?.message));
    const traceback = err?.traceback ?? "";
    record(
      "error/traceback",
      profile === "node" ? traceback.includes("Echo.boom") : traceback.length > 0,
      traceback.slice(0, 60)
    );

    const missing = await call({ op: "call", name: "nope", args: [] }).then(
      () => null,
      (e) => e
    );
    record("error/unknown_method", String(missing?.message ?? "").includes("method_not_found"));
    record("error/protocol_type", missing?.type === "AxonInvokeError", JSON.stringify(missing?.type));

    const setValue = await call({ op: "set", name: "total", value: 1 });
    record("set/returns_null", setValue === null, JSON.stringify(setValue));

    const noProp = await call({ op: "get", name: "nope" }).then(
      () => null,
      (e) => e
    );
    record("error/property_not_found", String(noProp?.message ?? "").includes("property_not_found"));

    const setMethod = await call({ op: "set", name: "add", value: 1 }).then(
      () => null,
      (e) => e
    );
    record("error/set_method", String(setMethod?.message ?? "").includes("property_is_method"));

    // 大负载双向：入参 1 MiB、出参 >1 MiB（Go 的 Scanner 上限、Node 的行读写都在这里过一遍）
    const big = "x".repeat(1024 * 1024);
    const bigOut = await call({ op: "call", name: "echo", args: [big] });
    record("call/big_payload", bigOut === `remote:${big}`, `got ${String(bigOut).length} chars`);

    // 关键字参数：能接的 SDK 返回结果；不能接的必须明确拒绝，不能静默传空
    const kw = await call({ op: "call", name: "kw", args: [], kwargs: { text: "hi" } }).then(
      (v) => ({ ok: true, v }),
      (e) => ({ ok: false, e })
    );
    record(
      "call/kwargs",
      profile === "go"
        ? !kw.ok && kw.e?.type === "AxonInvokeError" && String(kw.e?.message ?? "").includes("kwargs_unsupported")
        : kw.ok && kw.v === "hi",
      JSON.stringify(kw.ok ? kw.v : `${kw.e?.type}: ${kw.e?.message}`)
    );
  } catch (e) {
    record("harness/crash", false, String(e?.stack ?? e));
  } finally {
    conn.child.kill();
  }
}

/** 多控制器进程：Echo + Math 各调一次，并确认串错控制器会报错。 */
async function checkMulti(raw) {
  const parts = raw.split(/\s+/);
  const conn = connect(parts[0], parts.slice(1));
  try {
    const h = await waitHello(conn);
    const names = Object.keys(h?.controllers ?? {}).sort();
    record("multi/controllers", names.join(",") === "Echo,Math", JSON.stringify(names));
    record(
      "multi/echo",
      (await conn.call({ controller: "Echo", op: "call", name: "add", args: [2, 3] })) === 5
    );
    record(
      "multi/math",
      (await conn.call({ controller: "Math", op: "call", name: "mul", args: [4, 5] })) === 20
    );
    const wrong = await conn
      .call({ controller: "Nope", op: "call", name: "add", args: [1, 1] })
      .then(() => null, (e) => e);
    record("multi/unknown_controller", String(wrong?.message ?? "").includes("unknown_controller"));
    const ambiguous = await conn
      .call({ op: "call", name: "add", args: [1, 2] })
      .then(() => null, (e) => e);
    record("multi/requires_controller", String(ambiguous?.message ?? "").includes("unknown_controller"));
  } catch (e) {
    record("harness/multi_crash", false, String(e?.stack ?? e));
  } finally {
    conn.child.kill();
  }
}

await checkSingle();
if (process.env.AXON_CONFORMANCE_MULTI) await checkMulti(process.env.AXON_CONFORMANCE_MULTI);

const failed = results.filter((r) => !r.ok).length;
console.log(`\n共 ${results.length} 条, 失败 ${failed} 条`);
process.exit(failed === 0 ? 0 : 1);
