// Tauri 注入 __TAURI__ 晚于页面脚本：先等它出现，再 connect + init。
async function waitForTauri(timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (window.__TAURI__?.core?.invoke) return true;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  return false;
}

(async () => {
  const done = (ok, detail) =>
    window.__TAURI__?.core?.invoke("axon_smoke_done", { ok, detail }).catch(() => {});
  try {
    if (!(await waitForTauri())) throw new Error("__TAURI__ 在 15 秒内没有出现");
    const lib = window.axon;
    lib.setTransport(new lib.TauriTransport());
    await lib.AxonInit();
    lib.AxonController.register("MyJs", {
      ping: () => "pong-from-js",
    });
    const greeting = await lib.Axon.Greeter.greet();
    const pong = await lib.Axon.Greeter.ping_js();
    if (pong !== "pong-from-js") throw new Error("Rust→JS 回包不对: " + pong);
    const big = "x".repeat(300 * 1024);
    const echoed = await lib.Axon.Greeter.echo(big);
    if (echoed !== big) throw new Error("JS→Rust 大参数不对: " + echoed.length);
    const blob = await lib.Axon.Greeter.blob(300 * 1024);
    if (blob !== big) throw new Error("Rust→JS 大回包不对: " + blob.length);
    const obj = await lib.Axon.Greeter.echo_obj({ __axon_gz: "user-data" });
    if (obj.__axon_gz !== "user-data" || "__axon_esc" in obj)
      throw new Error("转义往返不对: " + JSON.stringify(obj));
    document.getElementById("greeting").textContent = greeting;
    await done(true, greeting + " / " + pong + " / big=ok esc=ok");
  } catch (error) {
    document.getElementById("greeting").textContent = String(error);
    await done(false, String(error));
  }
})();
