# P03 · 两批现场验证与需求矩阵

**2026-12-18 UTC，A/B 实测通过，等待清点、清理和维护者裁决。** P03 仍为 awaiting field qualification。[ADR-0013](../../adr/0013-snapshot-workflow.md) 保持资格候选，协议 v2 未冻结，P04 未开始。保留 [Q2 失败与 Q3 修正](q3.md)、[Q4 复验](q4.md)和 [P02 限定验收](../P02/acceptance.md)。

## 计数与证据链

| 记录 | 按操作的实际 SSH | 本段 | 累计 |
|---|---|---:|---:|
| [预检](q5.md)与[安装](q6.md) | 1 + 1 | 2 | 2 |
| [Q7](q7.md) | inspect 1 | 1 | 3 |
| [A 关机前](field-a.md) | apply 3、reconcile 2、sync 3 | 8 | 11 |
| [A 恢复](field-recovery.md) | reconcile 2、sync 3、artifacts 3 | 8 | 19 |
| [B](field-b.md) | apply 3、reconcile 2、sync 3、artifacts 3 | 11 | 30 |

批次 I 用 9 次，批次 II 用 19 次，无重试。两批从首次分派 13:55:15.450 到完成留证 14:14:33.242，约 19 分 18 秒，含实际关机。SSH 余量为 2 次，只读清点及精确清理各预留一次，均未授权。未连接其他研究节点，未取消、重装、清理或探查 GPU。

- 两批 28 个 RPC 请求分别共 5481、8467 B，响应分别共 6767、23037 B，不含 SSH 协议或命令行。每次退出 0、SSH stderr 0 B。源码每次 532 B，作业双流合计 5908 B，产物合计 20 B。未直接测量远端文件系统的实际分配量。4 MiB 仍为预留上限。
- 两套私有证据在原 Windows 控制端独占写入。重启后及 B 结束后均离线核验。核对 28 个不同 UUIDv4、固定命令与参数、规范帧、boot、请求和响应对应关系、原始双流摘要、退出状态、日志偏移及取回内容。正式台账含 2 个计划、2 个 Run、35 条审计记录。按计划 ID 取唯一提交，重放每份事件历史，核实每次各一个提交意图和一个 started。B 后复核 A 的状态和结果。未公开地址、UID、boot、文件标识、私有路径或审批内容。
- 关机前交接摘要见 [A](field-a.md)。批次 II 汇总清单 SHA-256 为 `9b809dfb6ec57276f20c0847389df85761fd0b5c4893edf8a85cc054b808bb5c`，绑定首批交接摘要、正式台账、审计和第二批各文件摘要。原 P02 台账及库存摘要未变。

## 需求与资格用例

| 要求 | 本次实际覆盖 | 证据边界 |
|---|---|---|
| R02、R19、R21 | [Q7](q7.md) 原端点、原账户、严格信任绑定、独立台账、确认及逐次审计 | 同 UID 风险依赖协作，不主张对抗隔离或物理配额保证 |
| R05、R28、Q04、Q27 | [关机恢复](field-recovery.md) 以原 Attempt 继续校对，事件有序去重，关机期间完成。离线状态与执行结果分开记录 | 未重启远端，未做通知投递或单独的 IDE 进程跟踪 |
| R08、R24、Q09、Q10、Q22 | [A](field-a.md) 与 [B](field-b.md) 同快照、不同工作与输出目录，编辑后仍取得原结果。冻结、上传、启动证明一致 | 现场为顺序执行和正常传输。半传、摘要错误及审批漂移见 [Q1](q1.md) 和 [Q4](q4.md) |
| R09、Q12、Q31 | stdout 从 237 B 增量至 5770 B，无缺口、无重复。stderr 从空前缀续取。两次完整结束状态可离线复核 | 现场未制造磁盘满、轮转或截断，相关故障注入见 [Q1](q1.md) |
| R10、Q11 | 仅取回白名单内一个小文件，每次都复核末尾和文件世代 | 链接、路径穿越、变更及越限拒绝依赖[离线用例](../../../tests/test_snapshot.py)与[临时 Linux 环境](../../../tests/test_snapshot_linux.py) |
| R31 | 无 SDK 三文件项目使用已有系统解释器，单个直接 CPU 子进程 | 不覆盖依赖构建、GPU、并行调度或多节点 |

## 复核与文件

Windows Python 3.13.7。以下 Git 比较退出 0。针对性 pytest 29 passed、62 deselected、28 subtests passed，6.57 秒。未重复托管 CI 或 440 秒本地排练。

```powershell
git diff --exit-code 851b08eae546a8da73e5df45053b2e14453847f2 HEAD -- src tests .github pyproject.toml MANIFEST.in docs/adr docs/03-protocol.md docs/evidence/P02 docs/evidence/P03/preflight.py docs/evidence/P03/first_install.py
& '.venv/p00q-dev/Scripts/python.exe' -I -B -m pytest -q -p no:cacheprovider -o addopts= tests/test_snapshot.py tests/test_snapshot_install.py::Identities tests/test_execution.py -k 'Selection or Durable or Identities or preflight or trust_failure_quarantines_execution or frame_strict_version'
```

[文档检查段](../P01/gb-verification.md)核对索引、链接、语法、行尾、31 条需求、32 个资格用例与 21 个上游固定版本。另查 `git diff --check`、`git diff --cached --check` 和 `git show --format= --check HEAD`。本组变更为 FILES.md、docs/status.md、docs/evidence/P03 下的 README.md、qualification.md、q7.md、field-a.md、field-recovery.md、field-b.md 和 field-matrix.md。精确提交与状态见交接消息。
