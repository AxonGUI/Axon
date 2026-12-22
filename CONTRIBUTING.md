# 参与开发

<p align="center"><b>简体中文</b> · <a href="CONTRIBUTING.en.md">English</a></p>

这个项目把「Python 写后端、Web 写界面」的两侧做成两条同名 API，所以改动的验证
不是「能跑就行」，而是**两侧都要跑过真实通道**。

## 环境

```bash
git clone https://github.com/AxonGUI/Axon
cd Axon/hosts/python && uv sync --extra qt --extra dev   # Python 3.12 + PySide6 + dev
cd ../../core-js && npm ci               # 前端运行时
cd ../docs/web && npm ci              # 文档站（只在改文档时需要）
```

Linux 缺 `libxkbfile1` 会导致 `import axon` 直接失败：

```bash
sudo apt-get install -y libxkbfile1
```

## 三条验证命令（提交前都跑一遍）

```bash
hosts/python/.venv/bin/python hosts/python/tests/run_web_tests.py   # 真 QWebEngine 上的接口断言
docs/.venv/bin/python docs/verify_docs.py                  # 文档站 22 个可点示例（含英文页）
docs/verify_offline.py                                     # 纯网页形态（无 Python 后端）
```

改了 `core-js/lib/**` 还要：

```bash
cd core-js && npm run build    # 产物进仓库，dist/build-info.json 会跟着更新
```

`dist/build-info.json` 是源码指纹（`lib/**/*.ts` 的 sha256），CI 只校验它——不要手工改。

## 目录职责

| 目录 | 里面是什么 | 改动后要跑 |
| --- | --- | --- |
| `hosts/python/axon/` | Python 运行时（分发根）：通道、控制器、Store、事件与宿主适配层 | 验证台 |
| `core-js/lib/` | JS 运行时：Proxy 调用、事件、Store | 验证台 + `npm run build` |
| `docs/web/` | 文档站（VitePress），同一份产物两种形态 | `npm run docs:build` + 两个 verify |
| `template/` | `axon-gui init` 用的模板 | 生成一个项目并 `npm run build` |
| `docs/` | 文档站的 Python 控制器 + 打包成客户端 | 真桌面跑一次 exe |

## 风格

- Python 基础包不引第三方依赖；宿主依赖走 extras（`[qt]` / `[webview]`），开发用 `uv sync --extra qt --extra dev`。
- 对外接口改名/改语义要同时改：文档站对应页、`CHANGELOG.md` / `CHANGELOG.en.md`、验证台断言。
- 错误信息写清楚「谁找不到 / 期望什么」，用户看到的最后一个报错往往就是提示本身。

## 提交

`main` 有分支保护：**任何改动都必须经过 Pull Request**，包括维护者自己（管理员同样受限），
直接 `git push origin main` 会被拒。流程：

```bash
git switch -c fix/something
# ...改完，跑上面三条验证命令...
git push -u origin fix/something
```

然后开 PR（或用 `gh pr create` / API），CI 绿、描述里贴了验证命令与通过条数，再合并。

跨目录的改动请把验证结果贴进 PR 描述（命令 + 通过条数）。

## 发版

1. 改版本号：`hosts/python/pyproject.toml` **与 `core-js/package.json` 一起改**（Python 7.x 与 npm 3.x 成对），
   顺序是「改版本 → `cd core-js && npm run build` → 提交 `core-js/dist`」——`dist/build-info.json`
   记的是构建时的版本，先 build 后改版本会让 CI 的「前端类型与产物指纹」变红。另外改
   `docs/web/guide/quickstart.md` 与 `docs/web/en/guide/quickstart.md` 里的 wheel URL。
2. 写 `CHANGELOG.md` 与 `CHANGELOG.en.md`（把 `Unreleased` 挪成新版本号）。
3. **先把改动 PR 合并进 main，再在 main 上打 tag**（`git switch main && git pull` 之后
   `git tag -a v<版本> -m "Axon <版本>"`）。tag 打在 PR 分支上时，tag 的提交不在 main 的祖先链里，
   事后只能靠重写公开 tag 才能修正。push tag → `.github/workflows/release.yml` 产出
   Python 包 / npm 包 / Windows + Linux 客户端。
4. **PyPI**：需要在 PyPI 上给这个仓库配一次 Trusted Publisher
   （Publisher: GitHub → `AxonGUI/Axon` → workflow `publish-pypi.yml` → environment `pypi`），
   然后把该 workflow 顶部的 `release:` 触发打开。配好之前 `pip install axon-gui` 不可用，
   文档里用 Release 的 wheel 兜底。
5. 发完核对 Release 资产与「解压后双击 `AxonDocs/AxonDocs.exe`」这句是否还对。
