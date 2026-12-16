/* Axon 接口验证套件 —— 在真实 QWebEngine + 真实 QWebChannel 里跑。
 * 结果写进 window.__results，window.__done 置 true 表示整轮跑完。 */
(function () {
  const { Axon, AxonCall, AxonChannels, AxonInit, AxonStore, AxonEvent, AxonController } = AxonLib;
  const results = [];
  const out = document.getElementById("out");
  window.__results = results;
  window.__done = false;
  window.__errors = [];
  window.addEventListener("error", (e) => window.__errors.push("error: " + e.message));
  window.addEventListener("unhandledrejection", (e) =>
    window.__errors.push("rejection: " + String((e.reason && e.reason.message) || e.reason))
  );

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // 宿主可以先挂 __axonTransportPromise：等传输就绪再初始化（pywebview 需要）
  const initPromise = (window.__axonTransportPromise || Promise.resolve()).then(() => AxonInit());

  function record(name, ok, detail, opts) {
    // 宿主能力门控：`window.__axonSkipPrefixes` 命中的断言语义不变，只记 skip。
    const gated = (window.__axonSkipPrefixes || []).some((prefix) => name.startsWith(prefix));
    const skipped = gated || !!(opts && opts.skip);
    const item = {
      name,
      ok: skipped ? null : !!ok,
      skipped,
      detail: detail === undefined ? "" : String(detail),
    };
    results.push(item);
    try { window.__axonRecorded && window.__axonRecorded(name, item.skipped ? "skip" : item.ok); } catch (_) {}
    const cls = skipped ? "skip" : item.ok ? "ok" : "fail";
    const tag = skipped ? "SKIP" : item.ok ? "PASS" : "FAIL";
    out.innerHTML += `\n<span class="${cls}">${tag} ${name}</span>  ${item.detail}`;
  }

  function eq(name, actual, expected) {
    const ok = JSON.stringify(actual) === JSON.stringify(expected);
    record(name, ok, ok ? "" : `期望 ${JSON.stringify(expected)}, 实际 ${JSON.stringify(actual)}`);
    return ok;
  }

  async function expectReject(name, promiseFactory, snippet, shape) {
    try {
      const value = await promiseFactory();
      record(name, false, `本应失败却成功: ${JSON.stringify(value)}`);
      return false;
    } catch (err) {
      const text = String(err && err.message !== undefined ? err.message : err);
      const problems = [];
      if (snippet && !text.includes(snippet)) problems.push(`信息里没有 "${snippet}": ${text.slice(0, 200)}`);
      if (shape) {
        if (!(err instanceof Error)) problems.push(`不是 Error: ${typeof err}`);
        if (shape.type && err.name !== shape.type) problems.push(`name=${err.name} 期望 ${shape.type}`);
        if (shape.code && err.code !== shape.code) problems.push(`code=${err.code} 期望 ${shape.code}`);
      }
      record(name, problems.length === 0, problems.join("; "));
      return problems.length === 0;
    }
  }

  /* ---------- 暴露给 Python 侧调用的 JS 控制器 ---------- */
  const bridge = {
    calls: [],
    value: 7,
    label: "bridge",
    echo(...args) {
      this.calls.push(args);
      return "js-echo:" + JSON.stringify(args);
    },
    async asyncEcho(...args) {
      return "js-async:" + JSON.stringify(args);
    },
    add(a, b) {
      return a + b;
    },
    boom() {
      throw new Error("js-boom");
    },
    /** 报出收到的参数类型与长度：验「Python 压了、JS 解了」。 */
    echoType(x) {
      if (typeof x === "string") return "string|" + x.length;
      if (x && typeof x === "object") return "object|" + Object.keys(x).join(",");
      return typeof x;
    },

    /** 大且可压缩的字符串：JS 侧 encode 必须真的发出压缩块。 */
    bigText(n) {
      return "x".repeat(n);
    },
  };
  AxonController.register("JSBridge", bridge);
  window.__bridge = bridge;
  window.__AxonStore = AxonStore;

  /* ---------- 事件监听 ---------- */
  const events = { ping: [], loadFinished: 0 };
  window.__events = events;
  AxonEvent.addListener("ping", (msg) => events.ping.push(msg));
  AxonEvent.addListener("loadFinished", () => (events.loadFinished += 1));

  let store = null;

  window.__runTests = async function runTests() {
    /* 0. 初始化 —— 双模式状态 */
    const status = await initPromise;
    record(
      "init/connected",
      status && status.connected && status.ready,
      JSON.stringify(status)
    );
    if (!status || !status.ready) {
      window.__done = true;
      return results;
    }

    /* 1. JS → PY 普通调用（打包写法） */
    eq("js2py/call", await Axon.TestController.add(1, 2), 3);

    // transport/seam：调用必须经过宿主传输。pywebview 的接入只要实现
    // send/onSignal，不必再改 AxonJSCall（见 docs/design/transport.md §5）。
    {
      const transport = AxonLib.getTransport();
      const originalSend = transport.send.bind(transport);
      let sent = 0;
      transport.send = (payload) => {
        sent += 1;
        return originalSend(payload);
      };
      try {
        const value = await Axon.TestController.add(4, 5);
        record(
          "transport/seam",
          sent > 0 && value === 9,
          `send 次数=${sent}, 结果=${value}`,
        );
      } finally {
        transport.send = originalSend;
      }
    }

    // transport/pywebview_roundtrip（S4c-1）：用一个假 pywebview api 验证
    // 传输契约本身——合成的 AxonEnv、上行 send、下行 __axonSignal 回推。
    // 真 pywebview 宿主里跳过：它有自己的 api，且临时传输会重装全局回推入口，
    // 与真实链路互相污染；真实链路由 pywebview 床的其余断言覆盖。
    if (!window.__axonRealHost) {
      // 别把真宿主的 window.pywebview 顶掉：pywebview 的 evaluate_js 包装脚本
      // 会裸调 `pywebview.stringify(...)`，一旦删掉这个全局，宿主侧所有
      // evaluate_js 都会抛 "Can't find variable: pywebview"（2026-12-15 实测）。
      const savedPywebview = window.pywebview;
      // 同理：PyWebviewTransport.install() 会重写 window.__axonSignal/__axonInbound，
      // 这个临时传输用完必须把真宿主的回推入口还回去，否则后续调用的回包全进黑洞。
      const savedSignal = window.__axonSignal;
      const savedInbound = window.__axonInbound;
      window.pywebview = {
        api: {
          axon_handle: (json) => {
            const req = JSON.parse(json);
            queueMicrotask(() =>
              window.__axonSignal(
                "reply",
                JSON.stringify([req.call_id, "resolve", 7]),
              ),
            );
            return Promise.resolve("{}");
          },
        },
      };
      const py = new AxonLib.PyWebviewTransport();
      const target = {};
      await py.connect(target);
      const got = await new Promise((resolve) => {
        py.onSignal("reply", (d) => resolve(d));
        py.send({ call_id: "c1" });
        setTimeout(() => resolve(null), 1000);
      });
      // 新接口：传输只声明 envData（数据），AxonEnv 由 AxonChannel 物化。
      const env = py.envData || {};
      record(
        "transport/pywebview_roundtrip",
        !!got &&
          got[0] === "c1" &&
          got[1] === "resolve" &&
          got[2] === 7 &&
          env.web_name === "main" &&
          env.supports_codec === true &&
          env.supports_codec_ret === true &&
          target.AxonEnv === undefined,
        `reply=${JSON.stringify(got)}, env=${JSON.stringify({ w: env.web_name, codec: env.supports_codec })}`,
      );
      if (savedPywebview === undefined) delete window.pywebview;
      else window.pywebview = savedPywebview;
      if (savedSignal === undefined) delete window.__axonSignal;
      else window.__axonSignal = savedSignal;
      if (savedInbound === undefined) delete window.__axonInbound;
      else window.__axonInbound = savedInbound;
    }
    /* 1b. 摊开写法: fn(a, b) 等价于 fn([a, b]) */
    eq("js2py/call_spread", await Axon.TestController.add(1, 2), 3);
    /* 1c. 摊开写法 + 超时: 末位数组仍是 args, kwargs/timeout 用打包写法 */
    eq(
      "js2py/call_spread_kwargs",
      await Axon.TestController.with_kwargs([1], { b: 2 }),
      3
    );
    /* 2. JS → PY 带 kwargs */
    eq("js2py/kwargs", await Axon.TestController.with_kwargs([1], { b: 2 }), 3);
    /* 2.5 宿主能力表要说实话：声明了的必须实现，没实现的不能出现。 */
    const caps = Axon.caps;
    const expect = window.__axonExpectedCaps || { need: ["window.control", "scheme.range"], forbid: ["sync"] };
    record(
      "caps/honest",
      expect.need.every((c) => caps.includes(c)) &&
        expect.forbid.every((c) => !caps.includes(c)) &&
        !caps.includes("window.drag") &&
        !caps.includes("devtools"),
      JSON.stringify({ caps, expect })
    );

    /* 3. JS → PY 调用 async 方法 */
    eq("js2py/async", await Axon.TestController.async_echo("hi"), "hi:async");
    /* 4. 超时（后台页面里的定时器会被 Chromium 节流, 所以给足 3x 余量） */
    await expectReject(
      "js2py/timeout",
      () => Axon.TestController.sleep([3000], {}, 200),
      "没有",
      { type: "AxonTimeoutError", code: "TIMEOUT" }
    );
    /* 5. Python 抛异常 → JS 收到 reject */
    await expectReject("js2py/error", () => Axon.TestController.boom(), "ValueError", {
      type: "AxonRemoteError",
      code: "REMOTE",
    });

    /* 5b. 未知方法 / 未知属性：reject 载荷要「一行摘要 + 完整 traceback」
       （5.8.6 起 message 只留首行，全文进 detail——以前 e.message 是一整段
       以 "Traceback (most recent call last):" 开头的多行文本，日志里没法读） */
    async function checkRemoteError(name, factory, expectInMessage) {
      try {
        const value = await factory();
        record(name, false, `本应失败却成功: ${JSON.stringify(value)}`);
        return;
      } catch (err) {
        const problems = [];
        if (!(err instanceof Error)) problems.push(`不是 Error: ${typeof err}`);
        if (err.name !== "AxonRemoteError") problems.push(`name=${err.name} 期望 AxonRemoteError`);
        if (err.code !== "REMOTE") problems.push(`code=${err.code} 期望 REMOTE`);
        const message = String(err && err.message);
        const detail = String(err && err.detail);
        if (message.includes("\n")) problems.push("message 里还有换行（应当只有一行）");
        for (const piece of expectInMessage) {
          if (!message.includes(piece)) problems.push(`message 里没有 "${piece}": ${message.slice(0, 160)}`);
        }
        if (!detail.includes("Traceback (most recent call last):")) {
          problems.push(`detail 里没有完整 traceback: ${detail.slice(0, 120)}`);
        }
        record(name, problems.length === 0, problems.join("; "));
      }
    }

    await checkRemoteError(
      "js2py/unknown_method",
      () => Axon.TestController.nope(),
      ["RuntimeError", "Property nope", "not found"],
    );
    await checkRemoteError(
      "js2py/unknown_property",
      () => Axon.TestController.nope_prop,
      ["RuntimeError", "Property nope_prop", "not found"],
    );

    /* 6. 读 Python 属性（走 thenable） */
    eq("js2py/getVar", await Axon.TestController.counter, 0);
    /* 7. 写 Python 属性 */
    Axon.TestController.counter = 42;
    await sleep(120);
    eq("js2py/setVar", await Axon.TestController.get_counter(), 42);

    if (!(window.__axonSkipPrefixes || []).some((p) => "remote/call".startsWith(p))) {
    /* 7c. 进程外控制器（协议 v1）：前端完全不知道它在另一个进程里 ——
       调用、async、读属性、写属性、错误，一律与进程内控制器同语义。 */
    eq("remote/call", await Axon.Echo.add(2, 3), 5);
    eq("remote/async", await Axon.Echo.echo("hi"), "remote:hi");
    eq("remote/getVar", await Axon.Echo.total, 0);
    const remoteSlow = await Axon.Echo.slow(50);
    record("remote/slow", remoteSlow === "done", remoteSlow);
    Axon.Echo.total = 9;
    await sleep(120);
    eq("remote/setVar", await Axon.Echo.total, 9);
    /* 写属性必须真的落到子进程：用方法读一次（本地影子属性骗不过这条） */
    eq("remote/setVar_visible", await Axon.Echo.get_total(), 9);
    await expectReject("remote/error", () => Axon.Echo.boom(), "remote-boom", {
      type: "AxonRemoteError",
      code: "REMOTE",
    });

    /* 7d. 多控制器进程（协议 v2）：同一个进程里的 Echo 与 Math 各调一次，
       证明按 controller 字段路由正确、互不串台。只在 AXON_REMOTE_MULTI 设了时跑。 */
    if (new URLSearchParams(location.search).get("multi") === "1") {
      eq("remote/multi_call", await Axon.Math.mul(4, 5), 20);
      eq("remote/multi_sibling", await Axon.Echo.add(1, 1), 2);
    }

    } else {
      for (const n of ["remote/call","remote/async","remote/getVar","remote/slow","remote/setVar","remote/setVar_visible","remote/error","remote/multi_call","remote/multi_sibling"])
        record(n, true, "宿主没有进程外控制器通道（Rust 内核缺口）", { skip: true });
    }

    if (!(window.__axonSkipPrefixes || []).some((p) => "py2js/call".startsWith(p))) {
    /* 8. PY → JS 调用 */
    eq(
      "py2js/call",
      await Axon.TestController.call_js_echo("x"),
      'js-echo:["x"]'
    );
    /* 9. PY → JS async 调用（Python 侧 await 它） */
    eq(
      "py2js/async_call",
      await Axon.TestController.call_js_async("y"),
      'js-async:["y"]'
    );
    /* 10. PY → JS 读属性 */
    eq("py2js/getVar", await Axon.TestController.read_js_value(), 7);
    /* 11. PY → JS 写属性 */
    await Axon.TestController.write_js_value(99);
    await sleep(120);
    eq("py2js/setVar", bridge.value, 99);
    /* 12. PY → JS 异常回传 */
    await expectReject(
      "py2js/error",
      () => Axon.TestController.call_js_boom(),
      "js-boom"
    );
    /* 13. PY → JS kwargs 约定（非空 kwargs 作为最后一个对象参数） */
    eq(
      "py2js/kwargs",
      await Axon.TestController.call_js_kwargs(1, 2),
      'js-echo:[1,{"b":2}]'
    );

    } else {
      for (const n of ["py2js/call","py2js/async_call","py2js/getVar","py2js/setVar","py2js/error","py2js/kwargs"])
        record(n, true, "宿主没有「宿主调 JS」通道（Rust 内核缺口）", { skip: true });
    }

    if (!(window.__axonSkipPrefixes || []).some((p) => "store/js2py".startsWith(p))) {
    /* 14. Store: JS 写 → PY 读 */
    store = AxonStore.AxonStoreMap.get("teststore") || new AxonStore("teststore");
    store.prop("k", "").set("from-js");
    await sleep(120);
    eq("store/js2py", await Axon.TestController.store_read("k"), "from-js");
    /* 15. Store: PY 写 → JS 读 */
    await Axon.TestController.store_write("k2", "from-py");
    await sleep(120);
    eq("store/py2js", store.prop("k2").get(), "from-py");
    /* 15b. Store 便捷方法: set/get 等价于 prop().set()/get() */
    store.set("k4", "via-set");
    await sleep(120);
    eq("store/js2py_shortcut", await Axon.TestController.store_read("k4"), "via-set");
    eq("store/js2py_get", store.get("k"), "from-js"); /* get() 直接返回值（两端同名同义） */
    } else {
      for (const n of ["store/js2py","store/py2js","store/js2py_shortcut","store/js2py_get"])
        record(n, true, "宿主没有 store（缺口）", { skip: true });
    }

    if (!(window.__axonSkipPrefixes || []).some((p) => "event/py2js".startsWith(p))) {
    /* 16. 事件: PY → JS */
    await Axon.TestController.dispatch_ping("hello");
    await sleep(120);
    eq("event/py2js", events.ping, ["hello"]);
    /* 17. 事件: JS → PY */
    try {
      await AxonEvent.dispatchPYEvent({ type: "pong", args: [1, 2] });
    } catch (err) {
      record("event/js2py_dispatch_error", false, String((err && err.message) || err));
    }
    await sleep(150);
    eq("event/js2py", await Axon.TestController.get_pong_log(), [[1, 2]]);
    } else {
      for (const n of ["event/py2js","event/js2py"])
        record(n, true, "Rust 内核没有事件总线（缺口）", { skip: true });
    }

    if (!(window.__axonSkipPrefixes || []).some((p) => "js2py/big_string".startsWith(p))) {
    /* 18b. 大字符串双向（>256KB 自动压缩，两端都解开） */
    {
      const n = 2 * 1024 * 1024;
      const big = "x".repeat(n);
      const got = await Axon.TestController.text_len(big);
      record("js2py/big_string", got === n, `送去 ${n} 字节，Python 收到 ${got}`);

      const back = await Axon.TestController.big_text(n);
      record(
        "py2js/big_string",
        typeof back === "string" && back.length >= n - 64,
        `Python 发 ${n} 字节，JS 收到 ${back && back.length}`
      );
    }

    } else {
      for (const n of ["js2py/big_string","py2js/big_string"])
        record(n, true, "宿主 IPC 的大载荷/编解码未适配（门控）", { skip: true });
    }

    /* 18b2. 键名撞压缩标记：两端都必须走 __axon_esc 转义，不能当压缩块去 gunzip */
    {
      const trap = await Axon.TestController.echo_trap_obj();
      const trapOk =
        !!trap && Object.keys(trap).length === 1 && typeof trap.__axon_gz === "string";
      record("codec/escape_py2js", trapOk, `收到 ${JSON.stringify(trap)}`);

      const back = await Axon.TestController.echo_obj(trapOk ? trap : { __axon_gz: "x" });
      const backOk =
        !!back && back.type === "dict" && !!back.value && back.value.__axon_gz === (trapOk ? trap.__axon_gz : "x");
      record("codec/escape_js2py", backOk, `Python 收到 type=${back && back.type}`);
    }

    /* 18b3. 读属性（type=get）与调方法走同一条回程：大值能压、撞名桶不能被误解压 */
    {
      const n = 256 * 1024 + 1024;
      const big = await Axon.TestController.big_prop;
      record(
        "codec/getvar_big_prop",
        typeof big === "string" && big.length === n,
        `读到 ${typeof big} len=${big && big.length}`
      );

      const prop = await Axon.TestController.trap_prop;
      // 转义失效时 JS 会把桶真的 gunzip 成字符串 "TAMPERED-BY-ESCAPE"
      record(
        "codec/getvar_escaped_prop",
        !!prop &&
          typeof prop === "object" &&
          typeof prop.__axon_gz === "string" &&
          prop.__axon_gz.length > 20,
        `读到 ${typeof prop}`
      );
    }

    if (!(window.__axonSkipPrefixes || []).some((p) => "protocol/mixed_handshake".startsWith(p))) {
    /* 18b4. 协议版本：老后端（读不到版本号）时不能开压缩，也不能补发 codec(true) */
    {
      const env = AxonChannels.AxonEnv;
      const ownDesc = Object.getOwnPropertyDescriptor(env, "supports_protocol_version");
      const protoDesc = ownDesc
        ? ownDesc
        : Object.getOwnPropertyDescriptor(Object.getPrototypeOf(env), "supports_protocol_version");
      const okReset = await Axon.TestController.reset_codec_flag();
      Object.defineProperty(env, "supports_protocol_version", { value: 0, configurable: true });
      await AxonCall.init();
      await sleep(150);
      const oldBackendFlag = await Axon.TestController.codec_flag();
      if (protoDesc) Object.defineProperty(env, "supports_protocol_version", protoDesc);
      else env.supports_protocol_version = 1;
      await AxonCall.init();
      await sleep(150);
      const newBackendFlag = await Axon.TestController.codec_flag();
      record(
        "protocol/mixed_handshake",
        okReset === true && oldBackendFlag === false && newBackendFlag === true,
        `重置=${okReset}, 老后端 codec=${oldBackendFlag}, 新版 codec=${newBackendFlag}`
      );
    }

    } else {
      record("protocol/mixed_handshake", true, "宿主协议版本重协商未适配（门控）", { skip: true });
    }

    /* 18c. 二进制走 axon:// URL：img / fetch / 文件 / 释放 */
    if (!Axon.caps.includes("asset")) {
      /* 宿主没有自定义协议能力：不是"隐藏失败"，而是**显式跳过并计数**，
         报告里必须看得到这四条为什么没跑（asset/* 依赖 axon:// 与 Range）。 */
      for (const name of ["asset/img", "asset/fetch", "asset/file", "asset/release"]) {
        record(name, null, "跳过：宿主未声明 asset", { skip: true });
      }
    } else {
      const imgUrl = await Axon.TestController.asset_image();
      const img = new Image();
      const dims = await new Promise((resolve) => {
        img.onload = () => resolve([img.naturalWidth, img.naturalHeight]);
        img.onerror = () => resolve(null);
        img.src = imgUrl;
      });
      record(
        "asset/img",
        Array.isArray(dims) && dims[0] === 32 && dims[1] === 16,
        `url=${imgUrl} 尺寸=${dims && dims.join("x")}`
      );

      const blobUrl = await Axon.TestController.asset_blob(1_000_000);
      const t0 = performance.now();
      const buf = await (await fetch(blobUrl)).arrayBuffer();
      record(
        "asset/fetch",
        buf.byteLength === 1_000_000,
        `1MB fetch ${buf.byteLength} 字节，${Math.round(performance.now() - t0)}ms`
      );

      const txtUrl = await Axon.TestController.asset_text_file();
      const txt = await (await fetch(txtUrl)).text();
      record("asset/file", txt === "hello from disk", `读回 ${JSON.stringify(txt)}`);

      const before = await Axon.TestController.asset_count();
      const released = await Axon.TestController.asset_release(imgUrl);
      const after = await Axon.TestController.asset_count();
      let status = 0;
      try {
        status = (await fetch(imgUrl)).status;
      } catch (err) {
        status = -1;
      }
      record(
        "asset/release",
        released === true && after === before - 1 && status !== 200,
        `释放后 count ${before}→${after}，再取 status=${status}`
      );
    }

    if (!(window.__axonSkipPrefixes || []).some((p) => "js2py/batch".startsWith(p))) {
    /* 19. 同一轮事件循环里的 200 个调用合成一条消息发过去（请求合并） */
    {
      const t0 = performance.now();
      const vals = await Promise.all(
        Array.from({ length: 200 }, (_, i) => Axon.TestController.add(i, 0))
      );
      const ms = performance.now() - t0;
      record(
        "js2py/batch_same_tick",
        vals.length === 200 && vals[0] === 0 && vals[199] === 199,
        `${vals.length} 个，${ms.toFixed(0)}ms`
      );
    }
    /* 20. 批量里混一个失败：只有那一条 reject，其它照常 resolve */
    {
      const settled = await Promise.allSettled([
        Axon.TestController.add(1, 1),
        Axon.TestController.boom(),
        Axon.TestController.add(2, 2),
      ]);
      record(
        "js2py/batch_error_isolated",
        settled[0].status === "fulfilled" &&
          settled[0].value === 2 &&
          settled[1].status === "rejected" &&
          settled[2].status === "fulfilled" &&
          settled[2].value === 4,
        settled.map((x) => x.status).join(",")
      );
    }
    /* 21. 回包合并后，单条调用仍然各自 settle（顺序无关） */
    {
      const [a, b] = await Promise.all([
        Axon.TestController.async_echo("a"),
        Axon.TestController.async_echo("b"),
      ]);
      record("js2py/batch_two_async", a === "a:async" && b === "b:async", `${a},${b}`);
    }

    } else {
      for (const n of ["js2py/batch_same_tick","js2py/batch_error_isolated","js2py/order_independent"])
        record(n, true, "宿主暂未适配批量请求合并（门控）", { skip: true });
    }

    /* 18. 已经发过 loadFinished */
    record("event/loadFinished", events.loadFinished >= 1, `count=${events.loadFinished}`);
    for (const message of window.__errors) record("js/error", false, message);

    /* 18b. 宿主专属检查：宿主页通过 window.__axonHostChecks 补充自身能力的断言 */
    if (typeof window.__axonHostChecks === "function") {
      try {
        const extra = await Promise.resolve(window.__axonHostChecks());
        for (const r of extra || []) record(r.name, r.ok, r.detail, r.opts);
      } catch (e) {
        record("host/checks", false, String((e && e.message ? e.message + "\n" : "") + (e && e.stack ? e.stack : e)));
      }
    }

    window.__done = true;
    return results;
  };

  window.addEventListener("load", () => {
    window.__runTests().catch((err) => {
      record("fatal", false, String((err && err.message ? err.message + "\n" : "") + (err && err.stack ? err.stack : err)));
      window.__done = true;
    });
  });
})();
