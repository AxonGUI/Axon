#!/usr/bin/env node
/**
 * 协议 v1 一致性套件（不依赖 Qt）：拉起一个控制器子进程，按 spec 逐条断言。
 *
 * 任何语言的 SDK 只要让 `node conformance.mjs <命令> [参数...]` 全绿，
 * 就算接上了 —— Python 侧的 `remote/*` 断言验的是同一套语义。
 */
import { spawn } from "node:child_process";
import readline from "node:readline";

// 各语言 echo 的 traceback 形态不同：Node 是 "at Echo.boom"，
// Go 是 "main.(*Echo).Boom" —— 只对 traceback 的「含具体方法名」放宽，
// 其余断言（protocol/methods/props/call/get/set/error type+message）各语言一致。
const profile = process.env.AXON_CONFORMANCE_PROFILE ?? "node";
const command = process.argv[2] ?? "node";
const args = process.argv.slice(3);
if (args.length === 0) {
  console.error("用法: node conformance.mjs <命令> [参数...]");
  process.exit(2);
}

const child = spawn(command, args, { stdio: ["pipe", "pipe", "inherit"] });
const lines = readline.createInterface({ input: child.stdout, crlfDelay: Infinity });

const results = [];
const record = (name, ok, detail = "") => {
  results.push({ name, ok, detail });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? "  " + detail : ""}`);
};

let seq = 0;
const pending = new Map();
lines.on("line", (line) => {
  const message = JSON.parse(line);
  const waiting = pending.get(String(message.id));
  if (waiting) {
    pending.delete(String(message.id));
    message.ok ? waiting.resolve(message.value) : waiting.reject(message.error ?? {});
  } else if (message.op === "hello") {
    hello = message;
  }
});

let hello = null;
const call = (payload) =>
  new Promise((resolve, reject) => {
    const id = String(++seq);
    pending.set(id, { resolve, reject });
    child.stdin.write(JSON.stringify({ id, ...payload }) + "\n");
  });

const waitHello = async () => {
  for (let i = 0; i < 100 && !hello; i += 1) await new Promise((r) => setTimeout(r, 20));
  return hello;
};

try {
  const h = await waitHello();
  record("hello/arrives", !!h, JSON.stringify(h));
  record("hello/protocol", h?.protocol === 1, `protocol=${h?.protocol}`);
  record("hello/methods", (h?.methods ?? []).includes("add"), JSON.stringify(h?.methods ?? []));
  record("hello/props", (h?.props ?? []).includes("total"), JSON.stringify(h?.props ?? []));

  record("call/add", (await call({ op: "call", name: "add", args: [2, 3], kwargs: {} })) === 5);
  record("call/echo", (await call({ op: "call", name: "echo", args: ["hi"] })) === "remote:hi");
  record("get/prop", (await call({ op: "get", name: "total" })) === 0);
  await call({ op: "set", name: "total", value: 9 });
  record("set/then-get", (await call({ op: "get", name: "total" })) === 9);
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
    profile === "go" ? traceback.length > 0 : traceback.includes("Echo.boom"),
    traceback.slice(0, 60)
  );

  const missing = await call({ op: "call", name: "nope", args: [] }).then(
    () => null,
    (e) => e
  );
  record("error/unknown_method", String(missing?.message ?? "").includes("method_not_found"));
} catch (e) {
  record("harness/crash", false, String(e?.stack ?? e));
} finally {
  child.kill();
}

const failed = results.filter((r) => !r.ok).length;
console.log(`\n共 ${results.length} 条, 失败 ${failed} 条`);
process.exit(failed === 0 ? 0 : 1);
