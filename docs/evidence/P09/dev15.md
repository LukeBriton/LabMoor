# dev15 本机离线候选 · 2026-12-27 UTC

**candidate-released（本机）。** controller/1、local-cpu，结构 8007。
冻结源码 `2ba4617eab7ddd93fffa70addac11d154b715912`。在独立 `candidate/dev15`
检出中补充本记录并修正一条浏览器状态断言，安装包、应用源码和静态文件保持冻结内容。
验证只使用临时合成控制根。无现场访问、生产改动、真实 GPU、外部模型或托管 CI 结果。

## 使用与共存

Windows 的独立试用入口是 `dist/Try-dev15-2ba4617/App/Open-LabMoor.cmd`，
维护入口为同目录 `Manage-LabMoor.cmd`。交付时 STOPPED，零任务。关闭网页后服务仍运行，
请从维护窗口停机，或在试用目录使用 `.\App\Scripts\python.exe -I -B .\App\workbench.py --stop`
并用 `--status` 核对。另装时从 `dist/candidate-2ba4617` 取 ZIP 并[核对安装](../../27-local-controller.md)。

按[送审示例](../../34-plan-review.md)起草、请求审阅、复核决定版本。只需助手提出方案时选
`prepare`，有意给予项目执行权时才选 `execute`。批准 300 秒内可消费一次。
拒绝或撤回永久关闭原计划，之后需要另建草稿。已入队的任务须另行处理取消。
`dist/preview-2ba4617` 的 8 张合成图包括 `local-review-inbox.png`、
`local-review-withdraw-mobile.png` 及 `local-review-expired-confirmation.png`。

[原根升级](../../30-controller-backup.md)需要维护窗口。dev7 至 dev14 停机备份并恢复至新根。
已关闭计划保留关闭，已送审仍待审。原批准重置，原授权撤销，排队项阻断。
恢复后控制器停止，启动后调度暂停。其他科研会话继续用原安装和原研究根。
dev15 不直接接管旧根或更换 SSH Runner。另见[同一绑定的 3.1 存储核算](../P06/accounting-invariants.md)。

## 构建与证据

用 `python -I -B -X utf8 tools/build-candidate.py --commit 2ba4617eab7ddd93fffa70addac11d154b715912 --dest dist/candidate-2ba4617`
独立导出 Git 内容。Windows Python 3.13.7，build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
wheel 262 项，sdist 484 项。以下为 SHA-256。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev15-offline.zip | `c8145b95bc03ec5efb5dfd8e40ceae3a1b7b75a1270920b04c7997718fe10980` |
| labmoor-0.1.0.dev15-py3-none-any.whl | `c9ea660577efdbc8ae76c0f47cb9c78c5971641db6d7bfb4737ea51b409f2cbb` |
| labmoor-0.1.0.dev15.tar.gz | `cba298984b45d575f40b454508270330ebcd57a4f56f6e15f2eef2a434ebf522` |
| 代码及静态资源 | `951a253f11377e3d3f12a70e330dd443c6eba3ca8ee1a8eccd458cf10d294faf` |
| 内置分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

冻结副本使用 pytest 9.2.0，关闭插件自动发现，执行
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`。
WSL 主组排除 test_gate_e、test_gate_f、test_snapshot_linux，另以 -I 单独运行三文件。

| 平台 | 通过 | 跳过 | 另计子测试 | 时间 |
|---|---:|---:|---:|---:|
| Windows Python 3.13.7，-I | 2849 | 108 | 118 | 1645.91 s |
| 非 root WSL Ubuntu 24.04 Python 3.12.3 主组 | 2933 | 8 | 129 | 1369.07 s |
| WSL 隔离组 | 16 | 0 | — | 115.52 s |

复测检出执行 `ruff check .`、`ruff format --check .`（717 文件）、`mypy src`（215 模块）、
`npm run build`（25 项资源）与 `npm test` 均通过。Chromium 141.0.7390.37。

| 场景 | 实际通过范围 |
|---|---|
| S1、S7 | ZIP 清单 16 项，逐项核验。实际运行安装器、--check、--no-open、--status、--stop。Windows 及 WSL 各用 --local-cpu --initialize 另装，路径含中文、空格及 & |
| S2、S3 | 安装版 `node tools/controller-browser.mjs` 验证 4 次配对、16 项 55 轮、12 项比较、关页继续、重启、独立续算至 200 轮、封存报告、排队和排空。桌面和 390 px |
| S4 | `check-plan-review.mjs --require-wheel --expiry` 覆盖 15 项计划、3 次过时决定、真实等待 300 秒、重批与撤回。双端 `check-review-mcp.py --require-wheel` 两路客户端各轮共三项请求，拒绝、撤回、消费各一。实测 PowerShell 指南。另见[界面](../P08/review-ui.md)和[MCP](../P08/review-mcp.md) |
| S4 交错 | `check-controller-mixed.mjs --require-wheel --expiry` 四个客户端、4 任务、344 个进度、291 事件和 60 秒实际到期。双端 `check-controller-mcp.py --require-wheel` 四进程、4 任务。Windows --codex 核对 10、8 工具并另跑 1 项。旧接口 2、22、5 工具。报告授权独立测试含 22 份授权分页、撤销 |
| S5 | 双端指标接收 1 MiB 共 22 段，比较原件与恢复、导出。Windows 浏览器核对 22 文件、257 行、两种导出、丢失回执、窄屏与桌面。另测数值双副本、1 B 续传及过期候选。回环 SSH 沿用[前次独立证据](../P08/local-transfer.md) |
| S6 | 两端 `check-controller-upgrade.py` 传入 dev7 至 dev14 八个原版 wheel 与本版 wheel 和摘要。二次恢复后原任务、审批、排程、报告、授权历史及测量记录按原版本核对。核对 512 行比较和三种新决定。浏览器另验 --restore-dev7 至 --restore-dev14 |
| 原研究模式 | Windows `check-coexistence.py` 实装 dev6 与 dev15 双向校验同一 Attempt、一次发送围栏、512 KiB 日志、32 MiB 对象及 MCP 共享预算 |

**失败与修正。** 安装版浏览器主流程首次在丢失入队应答后沿用旧选择器
`[title=SUCCEEDED]`，没有命中新的计划状态。修正测试检查 `CONSUMED` 和“已入队”后，
在原安装版及全新合成根重跑完整流程通过。未修改产品或改动任务终态判据。
从冻结源码重跑这一测试时请使用此分支上的断言修订。Windows Tk 8.6.15 真实控件在隐藏窗口
核对冲突、停机、备份、预演与恢复。WSL 缺 Tk，拒绝维护窗口且 CLI 可用。
未手测系统文件对话框、读屏器或现场重接入。
