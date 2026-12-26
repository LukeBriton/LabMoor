# P05 · 当前部署的留存核算范围

2026-12-26，基线 `bd7c77a`。[ADR-0054](../../adr/0054-measurement-scope.md) 本机候选。

## 复现与覆盖

一条早期合法记录只有 `totals.attempts`。原节点页对缺少的 `groups` 枚举字段，
无法继续渲染。另一个案例有 129 条终态回执，原节点页在 Runner 已核验时仍允许
发起无法通过预览的核算。现在控制端返回可核实的统计、当前范围和阻断码。
查询沿用预算与节点页已读取的同批记录，不连接现场或再次重放作业。

| 需求 | 证据 |
|---|---|
| R01、R02、R20 | `test_research_measurement_scope.py` 检查早期统计、缺失分类、无效数量与多余私有字段。完整统计只输出固定分类及计数。CLI 和工作台显示相同的当前范围 |
| R04、R06、R07 | 已明确未发送、原控制端核实未受理、失联、只请求取消、身份变化分别与正式预览比较。已结束才可纳入，未决不会因检查而释放 |
| R13、R14、R19 | 合成两个共用节点的部署，预算共享、核算范围独立。对 127、128、129 条合成回执分别检查离线范围和预览边界，不截短列表 |
| R21、R23、R24 | 旧记录不抵扣。复测失败不声称核算成功，受损的测量审计不产生可用范围。独立正式预览与执行仍会重新核验授权和历史 |

浏览器用隔离控制端的一笔在途作业，以及替换节点索引读结果的合成案例核对显示、
按钮状态和窄屏。命令行范围另在本机既有台账上以只读事务核对，未导出其原始值。
离线范围无法保证可连接、目录满足限制或有权执行。未发出现场请求、删除文件、
增加测量容量或改变现用环境。

## 测试与清单

`python -m pytest -q` 指定以下 17 份文件。Windows Python 3.13.7 通过 298 项，跳过
3 项，用时 142.67 秒。本机 WSL Ubuntu 24.04 非 root Python 3.12.3 在独立的
暂存树归档上运行，301 项全部通过，用时 86.12 秒。

```text
tests/test_research_measurement_scope.py
tests/test_research_storage_breakdown.py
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
tests/test_research_requalification.py
tests/test_workbench_observations.py
```

`npm.cmd run build` 检查 TypeScript 和 19 个静态资源，`npm.cmd test` 在
Chromium 141.0.7390.37 通过桌面与手机宽度工作流。`python -m ruff check .`、
`python -m ruff format --check .` 和 `python -m mypy src` 在暂存树上通过，
格式覆盖 562 份文件、类型检查覆盖 176 份源码。`git diff --cached --check` 通过。

在独立临时目录执行 `python -m build --wheel --no-isolation`，禁止在线获取依赖。
核对 204 个包文件与源码逐字节一致，校验 217 项 RECORD 清单。解包后独立导入，
`installation.frozen()` 覆盖七个固定归档与命令，`onboarding.read()` 覆盖八个示例，
均通过。未安装或发布。

下列为 `git status --short --branch --untracked-files=all`。只提交第一列为
`A` 或 `M` 的暂存内容。第二列的计划读取优化独立验证，未混入本次提交。

```text
## main...origin/main
M  FILES.md
M  docs/23-research-workbench.md
A  docs/adr/0054-measurement-scope.md
M  docs/adr/README.md
A  docs/evidence/P05/measurement-scope.md
M  docs/status.md
MM src/labmoor/research/limits.py
 M src/labmoor/research/planning.py
M  src/labmoor/research/storage_budget.py
M  src/labmoor/research/usage.py
M  src/labmoor/research/views.py
M  src/labmoor/workbench/static/common.js
M  src/labmoor/workbench/static/dashboard.js
M  src/labmoor/workbench/static/styles.css
 M tests/test_research_gpu_choices.py
A  tests/test_research_measurement_scope.py
M  tools/workbench-browser.mjs
M  tools/workbench.d.ts
```
