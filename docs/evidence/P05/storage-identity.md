# P05 · 重启后的别名与留存核算

2026-12-26，基线 `136b84e`。[ADR-0052](../../adr/0052-storage-identity.md) 的本机候选。
未改远端程序、协议、站点额度或历史凭据。

## 复现

合成两个入口，地址不同但启动标识一致。第二个入口上限为 3 GiB，并已有一笔留存测量。
只给第一个入口在模拟重启后办理新的独立部署。原实现中该入口只计两笔安装，
恢复默认 100 GiB 且已核算的作业数降为零。修复后两个入口显示 3 GiB 和同一笔留存，
总费用只增加新安装的归档与 64 KiB。余额不足时，新计划仍被拦下。

另一例在生成计划后更新部署的留存测量。旧版发送时才拦下，工作台与批准预览仍展示
原余额。现在同一快照复核所有相关候选，过期的余额不能继续批准，不改写原计划。

| 需求 | 证据 |
|---|---|
| R04、R07、R14 | `test_research_queue_counts.py` 检查占用变化、旧确认与新批准、独立节点、损坏记录和多计划只读取一次。实际发送仍分别复核 |
| R13、R19 | `test_research_storage_budget.py` 复现重新准入、共用低限额、政策重设、测量只扣一次、多次重启、无关节点及计算资源独立 |
| R20、R23 | 工作台、CLI、授权与计划一致。原根只读校验六份部署的存储总量与余额关系，其中三份为早期格式。未导出原始值 |
| R21、R24、R28 | 检查部署遗失、主体不符、重复和缺失的安装审计。早期 3.1 分别用原端点或经审核历史计划补足容量组。无调查时仍检查已知费用 |

不能据此推断站点真实余量。名称复用可能保留原费用。无法核实的部署不会按空白计费。
测试均使用既有本机环境与合成对端，未运行实机实验。提案等待维护者审阅。

## 测试与清单

`python -m pytest -q` 运行以下 13 份文件。在 Windows Python 3.13.7 独立临时目录
通过 256 项、跳过 3 项，用时 116.36 秒。相同暂存版本导出到本机 WSL Ubuntu 24.04
非 root Python 3.12.3 后，259 项全部通过，用时 73.77 秒。

```text
tests/test_research_storage_budget.py
tests/test_research_budget.py
tests/test_research_limits.py
tests/test_research_usage.py
tests/test_research_readmission.py
tests/test_research_readmission_cli.py
tests/test_research_verification.py
tests/test_research_queue_counts.py
tests/test_research_views.py
tests/test_research_concurrent_views.py
tests/test_research_actions.py
tests/test_research_control.py
tests/test_research_storage.py
```

首次整合时，两条已提交作业的重复打开路径把已有作业自身的费用当作新变化，
另有一条用例依赖原来的 3.1 准入检查入口。已修正并重跑。只有 run、plan、attempt
三项完全相同的已记录作业可以返回原状态，原提交不会重投。
`python -m ruff check .`、`python -m ruff format --check .`、
`python -m mypy src`、`git diff --cached --check` 通过，格式覆盖 556 份文件、
类型检查覆盖 176 份源码。

下列为 `git status --short --branch --untracked-files=all`。本批只含已暂存路径。

```text
## main...origin/main
M  FILES.md
M  docs/23-research-workbench.md
A  docs/adr/0052-storage-identity.md
M  docs/adr/README.md
A  docs/evidence/P05/storage-identity.md
M  docs/status.md
M  src/labmoor/research/access.py
M  src/labmoor/research/deployment.py
M  src/labmoor/research/limits.py
M  src/labmoor/research/planning.py
M  src/labmoor/research/readmission.py
M  src/labmoor/research/storage_budget.py
M  src/labmoor/research/verification.py
M  src/labmoor/research/views.py
M  tests/test_research_queue_counts.py
M  tests/test_research_storage_budget.py
?? docs/adr/0053-storage-breakdown.md
```
