# P05 · 原尝试核销证据的离线复核

2026-12-26。范围见 [ADR-0050](../../adr/0050-reconciliation-evidence.md)。
本轮从 `aa38531` 开始，初始 `git status --short --branch --untracked-files=all`
对应[上轮收尾清单](handshake-absence.md)中的 26 个路径。按维护者要求拆分历史修改，
提交时间取各自验证记录最后保存的北京时间。用原记录中的 wheel 摘要和包内源码比对分界。

| 历史提交 | 时间（UTC+8） | 本轮隔离复查 |
|---|---|---|
| `b297485` | 2026-12-24 00:55:35 | `git archive` 导出后确认模块来自该副本，拒绝测试 24 项通过 |
| `9b44f66` | 2026-12-24 02:52:04 | 合并后的原工作树运行拒绝、握手中断、站点检查、访问和动作测试，90 项通过，1 项跳过 |

两个提交后 `git status --short --branch --untracked-files=all` 为
`## main...origin/main [ahead 2]`。此前现场结果仅见原记录，本轮不重做现场操作。

## 需求与回归

| 需求 | 用例和证据 |
|---|---|
| R04、R07、R14 | `test_research_refusals.py` 用模拟的完整状态请求替换直接设置错误。未完成、缺失、错误端点、冲突回复和审计乱序均保留预留。相同失败再发生一次也使旧确认失效。核销没有再次发送 |
| R13、R19 | `test_research_absence.py` 覆盖未来撤销、倒退与超前的撤销审计、过期和再次检查。固定 v1 程序摘要，不改变 Runner。两类核销均保持保守存储计费 |
| R20、R23 | `test_capabilities.py` 列出读写格式。详情只显示核销标记，无原始凭据。`tools/workbench-browser.mjs` 使用隔离合成详情，验证三种提示及普通有回执拒绝、未决两组对照 |
| R21、R24、R28 | `test_research_verification.py` 核对签发记录唯一性与时间，`test_research_readmission.py` 验证两类凭据在归档后丢失均会阻止重新准入。合成 v1 复核前后保存格式一致 |

在修复前，重复失败仍可使用旧确认、缺少真实状态调用、缺少状态日志、未来撤销和
审计时间倒退或超前均已复现。复核时仅用 `offline.view` 在原根查询两条旧版核销的
关联证据，`PRAGMA query_only=1`，两条均通过候选版归档复核。没有导出私有值。

## 限制

仅本机单写者和保留完整原始证据的场景。归档 v1 复核需扫描有界传输日志。
没有完整凭据时停止，不修补旧账。独立测试不代表实际硬件或网络资格。
未切换现用应用、连接计算节点、重新准入、提交实验或改变原站点额度。提案待维护者审阅。

## Windows 验证与本批文件

使用仓库开发环境 Python 3.13.7、pytest 9.2.0。并发测试共用临时根时遇到目录被清理，
随后按进程分配独立的 `--basetemp` 完整重跑。初版乱序夹具同时破坏了运行记录，
改为只交换预检完成和发送栅栏的先后，确认单独核对两份历史仍无法发现该问题。

- `python -I -B -X utf8 -m pytest -q` 指定 `tests/test_capabilities.py` 和
  `tests/test_research_{refusals,absence,absence_site,access,actions,verification,readmission,readmission_cli}.py`
  展开的八个文件。231 项通过，1 项 Linux 专用跳过，用时 110.85 秒。
- 对暂存源码导出副本运行 `python -m ruff check .`、`python -m ruff format --check .`、
  `python -m mypy src` 均通过。550 份 Python 文件的格式与 175 份源码的类型检查通过。
- `npm.cmd run build` 检查 TypeScript、19 份资源和模块图，`npm.cmd test` 在本机
  Chromium 141.0.7390.37 通过桌面与移动宽度流程。`git diff --cached --check` 通过。

下列为 `git status --short --branch --untracked-files=all`。本批仅含左栏已暂存路径。
其余为并行的备份和节点存储测试，分别验证和提交。

```text
## main...origin/main [ahead 2]
M  FILES.md
M  docs/23-research-workbench.md
M  docs/26-version-coexistence.md
A  docs/adr/0050-reconciliation-evidence.md
M  docs/adr/README.md
A  docs/evidence/P05/reconciliation-evidence.md
M  docs/status.md
M  src/labmoor/capabilities.py
M  src/labmoor/research/absence.py
M  src/labmoor/research/absence_evidence.py
 M src/labmoor/research/backup.py
M  src/labmoor/research/readmission.py
M  src/labmoor/research/refusals.py
M  src/labmoor/research/verification.py
M  src/labmoor/research/views.py
M  src/labmoor/workbench/static/app.js
M  src/labmoor/workbench/static/common.js
M  src/labmoor/workbench/static/experiments.js
M  tests/test_capabilities.py
M  tests/test_research_absence.py
 M tests/test_research_backup.py
M  tests/test_research_readmission.py
M  tests/test_research_refusals.py
 M tests/test_research_storage_budget.py
M  tests/test_research_verification.py
M  tools/workbench-browser.mjs
M  tools/workbench.d.ts
?? docs/adr/0051-offline-settlement.md
?? src/labmoor/research/backup_settlement.py
?? tests/test_research_backup_settlement.py
```
