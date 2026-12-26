# P05 · 长期实验的计划核算

2026-12-26，基线 `5e00867`，本机候选。内部读取优化，保留现有计费、授权、
协议、远端程序、文件格式、审计和失败处理规则。

## 复现

以临时控制根、模拟对端、5 项成功历史和 3 项开放计划，统计每次操作读取历史作业的
`records.load` 和 `evidence.replay` 次数。两项计数一致，不包括新作业自身的状态检查。

| 操作 | 修改前 | 修改后 |
|---|---:|---:|
| `control.prepare` 生成计划 | 10 | 5 |
| `actions.perform` 执行启动审批，不含预览 | 35 | 20 |
| 预算、工作台索引、计划列表或启动预览，每次 | 5 | 5 |

原先每次 `planning.evaluate` 先为存储核算读取全部历史，再为 CPU、内存与设备
预留读取一遍。现在由同一次核验同时计算两组结果，完整读取成功后才交付预留列表。
不跨事务缓存。数字衡量重放次数，无法据此推算现场运行速度。

| 需求 | 测试 |
|---|---|
| R01、R14 | `test_research_plan_replay.py` 核对离线草稿绕过调度账本，已完成、未发送、准备中和在途作业逐项只读一次，排除原 Run 的行为不变 |
| R04、R07、R19、R21 | 未决原调用仍须先核对，受损发送审计会在排名前阻断。后续历史读取失败时，调用者拿不到不完整的预留 |
| R13、R23、R24 | 比较独立原核算路径的费用、GPU 预算、研究预留和既有队列顺序。记录三个独立连接的核验次数及排除项。`test_research_gpu_choices.py` 继续验证较早版本队列占用一张卡时会选另一张 |

## 对照结果

只读打开原控制根，在同一事务交替比较以下两种读取方式。先各读一次，再调整顺序
执行六轮。所有轮次的计费列表与有序预留完全相同。没有发起连接或生成实际计划。

- `limits.allocations` 加 `store.reservations` 的整体耗时中位数 737.83 毫秒。
- `limits.allocations(holds=...)` 加 `store.queue_holds` 的整体耗时中位数 371.48 毫秒。

该对比只测本机核算区段，测量时另有回归运行，不能外推到网络延迟或总作业耗时。
独立禁止启动传输、取得写锁和创建写事务后，以当前代码只读核对 `research capabilities
--controller --json`、`research storage-budget --host HOST --json` 与 `research verify --json`，
校验通过，审计条数未变。仍待恢复的尝试保留原状态。证据完整不说明实际进程已经退出。

## 回归与清单

- Windows CPython 3.13.7，`python -m pytest -q --tb=short --durations=8`。
  完整 pytest 进程返回 0，1,919 项通过，107 项跳过，118 个子测试通过，
  用时 795.34 秒。临时目录包装器随后在清理超长路径时遇到 Windows 错误 145，
  外层返回 1。独立复跑 `tests/test_research_tensorboard.py`，25 项通过、1 项跳过，
  用时 10.72 秒，采用适配长路径的临时目录清理后外层也返回 0。
- 本机 WSL Ubuntu 24.04、非 root CPython 3.12.3，暂存树独立归档，
  `python -m pytest -q --tb=short --durations=8 --ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py`，
  2,015 项通过、3 个 Windows 专用测试跳过，另有 129 个子测试通过，697.34 秒。
  采用[既有隔离测试方法](local.md)用临时解释器副本和 `controller._pth` 限定标准库
  与此次源码，先检查导入路径和 `installation.frozen()`，仅父进程加入既有 pytest。
  `pytest -q -o pythonpath= tests/test_gate_e.py tests/test_gate_f.py`，8 项全部通过，
  39.00 秒。两组不重叠。
- `python -m build --no-isolation` 禁止在线索引，从 sdist 重建 wheel。核对 204 个
  包文件、217 项 RECORD、七个归档和命令及八个示例。解包后关闭 pytest 的
  `pythonpath` 注入并核实导入位置，以下八份文件 214 项全部通过，143.82 秒。

```text
tests/test_research_storage_breakdown.py
tests/test_research_measurement_scope.py
tests/test_research_plan_replay.py
tests/test_research_backup_settlement.py
tests/test_research_refusals.py
tests/test_research_absence.py
tests/test_research_storage_budget.py
tests/test_capabilities.py
```

`python -m ruff check .`、`python -m ruff format --check .`、`python -m mypy src`
与 `git diff --cached --check` 均通过，暂存树格式检查 564 份文件，类型检查 176 份源码。
所有动作均为本地开发验证。未安装、发布或启用新应用，未测试现场 GPU 和站点网络。

下列为 `git status --short --branch --untracked-files=all`。只提交已暂存的性能修改。
后续操作文档和升级复现程序另列。

```text
## main...origin/main
M  FILES.md
 M README.md
 M docs/03-protocol.md
 M docs/26-version-coexistence.md
A  docs/evidence/P05/plan-replay.md
 M docs/glossary.md
M  docs/status.md
M  src/labmoor/research/limits.py
M  src/labmoor/research/planning.py
M  tests/test_research_gpu_choices.py
A  tests/test_research_plan_replay.py
?? docs/evidence/P05/storage_upgrade.py
```
