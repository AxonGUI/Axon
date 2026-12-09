#!/usr/bin/env node
// 把控制器打包成单文件可执行（Node SEA），产物用法等价于 `go build` 出来的二进制：
// 宿主不再需要目标机器装 node，直接 RemoteController("Echo", "./dist/sea/echo", [])。
//
// 用法：
//   node build-sea.mjs --entry echo.mjs --out dist/sea/echo
//   node build-sea.mjs --entry multi.mjs --out dist/sea/multi
//
// 依赖：
//   - esbuild（优先用仓库 core-js/node_modules/.bin/esbuild，也可 --esbuild 指定）
//   - postject（npx 拉取，首次需要网络；可用 --postject-bin 指定本地可执行）
//
// 平台：Linux / macOS / Windows。macOS 会对产物重新做 ad-hoc 签名（注入后原签名失效）。

import { execFileSync } from "node:child_process";
import { existsSync, copyFileSync, chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "../..");
const FUSE = "NODE_SEA_BLOB";

function die(message) {
  console.error(`build-sea: ${message}`);
  process.exit(1);
}

function parseArgs(argv) {
  const out = { entry: "", out: "", esbuild: "", postjectBin: "", keep: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--entry") out.entry = argv[++i] ?? "";
    else if (arg === "--out") out.out = argv[++i] ?? "";
    else if (arg === "--esbuild") out.esbuild = argv[++i] ?? "";
    else if (arg === "--postject-bin") out.postjectBin = argv[++i] ?? "";
    else if (arg === "--keep") out.keep = true;
    else die(`未知参数 ${arg}`);
  }
  if (!out.entry || !out.out) die("需要 --entry <入口.mjs> 与 --out <产物路径>");
  out.entry = resolve(out.entry);
  out.out = resolve(out.out);
  if (!existsSync(out.entry)) die(`入口不存在: ${out.entry}`);
  return out;
}

function findEsbuild(explicit) {
  if (explicit) return explicit;
  if (process.env.AXON_ESBUILD) return process.env.AXON_ESBUILD;
  const candidates = [
    join(REPO, "core-js", "node_modules", ".bin", "esbuild"),
    join(REPO, "core-js", "node_modules", "esbuild", "bin", "esbuild"),
  ];
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  die("找不到 esbuild：用 --esbuild 指定，或在 core-js 下 npm install（Vite 会带一份）");
}

function run(cmd, args, opts = {}) {
  execFileSync(cmd, args, { stdio: ["ignore", "inherit", "inherit"], ...opts });
}

function signatureReset(binary) {
  if (process.platform !== "darwin") return;
  try {
    run("codesign", ["--remove-signature", binary]);
  } catch {
    // 未签名或没有 codesign：注入后统一 ad-hoc 签一次即可
  }
}

function signatureRestore(binary) {
  if (process.platform !== "darwin") return;
  run("codesign", ["--sign", "-", binary]);
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  const esbuild = findEsbuild(opts.esbuild);
  const work = mkdtempSync(join(tmpdir(), "axon-sea-"));
  const bundle = join(work, "bundle.cjs");
  const blob = join(work, "sea.blob");
  const config = join(work, "sea-config.json");

  console.log(`[1/4] bundle ${basename(opts.entry)} → ESM 单文件`);
  run(esbuild, [
    opts.entry,
    "--bundle",
    "--format=cjs",
    "--platform=node",
    "--target=node18",
    "--outfile=" + bundle,
    "--keep-names",
    "--log-level=error",
  ]);

  console.log("[2/4] 生成 SEA blob");
  const seaConfig = {
    main: bundle,
    output: blob,
    disableExperimentalSEAWarning: true,
  };
  writeFileSync(config, JSON.stringify(seaConfig));
  run(process.execPath, ["--experimental-sea-config", config]);

  console.log("[3/4] 复制 node 运行时并注入 blob");
  mkdirSync(dirname(opts.out), { recursive: true });
  copyFileSync(process.execPath, opts.out);
  signatureReset(opts.out);
  // sentinel fuse 必须与 node 二进制里的那串一致（见 Node 文档：--sentinel-fuse NODE_SEA_FUSE_…）
  const nodeBytes = readFileSync(process.execPath);
  const fuseMatch = /NODE_SEA_FUSE_[a-f0-9]+/.exec(nodeBytes.toString("latin1"));
  if (!fuseMatch) die("在 node 二进制里找不到 NODE_SEA_FUSE 串，无法注入");
  const postjectArgs = [opts.out, "NODE_SEA_BLOB", blob, "--sentinel-fuse", fuseMatch[0]];
  if (opts.postjectBin) {
    run(opts.postjectBin, postjectArgs);
  } else {
    run("npx", ["--yes", "postject@1.0.0-alpha.6", ...postjectArgs]);
  }
  signatureRestore(opts.out);
  chmodSync(opts.out, 0o755);

  console.log(`[4/4] 完成: ${opts.out} (${(statSync(opts.out).size / 1024 / 1024).toFixed(1)} MB)`);
  if (!opts.keep) rmSync(work, { recursive: true, force: true });
  else console.log(`临时目录保留在 ${work}`);
}

main();
