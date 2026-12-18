# P05 · Batch III 受控夹具资格与限定验收

## 候选与复核

初始 `git status --short --branch --untracked-files=all` 仅 `## main...origin/main`。HEAD、跟踪引用与 `git ls-remote --exit-code origin refs/heads/main` 同为 `065f416f51e872da247e82dce7b7652945e3e826`，相对 [c60feb8 实现](local.md) 仅 8 份文档不同。修正提交 `713f531e3f28e4919570e1128cb95c1875d1b596` 是本次唯一资格候选，源码树 `9f111a0660fde2274089fc7123874464e33826db`，ci.yml blob `880faee435ebfa0502cdc0f3ce9853e0034b1cc9`。

**Q04–Q06、Q09、Q10、Q12、Q16、Q17、Q21–Q23、Q25 的本地子集。** 复核 [ADR-0016](../../adr/0016-queue-execution.md)、原 23 项及 [5 项新增回归](../../../tests/test_dispatch.py)。在旧实现用 `-k 'after_hello or ledger_view or rechecks_attempt or missing_receipt'`，4 失败、1 通过。修正后 5 通过、23 未选，2.61 秒。

- `scheduling/dispatch.py` 在握手后和发送新块前重查准备状态，解决已撤销还继续传输。写事务内最后一道提交检查保留。撤销不能收回已经放行的写，可能有残留。取回确认前固定原身份，确认后及每次取块前再验当前尝试，拒绝确认期间切换尝试。
- `execution/ledger.py` 和 `scheduling/store.py` 分开读当前行与校验完整队列。原离线视图曾接受执行行 Attempt 错位、历史记录缺失。现在与队列共同核对。原缺回执用例的新增断言通过，保持 IN_FLIGHT 与占用。
- 查验原事务回滚与重启、重复消费、迟到或矛盾事件、主机和启动身份、输入重试、终态与释放、取回和复读。边界见[修订手册](../../20-queue-execution.md)。夹具回调仍是调用者可信代码，不能强制隔离或保证传输限制。

## 本地实测

沿用 [Batch II 命令](batch-ii.md)，构建目录和独立安装目标分别改用 `.venv/p05-iii-b-dist` 与 `.venv/p05-iii-b-installed`。Windows Python 3.13.7、pytest 9.2.0，`pytest -q -o addopts= -p no:cacheprovider --tb=short -rs` 全套 580 通过、66 跳过、118 子用例通过，126.70 秒。

- WSL Ubuntu 24.04 普通用户，系统 Python 3.12.3，`PYTHONPATH=src` 下用 unittest 运行 dispatch、queue、cli、cleanup、residual、snapshot、snapshot_budget、snapshot_linux、snapshot_install、runner_linux，127 通过，73.419 秒。另按上批隔离路径方式从安装目录运行 Gate E/F 和 dispatch，36 通过，31.54 秒。两组有交集。
- `ruff check .`、`ruff format --check .`（252）、`mypy --strict src` 与 `mypy --platform linux --strict src`（各 55）、`labmoor validate examples/experiment.toml --json`（`not_submitted`）、`git diff --check` 和文档校验（271 文件、31 需求、32 用例、21 固定版本）均通过。Ruff 0.17.7、mypy 2.4.1。
- 构建 sdist 与 wheel，离线独立安装核对 55 模块、入口、示例、测试、队列预览及非交互拒绝。复算 7 个冻结向量或身份、3 份历史脚本和 6 组计量，无变化。

| 实物 | 字节 | SHA-256 |
|---|---:|---|
| sdist | 205471 | `b16202b58ee2033b69cbf05655dac280476c5864c863fa94774bfe8aa816c94b` |
| wheel | 139371 | `510109280d97e81e0284afdf057e3c11a7eb4b9af075df0c1f2624937a27dce4` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |

## 独立托管核验

一次普通快进后 HEAD、origin/main 和实际 main 一致。精确提交无适用运行，再核对远端后只派发原 ci.yml 一次。[50366419167](https://github.com/LukeBriton/LabMoor/actions/runs/50366419167)，2026-12-18 18:59:35 UTC 启动，workflow_dispatch，attempt 1，最终 success。工作流与各作业 head_sha 以及各自 checkout 后 `git log -1 --format=%H` 均逐字等于 `713f531e3f28e4919570e1128cb95c1875d1b596`。每格 12 步全部成功。

| 系统 / setup-python 与 pytest CPython | 作业 | UTC | 收集 / 通过 / 跳过 | pytest 秒 |
|---|---|---|---|---:|
| Ubuntu 3.11.18 | [155381665351](https://github.com/LukeBriton/LabMoor/actions/runs/50366419167/job/155381665351) | 18:59:45–19:01:23 | 646 / 607 / 39 | 83.59 |
| Ubuntu 3.13.18 | [155381665335](https://github.com/LukeBriton/LabMoor/actions/runs/50366419167/job/155381665335) | 18:59:59–19:01:18 | 646 / 607 / 39 | 59.53 |
| Windows 3.11.9 | [155381664997](https://github.com/LukeBriton/LabMoor/actions/runs/50366419167/job/155381664997) | 18:59:39–19:03:50 | 646 / 580 / 66 | 209.42 |
| Windows 3.13.17 | [155381665339](https://github.com/LukeBriton/LabMoor/actions/runs/50366419167/job/155381665339) | 18:59:39–19:02:01 | 646 / 580 / 66 | 110.01 |

- Actions runner 2.338.2。Ubuntu 26.04.1 LTS，ubuntu-26.04 20261214.36.1。Windows Server 2025 Datacenter 10.0.26100，windows-2025-vs2026 20261213.340.1。pytest 9.2.0、pluggy 1.7.0、Ruff 0.17.8、mypy 2.5.0。各格 lint、format（252）、类型检查（55）、示例验证（`not_submitted`）全部成功。Linux Runner 调用系统 `/usr/bin/python3`，未见该解释器具体版本证据。
- 比 641 基准每格多 5 个跨平台回归，全部通过。队列 31、Gate E 6、Gate F 2、快照 17、预算 3 每格全过。Ubuntu 各运行 dispatch 28（含真实 v2 临时管道、丢确认及重启取回）、真实进程 9、安装 7、Linux 快照 8。Windows dispatch 各 27 通过、1 跳过，安装各 2 通过、5 跳过。
- 各格跳过历史非特权 Linux 3.12 夹具 38（cleanup 10、Gate B 8、Gate C 14、residual 6）。Ubuntu 另 1 项 Windows 盘符。Windows 另有普通 Linux 管道夹具 1、POSIX 链接与解释器链接 2、管道选择器 1、目录描述符 1、POSIX 权限和链接 1、真实 Linux 进程 9、安装及 Linux 快照 13。无意外跳过。

按本批维护者条件，P05-B Local 与 ADR-0016 仅在该提交的受控本地夹具范围通过。没有证明 SSH 派发、GPU 分配、外部环境执行、生产取消、现场清理、跨控制端排他或真实多节点。保留 [P05-A](batch-ii.md)、P04 Core 限定验收、Field 阻断、Advanced 延期及此前失败记录。本次不覆盖后续适配器。
