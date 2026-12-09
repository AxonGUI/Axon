/**
 * Axon 进程外控制器 SDK（Node.js，协议 v1）。
 *
 * 用法：
 *
 * ```js
 * import { serve } from "axon-controller";
 *
 * class Shop {
 *   constructor() { this.total = 0; }
 *   add(a, b) { return a + b; }          // Axon.Shop.add(1, 2)
 *   get_total() { return this.total; }
 * }
 * serve(new Shop());                      // stdin/stdout 上跑协议
 * ```
 *
 * 前端侧不需要任何改动：`await Axon.Shop.add(1, 2)` 与 Python 控制器同语义。
 * 线格式见仓库根 `spec/controller-v1.md`。
 */

import readline from "node:readline";

const PROTOCOL_VERSION = 1;

/** 收集实例与原型链上的公开名字（类方法在 prototype 上，Object.keys 看不到）。 */
function publicNames(obj) {
  const names = new Set();
  let cur = obj;
  while (cur && cur !== Object.prototype && cur !== Function.prototype) {
    for (const key of Object.getOwnPropertyNames(cur)) {
      if (key === "constructor" || key.startsWith("_")) continue;
      names.add(key);
    }
    cur = Object.getPrototypeOf(cur);
  }
  return [...names];
}

/**
 * 在当前进程的 stdin/stdout 上提供控制器服务。
 *
 * @param {object} controller 控制器实例（方法 = 可调用属性，其余 = 可读写属性）
 * @param {{name?: string, input?: NodeJS.ReadableStream, output?: NodeJS.WritableStream}} [opts]
 */
export function serve(controller, opts = {}) {
  const input = opts.input ?? process.stdin;
  const output = opts.output ?? process.stdout;
  const name = opts.name ?? controller.constructor?.name ?? "Controller";

  const names = publicNames(controller);
  const methods = names.filter((n) => typeof controller[n] === "function");
  const props = names.filter((n) => typeof controller[n] !== "function");

  const send = (payload) => output.write(JSON.stringify(payload) + "\n");

  send({ op: "hello", protocol: PROTOCOL_VERSION, name, methods, props });

  const rl = readline.createInterface({ input, crlfDelay: Infinity });
  rl.on("line", (line) => {
    if (!line.trim()) return;
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      // 协议之外的行（不该出现）忽略；日志应写 stderr
      return;
    }
    void handle(message);
  });

  async function handle(message) {
    const { id, op, name: target } = message;
    try {
      let value;
      if (op === "call") {
        const fn = controller[target];
        if (typeof fn !== "function") {
          throw new Error(`method_not_found: ${String(target)}`);
        }
        const args = Array.isArray(message.args) ? message.args : [];
        const kwargs = message.kwargs && typeof message.kwargs === "object" ? message.kwargs : {};
        // 与前端 packCallArgs 同形：需要 kwargs 时用「(args, kwargs)」打包写法，
        // 否则位置参数直接摊开 —— 两种写法在 Python 控制器那边语义一致。
        // 必须绑回 controller：类方法里的 `this` 依赖调用者（裸调用会 undefined）
        value = Object.keys(kwargs).length
          ? await fn.call(controller, args, kwargs)
          : await fn.apply(controller, args);
      } else if (op === "get") {
        if (typeof controller[target] === "function") {
          throw new Error(`property_is_method: ${String(target)}`);
        }
        value = controller[target];
      } else if (op === "set") {
        controller[target] = message.value;
        value = null;
      } else {
        throw new Error(`unknown_op: ${String(op)}`);
      }
      send({ id, ok: true, value: value === undefined ? null : value });
    } catch (err) {
      send({
        id,
        ok: false,
        error: {
          type: err?.name ?? "Error",
          message: String(err?.message ?? err),
          traceback: String(err?.stack ?? ""),
        },
      });
    }
  }

  return {
    close() {
      rl.close();
    },
  };
}
