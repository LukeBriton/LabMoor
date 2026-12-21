# P05 · 长期实验的存储预算

2026-12-21 UTC，基线 `9cbd4980645f66fafe3aa40776412724da346c59`。
开始时 `git status --short --branch --untracked-files=all` 唯一输出为
`## main...origin/main [ahead 1]`。仅获准在本仓库修复并提交。
范围限 [ADR-0047](../../adr/0047-storage-budget.md) 的 P05 本机调整。
原控制器限只读汇总核对。不切换安装，不清理，不接入现场，不推送。

## 问题与结论

旧试点计入所有已发尝试的原始声明。即使在途为零，历史费用仍可用完 5 GiB。
预览和明确未发送不计入。用 5,344,166,703 B 的合成边界复现，原余额只有
24,542,417 B，连源码、日志和产物之外的固定 65 MiB 也容纳不下。
当前方案将原始声明与准入用量分开。授权的默认值为每节点 100 GiB。
可单独调高或调低，不能替代站点配额。具体计算见[操作手册](../../23-research-workbench.md#节点存储预算)。

## 需求与验证

| 需求 | 本地证据 |
|---|---|
| R01、R02、R19、R20、R21 | `test_research_storage_budget.py` 用临时中文路径核对 CLI 查询、禁止传输、预览无写入、摘要确认、重开、重放拒绝、非法值、恢复默认、缺损和重复审计。`test_capabilities.py` 在未初始化时查询策略版本与默认值 |
| R04、R06、R07、R14、R28 | 同一组用例覆盖明确未发、仅请求取消、成功、失败、确认取消、启动前拒绝、发送失联和原尝试恢复。`test_research_budget.py`、`test_research_control.py` 核对发送前失败、撤销和多节点预留 |
| R09、R10、R13、R19、R21 | 区分明确缺失和读取失败，核实超大检查点、失效测量的高值保留、重测不重复抵扣、测量后新增作业独立计费、旧观测只显示。`test_research_usage.py` 核对拒绝异常对象。Linux `test_linux_adapted_controller_end_to_end` 使用本地实际子进程、真实目录与模拟传输，验证终态、取回和核算 |
| R13、R14、R23、R24 | `test_research_limits.py`、`test_research_readmission.py` 及新增用例覆盖同名、同组与同启动身份，独立节点互不抬额，变更后旧计划和旧复核失效，安装前复查，保留在途与恢复权。浏览器夹具核对预览和节点预留 |

曾观察到第二次核算失败时丢失较大实测值。修正后失败保留估算与已知测量的较大值，
后续成功再替换。两个首次运行前的测试误用需要完整运行表的读取入口，改为使用
已有调用表即可的只读入口。另修正浏览器测试中匹配两个表格的定位。

## 命令和结果

两端均设置 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`，关闭字节码写入。未下载依赖。
Windows 使用既有 CPython 3.13.7、pytest 9.2.0。WSL Ubuntu 24.04 以普通用户
导出工作树到独立临时目录，使用 CPython 3.12.3 和已有的 pytest 9.2.0 依赖。

```text
# Windows
python -I -B -X utf8 -m pytest -q --tb=short --maxfail=8
python -I -B -X utf8 -m pytest -q --tb=short --maxfail=8 tests/test_research_storage_budget.py tests/test_research_budget.py tests/test_research_limits.py tests/test_research_access.py tests/test_research_control.py tests/test_research_usage.py tests/test_research_readmission.py tests/test_research_multicore.py tests/test_research_verification.py tests/test_research_readmission_cli.py tests/test_capabilities.py tests/test_research_reservation_view.py tests/test_research_cli.py
python -I -B -X utf8 -m ruff check .
python -I -B -X utf8 -m ruff format --check .
python -I -B -X utf8 -m mypy src --cache-dir .mypy_cache/lm-storage-quota
npm.cmd run build
npm.cmd test
python -I -B -X utf8 -m build --no-isolation --outdir <temporary-dist>
python -I -B -X utf8 -m labmoor research capabilities --json
python -I -B -X utf8 -m labmoor research storage-budget --help

# WSL
/usr/bin/python3.12 -B -X utf8 -m pytest -q --tb=short --maxfail=8 --ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py --ignore=tests/test_snapshot_linux.py
/usr/bin/python3.12 -B -X utf8 -m pytest -q --tb=short --maxfail=8 tests/test_research_storage_budget.py tests/test_research_readmission.py tests/test_research_usage.py tests/test_capabilities.py tests/test_research_verification.py tests/test_research_control.py tests/test_snapshot_linux.py
/usr/bin/python3.12 -B -X utf8 -m pytest -q --tb=short --maxfail=8 tests/test_workbench_linux.py --durations=2
/usr/bin/python3.12 -B -X utf8 -m pytest -q --tb=short --maxfail=8 --ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py
```

- Windows 首轮全量通过 1,727 项，跳过 106 项，另有 118 个子测试通过，768.02 秒。
  补充修订重审、错误文件与检查点合计、离线覆盖核验和版本字段后，最终 13 个相关
  测试文件中 216 项通过，3 项跳过，161.80 秒。复测与首轮有重叠，不能相加。
- WSL 首轮主组 1,822 项通过，1 项失败，3 项跳过，另有 129 个子测试通过，777.67 秒。
  `test_reopen_after_missing_submit_and_cancel_ack[native]` 在等待取消确认时超过 12 秒。
  只读回放该临时夹具，已存在取消标记，最后一个事件为 `started`。未观察到退出回执，
  控制端保持 `UNKNOWN` 和完整预算。复核时未发现仍匹配的监督进程或子进程。
  未确定缺失终态的原因，未改超时或放宽核验。两种模式单独运行四轮，每轮两项均通过。
- WSL 重点复测 163 项全部通过，148.11 秒，含 Linux 快照进程组。
  两份 P02 隔离进程夹具 `test_gate_e.py`、`test_gate_f.py` 已在 Windows 运行。
  WSL 既有隔离解释器引用旧导出，本次未将其结果作为当前代码证据。
  为尽快交付，最后一条额外的整组复跑在 181 项和 21 个子测试通过后主动中止，
  不计为整组通过。
- Ruff 0.17.7 检查和格式检查通过，mypy 2.4.1 核对 171 个源文件无错误。
  TypeScript 与 19 个界面资源检查通过。Chromium 141.0.7390.37 的隔离桌面和移动宽度流程通过。
- 在临时源码副本中禁用索引，用已有构建工具从 sdist 构建 wheel。检查新模块、测试和
  界面文件，解包后核对默认预算与 `installation.frozen()`。源码及解包检查均通过。
  research-3.1 至 3.4 归档尺寸和摘要均与[原基线](training.md#恢复材料)一致。
  临时构建仅用于检查，未安装、分发或执行版本切换。
- 在禁用控制端写事务和传输的条件下，通过 `offline.calls`、`storage_budget.configure`
  查询模式及 `verification.verify` 只读核对原控制端。`PRAGMA query_only=1`，
  本机历史校验通过，旧留存观测未自动抵扣。未输出端点、路径、运行标识或原始数据。

## 文件与交接

本次 31 个文件。`git diff --name-status 9cbd498 HEAD` 可在本提交重建清单。

- `FILES.md`、`docs/01-requirements.md`、`docs/03-protocol.md`、`docs/23-research-workbench.md`、
  `docs/26-version-coexistence.md`、`docs/status.md`、`docs/adr/README.md`、
  `docs/adr/0047-storage-budget.md`、`docs/evidence/P05/storage-budget.md`。
- `src/labmoor/capabilities.py` 及 `src/labmoor/research/` 下的 `access.py`、`commands.py`、
  `control.py`、`deployment.py`、`limits.py`、`planning.py`、`readmission.py`、`records.py`、
  `storage_budget.py`、`usage.py`、`verification.py`、`views.py`。
- `src/labmoor/workbench/static/` 下的 `common.js`、`compose.js`、`dashboard.js`、`dialogs.js`，
  `tools/workbench-browser.mjs`、`tools/workbench.d.ts`，`tests/test_capabilities.py`、
  `tests/test_research_control.py`、`tests/test_research_storage_budget.py`。

## 限制及待办

该策略限原控制根和可信单写者。未核实的缓存、其他用户、同 UID 改写和瞬时峰值仍有风险。
实测须逐次批准，仅核算当前关联的空闲部署，沿用 128 次尝试与 8,192 个对象的限制。
核验站点授权和真实容量、安装包新旧版本互测与维护切换仍待单独安排。
未运行托管 CI、现场 SSH、GPU 作业或清理。保留 candidate 状态，交维护者复核。
