/**
 * Axon 进程外控制器 SDK（Node.js，协议 v2）。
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
 * class Cart { size() { return 0; } }
 * serve(new Shop(), new Cart());          // 一个进程挂两个控制器
 * ```
 *
 * 也可以传数组：`serve([new Shop(), new Cart()])`。
 * 前端侧不需要任何改动：`await Axon.Shop.add(1, 2)` 与 Python 控制器同语义。
 * 线格式见仓库根 `spec/controller-v2.md`（v1 单控制器 hello 仍能被宿主接受）。
 */

import readline from "node:readline";

const PROTOCOL_VERSION = 2;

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

/** serve() 的选项对象（普通对象且有 name/input/output 之一），不是控制器实例。 */
function isOptions(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return (proto === Object.prototype || proto === null)
    && ("name" in value || "input" in value || "output" in value);
}

/**
 * 在当前进程的 stdin/stdout 上提供控制器服务。
 *
 * @param {...object} controllers 控制器实例（方法 = 可调用属性，其余 = 可读写属性）
 * @param {{name?: string, input?: NodeJS.ReadableStream, output?: NodeJS.WritableStream}} [opts]
 *   opts 只在单控制器时生效；多控制器时名字取自各自类名。
 */
export function serve(...args) {
  const opts = isOptions(args[args.length - 1]) ? args.pop() : {};
  const controllers = args.length === 1 && Array.isArray(args[0]) ? args[0] : args;
  if (!controllers.length) throw new Error("serve() 需要至少一个控制器");

  const input = opts.input ?? process.stdin;
  const output = opts.output ?? process.stdout;

  const byName = new Map();
  for (const controller of controllers) {
    const declared = controller.constructor?.name ?? "Controller";
    const name = controllers.length === 1 && opts.name ? opts.name : declared;
    if (byName.has(name)) throw new Error(`serve(): 控制器名 ${name} 重复`);
    const names = publicNames(controller);
    byName.set(name, {
      instance: controller,
      methods: names.filter((n) => typeof controller[n] === "function"),
      props: names.filter((n) => typeof controller[n] !== "function"),
    });
  }
  const only = byName.size === 1 ? [...byName.keys()][0] : null;

  const send = (payload) => output.write(JSON.stringify(payload) + "\n");

  send({
    op: "hello",
    protocol: PROTOCOL_VERSION,
    controllers: Object.fromEntries(
      [...byName].map(([name, c]) => [name, { methods: c.methods, props: c.props }]),
    ),
  });

  async function handle(message) {
    const { id, op, name: target } = message;
    const controllerName = message.controller ?? only;
    const entry = controllerName == null ? undefined : byName.get(controllerName);
    try {
      if (!entry) {
        throw new Error(`unknown_controller: ${String(controllerName)}`);
      }
      const controller = entry.instance;
      let value;
      if (op === "call") {
        const fn = controller[target];
        if (typeof fn !== "function") {
          throw new Error(`method_not_found: ${String(target)}`);
        }
        const callArgs = Array.isArray(message.args) ? message.args : [];
        const kwargs =
          message.kwargs && typeof message.kwargs === "object" ? message.kwargs : {};
        // 与前端 packCallArgs 同形：需要 kwargs 时用「(args, kwargs)」打包写法，
        // 否则位置参数直接摊开 —— 两种写法在 Python 控制器那边语义一致。
        // 必须绑回 controller：类方法里的 `this` 依赖调用者（裸调用会 undefined）
        value = Object.keys(kwargs).length
          ? await fn.call(controller, callArgs, kwargs)
          : await fn.apply(controller, callArgs);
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

  return {
    close() {
      rl.close();
    },
  };
}
