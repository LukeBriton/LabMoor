# P02 指定节点的可靠执行

**P02-Q9 更新** · 维护者接受 [839083e 托管复验](hosted-839083e.md)、协作共享 UID 候选模型、[p10 只读预检 A](p10-preflight.md) 和 [测试文件创建 B](p10-file.md)。保留[首次格式失败](hosted-96709ba.md)。维护者已接受[首次安装 C](p10-install.md)和[生产握手](p10-handshake.md)。维护者接受 [D 的正面证据](p10-disconnect.md)，保留其未通过结论。维护者接受 [E 的实测确认丢失模型](p10-lost-ack.md)，D、E 合并满足运行中恢复要求。[F 实机取消](p10-cancel.md)已独立验证唯一直接子进程收到 SIGTERM 后以 -15 退出。累计 36/38 次 SSH，停在[只读残留核查授权前](gates.md)。下文为初次本地实施记录，阶段状态见[台账](../../status.md)。

起始 main 干净，`git status --short --branch --untracked-files=all` 仅有 `## main...origin/main`。HEAD 为 `a238f0b26a9fc973a0a0cc4a1db4f3e3039e01a0`。沿用 [P01 关闭记录](../P01/integration-acceptance.md)及其限制。

授权限 P02-A 计划、协议与台账，P02-B 监督、回执与输出，P02-C 校对、控制与 CLI，P02-Q 本地合成、已有本地 Linux 进程、打包和回归。维护者另授权带指定署名的本地 Git 提交。禁止推送、托管调度、新建 SSH 连接、远程安装或作业、GPU、受管网络操作和 P03。保留可选 Q28。

**awaiting qualification**。本地实施结束，等待托管和真实主机证据。协议 v1 和 [ADR-0012](../../adr/0012-existing-run.md) 仍为候选，未进入 review-ready 或 accepted。[操作手册](../../16-existing-run.md)包含实际 CLI、运行时、权限及备份限制。[命令和结果](verification.md)与[后续申请](gates.md)分开记录。

## 里程碑

- P02-A 完成本地预览、交互授权、[规范协议](../../03-protocol.md)和 SQLite 台账。受信任的本机终端确认指定计划，唯一写事务同时消费批准、生成逻辑 Run 和固定主机 Attempt。所有请求使用独立 ID。若在写意图后、网络发送前崩溃，也只能校对原 Attempt。
- P02-B 完成标准库 Runner 定向打包与安装材料、先持久接受再监督、独立会话、双流有界输出和退出证据。远程登录清理政策仍未知。P00 固定候选复核与取舍见 ADR，未复制上游代码、未添加依赖。
- P02-C 完成直接 SSH 的独立操作授权和 CLI。plan、runs list、status、receipt、events 可离线。apply、runner inspect、显式刷新、reconcile、logs 和 cancel 各走受限路径。取消只允许监督者核实自己的直接子进程。失败不自动重投。日志仅限有界读取。
- P02-Q 本机 Windows 工作树与 sdist 解包各 439 项和 3 子测试通过，11 项跳过。安装版 109 项通过。已有本机 WSL1 进程测试 9 项通过。Windows 及 Linux 静态目标通过，未运行完整 Linux pytest、托管 CI、真实 SSH、GPU 或重启。文件索引与文档检查 131 个文件通过。保留 P01 全部原始实测与已知问题。

## 需求到测试

T0/T2 来自 [test_execution.py](../../../tests/test_execution.py)，T1 来自 [test_runner_linux.py](../../../tests/test_runner_linux.py)。以下省略 test_ 前缀。T1 使用真实进程、本地替代传输。T3 待批。

