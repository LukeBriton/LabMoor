# dev14 本机离线候选 · 2026-12-26 UTC

**candidate-released（本机）。** `candidate/p08-local`，
冻结提交 `0d90a279f4cbd4bb6ba750e22e9f0b33ffe99399`。controller/1、local-cpu、8006。
15:33 UTC 复查 origin/main 为 `75906a4`，GitHub 仍为 public。
未推送、打标签、上传或启动托管 CI。真实实验室访问和生产改动均为 0。

## 使用入口

- Windows 试用 `dist/Try-dev14-0d90a27/App/Open-LabMoor.cmd`。交付前为空且 STOPPED。
  关闭页面不停止后台。使用同目录 `Manage-LabMoor.cmd` 停机，或从试用目录运行
  `.\App\Scripts\python.exe -I -B .\App\workbench.py --stop` 后用 `--status` 确认。
  其他机器从 `dist/candidate-0d90a27` 的 ZIP [独立安装](../../27-local-controller.md)。
- 无需先创建项目。在「指标文件」导入包内两份手工 CSV，打开第一份，选择「按步比较」，
  片段 0、val、F1。共 7 行，其中 3 行两侧有值。核对[示例和导出](../../33-measurement-comparison.md)。
  仅操作员可读取。浏览器专项另有一对 8 行稀疏数据，勿混作同一例。
- `dist/preview-0d90a27` 下 12 张 PNG 来自独立安装的合成数据。重点为
  `local-alignment-sparse.png`、`local-alignment-rows-mobile.png` 和
  `local-alignment-sampled.png`。未纳入 Git 或发行包。
- dev13 可在旧应用暂停、停机、备份后另装应用并[核对身份切换](../../30-controller-backup.md)。
  同根保留未消费的决定与期限。新根恢复重置审批，撤销旧授权并阻断旧队列。
  dev7 至 dev12 只支持新根恢复。研究模式和生产安装继续用原控制根。不改 SSH Runner。

## 构建与回归

构建命令为 `python -I -B -X utf8 tools/build-candidate.py --commit 0d90a279f4cbd4bb6ba750e22e9f0b33ffe99399 --dest dist/candidate-0d90a27`。
Windows Python 3.13.7，build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
Git 单独导出，核对源码、RECORD、文档、样例、历史 Runner 和归档清单。
wheel 260 项，sdist 476 项。以下为本次 SHA-256。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev14-offline.zip | `a5bc32d8634150e8bbb83135006fc5c0c02380bcf92c323d98f1f0fae2761934` |
| labmoor-0.1.0.dev14-py3-none-any.whl | `3752d006446a3331b9222d558770b6de6ff7a44d927393aeb8f25c79a01a0b03` |
| labmoor-0.1.0.dev14.tar.gz | `93278a89e4f1d1761ed8e91dc48fa9e391d51e41d9729142827330c8d7ffe4dd` |
| 代码及静态资源 | `64554a8a31f5cf9db2c7c910330c8c9d6bbe46a225a734530d5f4afc44aedd55` |
| 内置分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

