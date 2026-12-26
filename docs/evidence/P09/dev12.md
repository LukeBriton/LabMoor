# dev12 本机离线候选 · 2026-12-26 UTC

**candidate-released（仅本机）。** controller/1，local-cpu，schema 8005。
冻结提交 `6ce856d6fc28486e4cdc598bc5b5211ed90db11e`，分支 `candidate/p08-local`。
14:23 UTC 同步 origin/main 仍为 `75906a4`。GitHub 仍是 public，未推送、
打标签、上传或启动托管 CI。实验室访问与生产修改均为 0。

## 试用与交接

Windows 上直接使用 `dist/Try-dev12-6ce856d/App/Open-LabMoor.cmd`。
另一个入口 `Manage-LabMoor.cmd` 可在不启动后台的情况下查看服务和安装、
备份已停机的合成根、校验或预演恢复。交付前为空且已停机。关页和关闭维护窗口
均不停机。需要停机时在维护窗口选择「停止服务」，或在试用目录运行
`.\App\Scripts\python.exe -I -B .\App\workbench.py --stop`，再用
`--status` 确认。其他机器使用 `dist/candidate-6ce856d` 内的 ZIP 另装。
需要 Python 3.11+、venv 与支持 --python 的 pip，维护窗口另需可用的 Tk 和显示。

- dev11 和 dev12 [同根切换](../P08/same-schema.md)保留既有权限。用原应用暂停、
  停机并备份，确认身份后再切换。原 CLI 仍可能操作同根另一构建，避免混用。
  [新根恢复](../../30-controller-backup.md)则撤销原权限并阻断旧排队项。
- 研究模式修复[过期调查的预留显示](../P06/stale-holds.md)。旧 Runner 无须升级。
  生产安装、控制根和活动任务继续由原应用管理。不自动迁移或切换。
- `dist/preview-6ce856d` 有五张本机合成预览，分别为 service、online、backup、
  restore 和 restored。未纳入 Git 或分发包。使用独立安装，未读取其他窗口。

## 构建与核验

构建命令为 `python -I -B -X utf8 tools/build-candidate.py --commit 6ce856d6fc28486e4cdc598bc5b5211ed90db11e --dest dist/candidate-6ce856d`。
Windows Python 3.13.7，build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
Git 单独导出，核对源码、RECORD、文档、样例、历史 Runner 和归档清单。
wheel 254 项，sdist 458 项。以下为本次 SHA-256。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev12-offline.zip | `c86bb9840731cc833393c5052b20b4637f4d275e03c7e55e955d58e5bfcfbaee` |
| labmoor-0.1.0.dev12-py3-none-any.whl | `8b34dbfe17c89590910bf90604988a527ac457ba8d0c77bd7e28005746d65983` |
| labmoor-0.1.0.dev12.tar.gz | `ccde1f04e20d0371bb1df07e4a6004eb00518238e047c3c2caecd97608811394` |
| 代码及静态资源 | `ce9cce4b3e3d494314436ce0098ceff122a39ec4d5b23982c61f2eb69f84f6f8` |
| 内置分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

从该提交导出独立副本，pytest 9.2.0，关闭插件自动加载，运行
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`。
三组均退出 0。Windows 跳过平台和环境相关检查。WSL 主组排除下列独立组，
另跳过 5 项 Tk 和 3 项 Windows 专用测试。

| 测试组 | 通过 | 跳过 | 另计子测试通过 | 时间 |
|---|---:|---:|---:|---:|
| Windows Python 3.13.7，-I | 2625 | 108 | 118 | 1254.38 s |
| 非 root WSL Ubuntu 24.04 Python 3.12.3 主组 | 2709 | 8 | 129 | 962.83 s |
| WSL -I 隔离组，test_gate_e、test_gate_f、test_snapshot_linux | 16 | 0 | — | 105.93 s |

`ruff check .`、`ruff format --check .`（681 文件）、`mypy src`（208 模块）、
`npm run build`（24 项资源）、旧工作台 `npm test` 均通过。
Node 22.18.0，Chromium 141.0.7390.37。

## 安装版闭环

| 场景 | 通过的范围 |
|---|---|
| S1、S7 | ZIP 13 项及内部摘要核对，运行 Install-LabMoor.cmd、--check、--no-open、--status、--stop。两端用 --local-cpu --initialize 另装，覆盖 Unicode、空格与 &。WSL 另查诊断 |
| S2、S3 | `node tools/controller-browser.mjs` 完成 4 次配对、16 项 55 轮、12 项对比、关页后继续、独立续算至 200 轮、封存与导出、重启、优先级冲突、暂缓和排空、第 128 次调整。桌面和 390 px 均通过 |
| S4 | `node tools/check-controller-mixed.mjs --require-wheel --expiry` 实测 4 客户端、4 次配对、4 项任务、344 条进度、原范围内 291 事件，含 60 秒真实到期、竞争、撤销与单计划委托。两端 `tools/check-controller-mcp.py --require-wheel` 均为 4 进程、4 项、32 事件。Windows 另加 --codex，确认 9 与 8 工具，多跑 1 项。`tools/check-codex.py --legacy` 核对 2、22、5 工具。未调用模型 |
| S5 本机部分 | 两端 `tools/check-controller-series.py --require-wheel` 实测 1 MiB、22 段、断点续传和核验导出。Windows `node tools/measurements-browser.mjs --require-wheel` 验证 6 文件、原行、丢回执、暂停、重启和手机操作。另用安装测试副本跑 check-storage-numbers.mjs 和 check-stale-holds.mjs，覆盖 1 B 边界与过期备选。回环 SSH 见[前次验证](../P08/local-transfer.md) |
| S6 | 两端 `tools/check-controller-upgrade.py` 传 dev7–11 wheel 和 --candidate-wheel、--candidate-sha256。前四版双向直启拒绝，dev11 停机后可双向切换，构建不符时维护窗口不控制在线服务。均做两次异地恢复，原件不变，保留审批消费、排程、报告 JSON/CSV、五种指标状态、已收片段与续传。浏览器另跑 --restore-dev7 至 --restore-dev10 |
| 旧研究共存 | Windows `tools/check-coexistence.py` 实装 dev6 与 dev12，双向核对同一 Attempt、单发送围栏、512 KiB 日志、32 MiB 对象、预算、撤销及未来格式拒绝。限合成数据 |

[桌面验证工具](../P08/maintenance-desktop.md)在 Windows 安装版加 `--require-wheel`
通过，含实际 Tk 8.6.15 控件、模式冲突、实例变化、备份过期、预演和恢复。另用一份
新安装经 `workbench.py --manage` 进入原绑定，核对 wheel 和 6 个暂停排队项。
本地测试驱动将窗口置于屏外、代答确认框并驱动按钮。启动、停止、导出、核验、
预演和实际恢复均通过，新根为 STOPPED / PAUSED，6 项全部 BLOCKED。未手测原生
文件对话框、辅助阅读器或显示器缩放。WSL 无 Tk，`--expect-unavailable` 及 POSIX
维护入口明确拒绝，CLI 状态仍为 STOPPED。未验证真实数据、GPU、远程部署或生产升级。
