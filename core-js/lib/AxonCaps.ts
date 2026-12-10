/**
 * 宿主能力表的前端缓存。
 *
 * 能力由后端声明（`AxonEnv.caps`，Python 侧取活动宿主的 `caps()`），前端在
 * 通道连上之后读一次并缓存，`Axon.caps` 同步返回。没有连上后端时是空数组——
 * 纯网页形态下「什么都做不到」就是正确语义，不需要抛异常。
 *
 * 单独成模块是为了避开循环依赖：`Axon.ts` 不 import `AxonChannel.ts`。
 */
let caps: string[] = [];

export function setHostCaps(value: unknown): void {
  caps = Array.isArray(value) ? value.map(String) : [];
}

export function hostCaps(): string[] {
  return caps.slice();
}
