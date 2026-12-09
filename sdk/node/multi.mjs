#!/usr/bin/env node
/** 多控制器参考实现：一个进程里同时挂 Echo 与 Math（协议 v2）。 */
import { serve } from "./index.mjs";

class Echo {
  constructor() {
    this.total = 0;
  }
  add(a, b) {
    return a + b;
  }
  echo(s) {
    return `remote:${s}`;
  }
  boom() {
    throw new RangeError("remote-boom");
  }
  slow(ms) {
    return new Promise((resolve) => setTimeout(() => resolve("done"), ms));
  }
  get_total() {
    return this.total;
  }
}

class Math {
  mul(a, b) {
    return a * b;
  }
}

serve(new Echo(), new Math());
