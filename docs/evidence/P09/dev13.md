# dev13 本机离线候选 · 2026-12-26 UTC

**candidate-released（仅本机）。** controller/1、local-cpu、8006。
冻结提交 `2d16e6776559c75551135b0b73a0da79bee000e6`，分支 `candidate/p08-local`。
15:00 UTC GitHub 仍为 public，未推送、打标签、上传或触发托管 CI。
同步后 origin/main 为 `75906a4`。本轮真实实验室访问、生产改动均为 0。

## 打开与停机

Windows 直接使用 `dist/Try-dev13-2d16e67/App/Open-LabMoor.cmd`。
交付前为空且已停机。另装使用 `dist/candidate-2d16e67` 的离线 ZIP，
先核对摘要再解压至新的本机私有目录。需要 Python 3.11+、venv、支持 --python 的 pip。
保留原研究应用、原根及凭据。关页不停止服务。使用 `App/Manage-LabMoor.cmd`
选择「停止服务」，或在试用目录用 `.\App\Scripts\python.exe -I -B .\App\workbench.py --stop`，
再用 `--status` 确认 STOPPED。维护窗口需要 Tk 和显示环境。

- 在「历史报告」选择已保存的报告，核对完整摘要、范围与期限后用「仅共享这份报告」。
  在「Agent 授权」找到该份记录，按[受托客户端](../../28-controller-mcp.md)配置
  `report`。它能查看所选报告的统计、学习曲线、同种子配对，不能访问项目列表、
  后续试验、原始指标文件或写操作。独立撤销会阻止后续访问，无法收回已披露资料。
- `dist/preview-2d16e67` 的 local-share-report、local-share-review-mobile
  和 local-share-second-page-mobile 三张 PNG 使用独立的合成试验根，未加入发行包。
- dev7 至 dev12 均须停机备份后[恢复到新根](../../30-controller-backup.md)。
  不就地升级。恢复结果处于 PAUSED，旧排队项被阻断，审批重置，旧授权关闭。
  绑定证据保留，凭据不转移。研究模式及原 Runner 合同不变。

## 构包与回归

构建命令为 `python -I -B -X utf8 tools/build-candidate.py --commit 2d16e6776559c75551135b0b73a0da79bee000e6 --dest dist/candidate-2d16e67`。
Windows Python 3.13.7，build 1.6.1、setuptools 84.2.1、wheel 0.48.0。
Git 单独导出，核对源码、RECORD、文档、样例、历史 Runner 和归档清单。
wheel 256 项，sdist 465 项。以下为本次 SHA-256。

| 对象 | 摘要 |
|---|---|
| LabMoor-0.1.0.dev13-offline.zip | `f6a0e8361ff8cc0a030b58b668ed82b2e739f573027b946bb4ab3eae47ce359e` |
| labmoor-0.1.0.dev13-py3-none-any.whl | `7b2398603c508daebdc4bf6ada2772b9b832a167a218fed457aeefdcaaf6f8f0` |
| labmoor-0.1.0.dev13.tar.gz | `0b897327a1cc6d6e397fcf2bdd639e6d14a5252055ea23be2edbdfcb10e645d4` |
| 代码及静态资源 | `eb031f628f4b17b88c081743c720fd912432c80dee659dd7eaf96aa51d2ae1da` |
| 内置分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

从冻结提交另行导出，pytest 9.2.0，关闭插件自动加载，执行
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`。
三个测试组均退出 0。WSL 主组排除隔离组，另跳过 5 项 Tk 和 3 项 Windows 专用测试。

| 组别 | 通过 | 跳过 | 另计子测试通过 | 时间 |
|---|---:|---:|---:|---:|
| Windows Python 3.13.7，-I | 2717 | 108 | 118 | 1537.80 s |
| 非 root WSL Ubuntu 24.04 Python 3.12.3 | 2801 | 8 | 129 | 1209.29 s |
| WSL -I，test_gate_e、test_gate_f、test_snapshot_linux | 16 | 0 | — | 110.37 s |

`ruff check .`、`ruff format --check .`（692 文件）、`mypy src`（210 模块）、
`npm run build`（24 项资源）及旧工作台 `npm test` 全部通过。
Node 22.18.0、Chromium 141.0.7390.37。未将平台跳过项计入通过。

## 安装版闭环

| 场景 | 实际通过范围 |
|---|---|
| S1、S7 | ZIP 13 项逐项核对。运行 Install-LabMoor.cmd、--check、--no-open、--status、--stop。双端另用 --local-cpu --initialize 安装，含中文、空格与 &。另验 WSL 诊断 |
| S2、S3 | Windows `node tools/controller-browser.mjs`，四次配对、16 项 55 轮、12 项比较、关页继续、重启、续算至 200 轮、报告保存与导出、队列冲突、暂缓和排空，桌面与 390 px 均通过 |
| S4 报告 | 两端 `tools/check-report-mcp.py --require-wheel`，两个独立 stdio 客户端、两份报告、5 项成功和 1 项取消。Windows 加 --codex 确认只见 4 项工具。Windows `node tools/check-report-share.mjs --require-wheel` 验证 22 份授权分两页、取消签发、独立撤销、CLI 并发撤销和刷新。详见[数值](../P08/report-share-values.md)、[客户端](../P08/report-share-mcp.md)及[交互](../P08/report-share-ui.md) |
| S4 多客户端 | Windows `node tools/check-controller-mixed.mjs --require-wheel --expiry`，4 客户端、4 次配对、4 项任务、344 条进度、原范围 291 事件，含 60 秒实际到期和单计划委托。两端 `tools/check-controller-mcp.py --require-wheel` 为 4 个进程、4 项任务、32 事件。Windows 加 --codex 验 9 与 8 工具并另跑 1 项。旧接口 `tools/check-codex.py --legacy` 核对 2、22、5 工具。未调用模型 |
| S5 本机 | 双端 `tools/check-controller-series.py --require-wheel`，1 MiB 22 段，含续传、取消和导出。Windows `node tools/measurements-browser.mjs --require-wheel`，6 文件、回执丢失、原行、重启和手机交互。另用安装测试副本跑 check-storage-numbers.mjs 及 check-stale-holds.mjs，覆盖 1 B 边界和过期备选。回环 SSH 使用[前次证据](../P08/local-transfer.md) |
| S6 | 双端 `tools/check-controller-upgrade.py` 传 dev7 至 dev12 六份旧 wheel、--candidate-wheel 和 --candidate-sha256，各做两次新根恢复。双向直启拒绝，原根不变，报告 JSON/CSV、计划消费、排程、五类资料及授权历史复核。dev11、dev12 的 49,152 字节前缀明确续传后导出一致。浏览器另验 --restore-dev7 至 --restore-dev12 |
| 旧研究兼容 | Windows `tools/check-coexistence.py` dev6 与 dev13 双向实装，核对同一 Attempt、一次发送围栏、512 KiB 日志、32 MiB 对象、MCP 预算、撤销和未来格式拒绝。限本机合成资料 |

Windows `tools/check-controller-desktop.py --require-wheel` 驱动隐藏的 Tk 8.6.15 控件，
覆盖模式冲突、实例变化、备份过期、预演与恢复。WSL 无 Tk，
`--expect-unavailable` 及 POSIX 入口明确拒绝，状态仍为 STOPPED。
未手测原生对话框、辅助阅读器或缩放。没有真实 GPU、研究任务、生产切换或现场资格。
