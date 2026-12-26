# P05 · 离线查看存储占用构成

2026-12-26，基线 `282b5a7`。[ADR-0053](../../adr/0053-storage-breakdown.md) 本机候选。
沿用原计费规则，新增结果只供查看和本机预算审批。未更改部署、站点限额或远端协议。

| 需求 | 证据 |
|---|---|
| R01、R02、R20 | `test_research_storage_breakdown.py` 对照离线 CLI 和节点明细。查询、预览和确认不发起传输，不透露另一个入口或启动标识。尚无部署台账时不推断余额 |
| R04、R07、R13 | 合成未决提交仍整笔预留。原控制端确认提交前拒绝后仅计源码与元数据。累计原始声明保留，GPU 与存储分开核算 |
| R14、R19、R23 | 本入口、默认和关联低限额，调整前后余额、超额和单次基础申请缺口，覆盖相差 1 字节的边界。复测失败后即使合计未变，旧审批仍失效 |
| R21、R24 | 六类计费互斥。混合成功测量与失败复测，按 24 组数据和三种排列验证。缺失、重复或重叠回执均拒绝抵扣。原台账以只读快照核对六份历史部署，原公式、明细总和及项数相符，未导出原始值 |

浏览器夹具使用本机模拟数据。默认限额和在途预留取自测试控制端。仅替换一次性
节点索引读结果来展示配置上限、关联低限额、用完、不足、超额、复测失败和六类占用。
不能据此推断现场的磁盘空间、账号配额、GPU 状态或任何作业的当前运行状态。
目录实测仍须另行授权且按整批核算，不能拆成单次作业实测值。

## 验证与变更清单

`python -m pytest -q` 指定如下文件。Windows Python 3.13.7 通过 359 项，跳过 3 项，
用时 192.85 秒。在本机 WSL Ubuntu 24.04、非 root Python 3.12.3 的独立暂存树
运行相同 16 份测试文件，362 项全部通过，用时 117.97 秒。

```text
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
tests/test_research_refusals.py
tests/test_research_absence.py
```

`npm.cmd run build` 通过 TypeScript 和 19 个本机静态资源检查；
`npm.cmd test` 通过 Chromium 141.0.7390.37 隔离桌面和手机宽度流程。
`python -m ruff check .`、`python -m ruff format --check .`、`python -m mypy src`
在暂存树中通过，格式覆盖 559 份文件、类型检查覆盖 176 份源码。
`git diff --cached --check` 通过。

尚待验证的边界包括早期仅含次数的目录观测在节点页的显示，以及当前部署达到
128 次核算上限后的交互提示。未新增实机授权，未切换现用控制端。

下列为 `git status --short --branch --untracked-files=all`。

```text
## main...origin/main
M  FILES.md
M  docs/23-research-workbench.md
A  docs/adr/0053-storage-breakdown.md
M  docs/adr/README.md
A  docs/evidence/P05/storage-breakdown.md
M  docs/status.md
M  src/labmoor/research/limits.py
M  src/labmoor/research/storage_budget.py
M  src/labmoor/research/views.py
M  src/labmoor/workbench/static/dashboard.js
M  src/labmoor/workbench/static/styles.css
A  tests/test_research_storage_breakdown.py
M  tests/test_research_storage_budget.py
M  tools/workbench-browser.mjs
M  tools/workbench.d.ts
```
