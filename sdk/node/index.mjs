/**
 * Axon 进程外控制器 SDK（Node.js）。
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
 * 线格式见仓库根 `spec/controller.md`。
 */

import readline from "node:readline";

const PROTOCOL_VERSION = 2;

/** 协议级错误（调用不存在的名字、写方法名……）：类型固定为 AxonInvokeError，
 *  与 Go SDK 同形，前端拿到的 type 不随语言变。 */
class ProtocolError extends Error {
  constructor(message) {
    super(message);
    this.name = "AxonInvokeError";
  }
}

/** 沿原型链收集公开名字（类方法在 prototype 上，Object.keys 看不到）。 */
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
 * 找一个名字的属性描述符（不读值——读值会触发 getter，getter 可能在 hello
 * 阶段就有副作用甚至抛错，启动即崩）。
 */
function findDescriptor(obj, key) {
  let cur = obj;
  while (cur && cur !== Object.prototype && cur !== Function.prototype) {
    const desc = Object.getOwnPropertyDescriptor(cur, key);
    if (desc) return desc;
    cur = Object.getPrototypeOf(cur);
  }
  return undefined;
}

/** 按描述符把名字分成方法 / 属性，分类过程不执行任何控制器代码。 */
function classify(obj) {
  const methods = [];
  const props = [];
  for (const name of publicNames(obj)) {
    const desc = findDescriptor(obj, name);
    if (!desc) continue;
    if ("value" in desc) {
      (typeof desc.value === "function" ? methods : props).push(name);
    } else {
      props.push(name); // getter/setter 一律算属性
    }
  }
  return { methods, props };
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
    if (!controller || (typeof controller !== "object" && typeof controller !== "function")) {
      throw new Error("serve(): 控制器必须是对象实例");
    }
    const declared = controller.constructor?.name || "Controller";
    const name = controllers.length === 1 && opts.name ? opts.name : declared;
    if (byName.has(name)) throw new Error(`serve(): 控制器名 ${name} 重复`);
    const { methods, props } = classify(controller);
    if (methods.length === 0 && props.length === 0) {
      throw new Error(`serve(): 控制器 ${name} 没有可暴露的方法或属性`);
    }
    byName.set(name, { instance: controller, methods, props });
  }
  const only = byName.size === 1 ? [...byName.keys()][0] : null;

  // 返回值序列化失败（BigInt、循环引用……）不能让进程崩掉：改成协议错误。
  function encode(payload) {
    try {
      return JSON.stringify(payload);
    } catch (err) {
      return JSON.stringify({
        id: payload.id,
        ok: false,
        error: {
          type: "AxonEncodeError",
          message: `返回值无法序列化为 JSON: ${err?.message ?? err}`,
          traceback: "",
        },
      });
    }
  }
  const send = (payload) => output.write(encode(payload) + "\n");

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
        throw new ProtocolError(`unknown_controller: ${String(controllerName)}`);
      }
      const controller = entry.instance;
      const desc = findDescriptor(controller, target);
      let value;
      if (op === "call") {
        if (desc && !("value" in desc) ) {
          throw new ProtocolError(`property_is_not_callable: ${String(target)}`);
        }
        if (desc && typeof desc.value !== "function") {
          throw new ProtocolError(`property_is_not_callable: ${String(target)}`);
        }
        if (!desc) {
          throw new ProtocolError(`method_not_found: ${String(target)}`);
        }
        const fn = controller[target];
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
        if (!desc) {
          throw new ProtocolError(`property_not_found: ${String(target)}`);
        }
        if ("value" in desc && typeof desc.value === "function") {
          throw new ProtocolError(`property_is_method: ${String(target)}`);
        }
        value = controller[target];
      } else if (op === "set") {
        if (desc && "value" in desc && typeof desc.value === "function") {
          throw new ProtocolError(`property_is_method: ${String(target)}`);
        }
        controller[target] = message.value;
        value = null;
      } else {
        throw new ProtocolError(`unknown_op: ${String(op)}`);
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
