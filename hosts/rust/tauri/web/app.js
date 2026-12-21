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
    const events = [];
    lib.AxonController.register("MyJs", {
      ping: () => "pong-from-js",
    });
    lib.AxonEvent.addListener("smoke-event", (value) => events.push(value));
    // 第二个窗口只注册控制器、接事件，不跑冒烟。
    const hostEnv = window.__axonHostEnv || {};
    if (hostEnv.web_name !== "main") return;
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

    // 跨窗口：等 second 上线，再验 windows / call / broadcast / emit。
    const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    let windows = [];
    const deadline = Date.now() + 15000;
    while (Date.now() < deadline) {
      windows = await lib.AxonCross.windows();
      if (windows.includes("second")) break;
      await sleep(100);
    }
    if (!windows.includes("second"))
      throw new Error("second 窗口没上线: " + JSON.stringify(windows));
    // 第二个窗口的页面可能还没装好 transport（未就绪会立即失败）：
    // 在 15 秒内重试，等它完成 AxonInit。
    let cross = null;
    for (let attempt = 0; attempt < 50 && cross !== "pong-from-js"; attempt += 1) {
      try {
        cross = await lib.AxonCross.call({ web: "second", controller: "MyJs", func: "ping" });
        if (cross !== "pong-from-js") throw new Error("跨窗口 call 不对: " + cross);
      } catch (error) {
        if (attempt === 49) throw error;
        await sleep(300);
      }
    }
    if (cross !== "pong-from-js") throw new Error("跨窗口 call 不对: " + cross);
    const sent = await lib.AxonCross.emit("smoke-event", 7);
    if (sent.count !== 2) throw new Error("emit 计数不对: " + JSON.stringify(sent));
    const results = await lib.AxonCross.broadcast({
      controller: "MyJs",
      func: "ping",
    });
    if (results.length !== 2 || !results.every((r) => r.ok && r.value === "pong-from-js"))
      throw new Error("broadcast 结果不对: " + JSON.stringify(results));
    if (events.length !== 1 || events[0] !== 7)
      throw new Error("事件没收到: " + JSON.stringify(events));

    // 窗口控制：hide/show 不依赖窗口管理器；maximize 在无 WM 的 xvfb 上可能是空操作。
    const invoke = window.__TAURI__.core.invoke;
    await invoke("axon_window_control", { label: "main", op: "hide" });
    const hidden = await invoke("axon_window_state", { label: "main" });
    await invoke("axon_window_control", { label: "main", op: "show" });
    const shown = await invoke("axon_window_state", { label: "main" });
    if (hidden.visible !== false || shown.visible !== true)
      throw new Error("窗口 hide/show 不对: " + JSON.stringify([hidden, shown]));
    await invoke("axon_window_control", { label: "main", op: "maximize" });
    const maxed = await invoke("axon_window_state", { label: "main" });
    await invoke("axon_window_control", { label: "main", op: "unmaximize" });
    document.getElementById("greeting").textContent = greeting;
    await done(true, greeting + " / " + pong + " / big=ok esc=ok cross=ok win=ok");
  } catch (error) {
    document.getElementById("greeting").textContent = String(error);
    await done(false, String(error));
  }
})();