在冻结提交导出的独立目录以 pytest 9.2.0 关闭插件自动加载，运行
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`。
非 root WSL 主组排除隔离组，另跳过 5 项 Tk 和 3 项 Windows 测试。

| 组别 | 通过 | 跳过 | 另计子测试 | 时间 |
|---|---:|---:|---:|---:|
| Windows Python 3.13.7，-I | 2784 | 108 | 118 | 1504.63 s |
| 非 root WSL Ubuntu 24.04 Python 3.12.3 | 2868 | 8 | 129 | 1152.19 s |
| WSL -I 三个隔离文件，首次 | 15，另 1 项失败 | 0 | — | 112.00 s |
| WSL 同一冻结副本，完整隔离组重跑 | 16 | 0 | — | 102.19 s |

隔离组为 test_gate_e、test_gate_f、test_snapshot_linux。首次
`Workflow.test_qualification_pair` 看到首段 stdout 为 60 B，与完整的 60 B 相等，
未满足严格前缀。样例每秒输出一行，末行在退出前 1 秒已输出。首次结果无法证明中间
同步，未计通过。未改运行器或测试的同版重跑验证了部分读取、续传和完整内容。
后继开发副本将首项测试的观测窗口从 5 步增至 10 步，原断言保留，单项重复两次通过。
该后继验证不算入本版。

`ruff check .`、`ruff format --check .`（705 文件）、`mypy src`（213 模块）、
`npm run build`（25 项资源）和 `npm test` 通过。Node 22.18.0、
Chromium 141.0.7390.37。

## 安装版闭环

| 场景 | 实际通过范围 |
|---|---|
| S1、S7 | 15 项 ZIP 清单和文件逐项核对，运行 Install-LabMoor.cmd、--check、--no-open、--status、--stop。双端用 --local-cpu --initialize 另装，路径含 Unicode、空格和 &。WSL 检查诊断 |
| S2、S3 | Windows `node tools/controller-browser.mjs` 验证 4 次配对、16 项 55 轮、12 项比较、关页继续、重启、独立续算至 200 轮、封存报告、配对、排队冲突、暂缓及排空。桌面和 390 px 均通过 |
| S4 | Windows `node tools/check-controller-mixed.mjs --require-wheel --expiry` 验证 4 客户端、4 次配对、4 任务、344 进度、291 事件及 60 秒到期。两端 `tools/check-controller-mcp.py --require-wheel` 为 4 进程、4 任务、32 事件，Windows 加 --codex 核对 9、8 工具，另跑 1 项。旧接口 `tools/check-codex.py --legacy` 核对 2、22、5 工具。未调用模型 |
| S4 报告 | 双端 `tools/check-report-mcp.py --require-wheel` 两客户端、两份封存报告、5 项成功和 1 项取消。Windows --codex 核对 4 工具。另跑 check-report-share.mjs，含 22 份授权、两页、独立撤销及并发撤销 |
| S5 比较 | 双端 `tools/check-alignment.py --require-wheel` 两原件、8 行、3 差值、异地恢复及两组文件复核。Windows `node tools/check-alignment.mjs --require-wheel`，22 文件、257 行、两种导出、丢失写回执、窄屏和桌面。另见[数值](../P08/alignment-values.md)、[命令行](../P08/alignment-cli.md)与[交互](../P08/alignment-ui.md) |
| S5 接收与核算 | 双端 check-controller-series.py 1 MiB、22 段。Windows measurements-browser.mjs 验 6 文件、回执丢失、重启和原行核对。check-storage-numbers.mjs 与 check-stale-holds.mjs 在独立安装测试副本覆盖双副本、1 B 临界值及过期备选。回环 SSH 使用[前次证据](../P08/local-transfer.md) |
| S6 | 双端 `tools/check-controller-upgrade.py` 使用 dev7 至 dev13 七份旧 wheel、--candidate-wheel 与 --candidate-sha256。每个来源均二次恢复，核对计划、排程、检查点、报告、授权、测量片段及 512 行恢复后比较。dev13 双向停机切换和在线构建冲突验证通过。浏览器另验 --restore-dev7 至 --restore-dev13 |
| 旧研究共存 | Windows check-coexistence.py 双向实装 dev6 与 dev14，同一 Attempt、一次发送围栏、512 KiB 日志、32 MiB 对象、MCP 预算、撤销、未来格式拒绝 |

Windows `tools/check-controller-desktop.py --require-wheel` 通过，使用隐藏的 Tk 8.6.15
控件验证状态变化、替换、旧备份冲突、预演及恢复。未手测系统文件框、读屏器及缩放。
WSL 无 Tk，--expect-unavailable 与维护启动器拒绝并保持停止。没有托管 CI、
真实科研数据、GPU 效果、生产升级或现场重新接入证据。
