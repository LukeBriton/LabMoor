# dev10 本机离线候选 · 2026-12-26 UTC

**candidate-released（仅本机），controller/1，schema 8004。**
源码为 `5865865f06d80208de9058c8bdb4852a397700a3`，见[此周期记录](../P08/journal.md)及
[单计划委托](../../adr/0064-approved-plan-grant.md)、[配对统计](../../adr/0063-paired-report.md)。
13:17 UTC 复核 GitHub 仓库仍为 public，origin/main 为 `75906a4`，本地分支
`candidate/p08-local` 此提交领先 18、落后 0。仅在本机交付。无推送、标签、
托管任务或 GitHub 发布。实验室访问 0，生产改动 0，未更改历史 Runner。

- 已安装的空白试用目录为 `dist/Try-dev10-5865865`，交付时 STOPPED。
  双击 `App/Open-LabMoor.cmd` 启动。在试用目录运行
  `.\App\Scripts\python.exe -I -B .\App\workbench.py --status` 查询，
  换用 `--stop` 停止。不要与生产应用共用控制根。
- 离线文件在 `dist/candidate-5865865`。阅读包内 START-HERE.html。
  合成截图另存于 `dist/preview-5865865`，包含桌面和 390 CSS px 的配对报告、
  缺项、续算排除、恢复及授权范围界面。配对仅描述本次报告的样本，无显著性结论。
- 后台目标仅为独立 Python 子进程运行的内置合成分类器。旧版 SSH 研究保持原路径。
  除已核对的批准计划外，submit 受托人还可读取该项目。按独立项目划分可见范围。

## 构建与回归

执行 `python -I -B -X utf8 tools/build-candidate.py --commit 5865865f06d80208de9058c8bdb4852a397700a3 --dest dist/candidate-5865865`，
使用 Windows Python 3.13.7、build 1.6.1、setuptools 84.2.1、wheel 0.48.0，
从 Git 独立导出，核对 RECORD、wheel 245 项与 sdist 435 项。SHA-256 如下。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev10-offline.zip | `8d0bf24610c134ffac53f0f7708bb72eb3e73310343afc8d73a5dbcf264a95c1` |
| labmoor-0.1.0.dev10-py3-none-any.whl | `de3693638bfa6e9d352ad1b130c327c0752ed99e6107de9ea1ddd2e2e7b02a2b` |
| labmoor-0.1.0.dev10.tar.gz | `5ea2341d5e6850f3f808dae26084e89eb5efd76ef3060891620ef1177fa9e315` |
| 安装后代码和界面 | `c18109d335faf81dc006ac71f953eae6d08543632cabf473ffa05273d41115a2` |
| 合成分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

冻结导出使用 pytest 9.2.0，禁外部插件自动加载，
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`。
WSL 主组排除三个需单独隔离执行的文件。跳过项由平台条件决定。均退出 0。

| 环境 | 通过 | 跳过 | 另计子测试 | 用时 |
|---|---:|---:|---:|---:|
| Windows 3.13.7，-I | 2391 | 108 | 118 | 1177.36 s |
| 非 root WSL 3.12.3 主组 | 2480 | 3 | 129 | 893.65 s |
| 非 root WSL，-I，gate_e、gate_f、snapshot_linux | 16 | 0 | 0 | 101.68 s |

Windows 冻结树另跑 `ruff check .`、`ruff format --check .`（650 个文件）、
`mypy src`（200 个模块）、`npm run build`（23 项）和 `npm test`
（原研究工作台）均通过。安装场景使用新解释器与独立临时根，不复用试用根。

## 已安装产品闭环

| 场景 | 实测范围 |
|---|---|
| S1、S7 通过 | 离线 ZIP 11 项校验，Windows 包内 Install-LabMoor.cmd，另在 Windows 与非特权 WSL 测中文、空格和 & 路径的 --local-cpu 安装、--check、后台启动、状态、停止。空试用根停机，WSL 另查诊断 |
| S2、S3 通过合成流程 | Windows Chromium 141.0.7390.37，`node tools/controller-browser.mjs`，4 次配对，16 项各 55 轮，12 项比较，200 轮续算。含依赖、暂停、跨页进度、关闭重开、重放、冲突、排空及保留暂缓任务。报告核对正负、零、缺席、交换基线、下载和原始曲线 |
| S4 通过 | `node tools/check-controller-mixed.mjs --require-wheel --expiry`。GUI、CLI 与 4 个 stdio 进程，4 次配对，4 项任务，344 条进度，原范围内 291 事件。真实 60 s 过期、竞争、独立撤销、重启和限定计划。两系统 `tools/check-controller-mcp.py --require-wheel` 各 4 进程、4 项、32 事件。Windows 另加 --codex，隔离 Codex 0.177.4 核对 9 与 8 工具并完成额外 1 项，`tools/check-codex.py --legacy` 核对 2、22、5 工具。无在线模型请求 |
| S5 部分 | `node tools/check-storage-numbers.mjs --require-wheel` 独立安装测试环境，精确索引、双份计量与剩余 1 B 续传通过。为合成传输事件。[独立回环验证](../P08/local-transfer.md)对应前一周期。未访问实验室 |
| S6 通过所列范围 | Windows 与非 root WSL 均用 `tools/check-controller-upgrade.py --dev7-wheel … --dev8-wheel … --dev9-wheel … --candidate-wheel … --candidate-sha256 …`，三个旧版直启均双向拒绝，原根未改，预演和新根 PAUSED，原消费不丢，1 项阻断、1 审批复核、1 授权撤销。二次恢复保留计划绑定、撤销、JSON/CSV 和 3 或 4 条调度记录。支持续算的两版核对 3→5→7 前缀。浏览器另跑 --restore-dev7、--restore-dev8、--restore-dev9 |
| 旧研究共存通过所列范围 | Windows `tools/check-coexistence.py` 实际 dev6 与本版双向，一道发送围栏，原 Attempt，512 KiB 日志与 32 MiB 对象，检查 MCP 共享、撤销及未来格式拒绝。没有交替派发或真实网络 |

来源绑定、数字原义及明确拒绝见[配对细则](../P08/paired.md)和[浏览器专项](../P08/paired-browser.md)。
开发期短算例未采到进度的失败与修复记入[日志](../P08/journal.md)。本机结果不涵盖
GPU、跨机、来电自启、正式切换或托管 CI。后续开发另用新目录与新版本。