| 需求与用例 | 已观测证据与限制 |
|---|---|
| R01、R20、R21、R23 · Q01、Q21 | cli_offline_and_repeated_apply、changed_approval_and_noninteractive、changed_during_review、expiry_while_operator_is_reviewing、atomic_rollback_and_unknown_schema。不可交互及摘要不符时无 Run，事务失败回滚，版本不符拒绝。ledger backup 恢复策略仅记录，未做 P02 现场恢复 |
| R02、R19、R20 · Q03、Q23 | vectors_and_fixed_command、frame_strict_version、invalid_spec、incompatible_never_submits、trust_failure_quarantines_execution。T1 实际 POSIX shell 入口、带空格与 Unicode 的路径和元字符、环境隔离、安装包篡改、入口符号链接均覆盖。主机密钥失败为注入 |
| R04、R07、R23 · Q05、Q23 | concurrent_apply_lost_ack_and_restart 并发同一计划仅一次发送，submission_content 校验输入变化。T1 concurrent_duplicate_and_conflict 四个并发 helper 只有一次程序写入，异环境重算摘要冲突。entry_drift_and_symlink 阻止入口漂移 |
| R04、R07 · Q06 | fault_windows 七个注入点和 missing_receipt_and_malformed 见下表。故障注入不能证明磁盘断电耐久性 |
| R05、R07 · Q04、Q08 | T1 disconnect_reconnect_output_and_isolation、nonzero_and_bounded_output、lost_ack_new_controller_process 覆盖启动端结束、双流、截断、非零退出、新 CLI 读旧身份。synthetic_boot_and_disappearance 注入 boot 变化及失联。未实测真实主机退出或重启 |
| R06、R07、R19 · Q07 | no_wrong_signal 七类身份和退出竞态无信号，run_bound_to_account、cancel_lost_ack_racing_exit 验证错误操作者和控制意图。T1 verified_cancel、cancel_can_finish_with_normal_exit、deadline_escalation 观察负信号退出、正常退出和超时升级 |
| R21、R28 · Q27 | terminal_replay_gap_stale_and_conflict、corrupt_log_block、T1 重连和重复提交覆盖重放、缺口、游标、终态不回退和独立日志状态。无外部通知 |

## 崩溃窗口与恢复

| 边界 | 持久事实和处理 |
|---|---|
| 接受之前 | 身份不匹配在建目录前拒绝。目录建立但未完成 fsync 或无回执时保留缺失状态。同 Attempt 不再创建监督者。仅网络超时无法推断未执行 |
| 接受后到监督者启动 | accepted 不证明已启动。创建监督者报错尽量写 launch_error。无法证明启动保持 UNKNOWN |
| 监督声明后及 spawn 中 | 具备监督者身份仍缺子进程证据。可验证时为 STARTING，失联后 UNKNOWN。同一提交读旧记录 |
| 子进程已创建到身份持久化 | 即使程序可能已产生副作用，未确认启动不能视为可重试。无身份不发信号，保留原始证据供人工核查 |
| 执行、信号与输出期间 | 监督者消失、boot 相同且缺少退出证据为 UNKNOWN。网络中断保留上次事实。无法确认信号效果不报 CANCELLED。日志失败独立处理，严重磁盘错误可使退出证据缺失 |
| 终态替换失败 | 最后完整事件前缀仍可读，缺少新退出证据不得断言成功。原节点重读与本地前缀冲突时不覆盖。模拟 boot 改变可判原未终结尝试 INTERRUPTED |

共享 UID、恶意程序、程序自身写入、文件复验后的竞态及脱离的后代不在保护范围。超时策略只有经验证的信号，无法提供硬性配额或任意故障下恰好一次执行。只支持已有入口。可选 R27/Q28、源码快照、完整传输和后续阶段未实施。

## 变更文件和版本

拟提交 `feat(p02): run and reconcile approved existing programs on one Linux host`，尾注 `Assisted-by: Codex:GPT-6.3 Astra`。暂存前完整状态如下，14 个修改、17 个新增。交接以最终 Git 回读为准。

```text
## main...origin/main
 M FILES.md
 M MANIFEST.in
 M README.md
 M docs/02-architecture.md
 M docs/03-protocol.md
 M docs/04-security.md
 M docs/05-roadmap.md
 M docs/06-qualification.md
 M docs/11-execution-planning.md
 M docs/adr/README.md
 M docs/status.md
 M src/labmoor/cli.py
 M src/labmoor/commands.py
 M src/labmoor/transport.py
?? docs/16-existing-run.md
?? docs/adr/0012-existing-run.md
?? docs/evidence/P02/README.md
?? docs/evidence/P02/gates.md
?? docs/evidence/P02/verification.md
?? examples/existing-run.toml
?? src/labmoor/execution/__init__.py
?? src/labmoor/execution/bundle.py
?? src/labmoor/execution/codec.py
?? src/labmoor/execution/commands.py
?? src/labmoor/execution/controller.py
?? src/labmoor/execution/evidence.py
?? src/labmoor/execution/ledger.py
?? src/labmoor/execution/runtime.py
?? src/labmoor/execution/supervisor.py
?? tests/test_execution.py
?? tests/test_runner_linux.py
```
