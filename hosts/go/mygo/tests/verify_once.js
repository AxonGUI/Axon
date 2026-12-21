// 宿主验收回归（AXON_VERIFY=1 + AXON_VERIFY_JS=本文件）：
// 同一文档里 VERIFY_SCRIPT 只该启动一个验证循环，只调用一次 __axonVerify。
// 之前 Windows 上同 URL 导航会让 on_page_load(Finished) 再触发一次，脚本被注入两遍、
// 两个轮询并发调用 __axonVerify：这里第二次调用会让第一次返回 false（VERIFY FAIL）。
window.__axonVerifyCalls = 0;
window.__axonVerify = () =>
  new Promise((resolve) => {
    window.__axonVerifyCalls += 1;
    const first = window.__axonVerifyCalls === 1;
    setTimeout(() => resolve(first), 1500);
  });
