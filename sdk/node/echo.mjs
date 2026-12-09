#!/usr/bin/env node
/** 一致性回显控制器（Node 参考实现）。 */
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
  kw(args, kwargs) {
    return kwargs.text;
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

serve(new Echo(), { name: "Echo" });
