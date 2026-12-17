# P02-Q11 · 指定主机已有入口的限定验收

**2026-12-17 UTC · accepted and closed in scope**。维护者在 Q11 明确接受 [G1](p10-residual.md)，并以 [G2 通过](gates.md#g2-最终清理及同连接核验)和最终离线复核通过为验收条件。两项均已满足。[协议 v1](../../03-protocol.md) 仅冻结 P02 已实现的契约，[ADR-0012](../../adr/0012-existing-run.md) 按下述范围生效。P00 保持 accepted，P01 保持 closed，P03 等待独立授权。

## 受测身份与边界

| 项目 | 已核实的范围 |
|---|---|
| Q11 起点 | 工作树干净，HEAD 与本地 origin/main 同为修订后的 `8b77af8525e84ae03c1c151ff38a765993191111` |
| 生产实现 | [托管受测提交](hosted-839083e.md) `839083e18a087c396b56af5a3b63dc907f1ebf45`。32 个模块与工作树、原 wheel 和安装目录逐字节一致 |
| 原 wheel | 0.1.0.dev0，SHA-256 `586205e2086a41f0b8d0dd4d07fe7949ff448ed87347471b5144f0a9454f4f45` |
| Runner | p02.1，34612 B，SHA-256 `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad`。依据 [C 原包回读](p10-install.md)、[Q6 握手](p10-handshake.md)、G1 实测摘要及 G2 删除前复验 |
| 环境 | 原 Windows 控制端、单一写者、系统 OpenSSH、既有 external-overlay、[p10 Linux x86_64](p10-preflight.md)、系统 Python 3.12.3、非 root 协作共享 UID、确认的节点本地存储 |
| 程序 | [B 的已批准 CPU 脚本](p10-file.md)，每个 Attempt 一个直接子进程，45 秒睡眠，90 秒期限，3 秒 TERM 宽限，每流 4096 B。验证了预览、批准、脱离连接、持久回执、校对、取消以及有界双流取回 |

## 最终需求与证据

实机列为原 p10 的 T3 结果。T1 使用本机 Linux 真实进程与本地管道，T0/T2 使用受控输入或故障注入。用例名省略 `test_` 前缀。[Linux 进程测试](../../../tests/test_runner_linux.py) · [合成与故障测试](../../../tests/test_execution.py)

| 需求及用例 | p10 实测 | 受控验证与裁决 |
|---|---|---|
| R05 · Q04 | [D](p10-disconnect.md) 发起连接及终端退出后取得退出 0 和完整双流。[E](p10-lost-ack.md) 从新进程观察 RUNNING，再取得终态 | T1 disconnect_reconnect_output_and_isolation。D 首次校对已终结，**D 仍未通过**。维护者接受 D 与 E 合并满足运行中恢复 |
| R04、R07 · Q05 | E 实际 submit 成功后由控制端丢弃一次答复，重复 apply 零 SSH，同一 Attempt 只启动一次 | T1 concurrent_duplicate_and_conflict，T2 concurrent_apply_lost_ack_and_restart。限本机确认丢失模型 |
| R04、R07 · Q06 | D、F 先收到 accepted，随后才取得启动和退出证据 | T2 fault_windows、missing_receipt_and_malformed 覆盖接受、spawn 和身份写入窗口。缺证据时停止重投 |
| R06、R19 · Q07 | [F](p10-cancel.md) 独立确认取消，标记答复仍为 RUNNING。监督者发 SIGTERM，等待值 -15，终态 CANCELLED | T1 verified_cancel、cancel_can_finish_with_normal_exit、deadline_escalation。合成 no_wrong_signal 覆盖身份失配。实机限直接子进程 |
| R05、R07 · Q08 | D/E/F 均由新控制进程恢复原身份，boot 一致 | T1 lost_ack_new_controller_process，合成 synthetic_boot_and_disappearance。远端重启仅模拟 |
| R21、R23 · Q21 | 4 份计划，Q6 旧计划未消费，3 次批准各生成 1 个 Run。G2 独立审批 | T0/T2 覆盖审批变更、过期、并发消费、事务回滚。唯一性限原台账 |
| R04、R23 · Q23 | 账户、解释器、入口、Runner 及提交绑定一致 | T1 entry_drift_and_symlink、concurrent_duplicate_and_conflict，合成 submission_content。限已有入口的输入身份 |
| R28 · Q27 | 三份原回执与 4、4、7 个事件逐项相符，六个流的字节与 G1 摘要一致 | T0/T2 terminal_replay_gap_stale_and_conflict、corrupt_log_block，T1 nonzero_and_bounded_output。退出与同步状态独立 |

[托管运行 49780017772](hosted-839083e.md) 的 Windows 3.11/3.13 各 440 通过、11 跳过，Ubuntu 3.11/3.13 各 450 通过、1 跳过。沿用[本机 Linux 9 项进程测试](verification.md)及 [Q10 本机 Windows 全量、Linux G1/G2 夹具](p10-residual.md)的既有结果。托管范围限原受测提交，后续清理夹具由本机验证。

## 清理与历史

SSH 最终 **38/38**。G2 用最后一次连接删除 12 个文件和 5 个空目录，原连接确认 17 项全部缺失。远端脚本、归档、回执与输出已不可用。控制端的 253 份原始私有记录和 SQLite 文件清理前后摘要一致，完整性检查通过，逐行摘要与 G1 预存值匹配。D/E 保留 SUCCEEDED（0），F 保留 CANCELLED（-15）及 CANCEL_REQUESTED。原 claim 仅有格式证据，包含它的完整回执摘要首次取自 G1。

## 限制

未实测真实网络中断、远端重启、崩溃或掉电耐久性。非交互登录初始化尚未核实。同 UID 无对抗隔离，不能据此确认个人身份。没有任意故障下恰好一次执行、硬配额或任意进程树取消保证。未实现完整可恢复日志同步。可选外部进程关联 Q28、个人 UID、受管 EasyTier 执行、多机调度及环境和依赖可移植性均未获本次实机验收。结论不延伸到 p9、p11、其他 Linux 部署、任意程序或多进程训练。

## 最终离线核对

- `git diff --exit-code 839083e -- src .github pyproject.toml` 退出 0。保留 A–F 和 G1 原文，复用原归档身份和托管记录。
- 原安装版以隔离模式只读核对审批、提交、32 组 D/E/F 通信、E 注入记录、事件及输出。响应校验器接受 1 份合成成功响应，拒绝 10 份异常输入。实机后独立回读 G2 四份私有记录，与批准材料、分派次数和响应摘要相符。
- Windows 定向检查通过 20 项、38 个子测试。原安装版复算规范向量及 G1、G2 工具摘要通过。[文件索引及文档检查](../P01/gb-verification.md)覆盖 162 个文件、31 个需求、32 个用例和 21 个固定版本。

```powershell
.venv/p00q-dev/Scripts/python.exe -I -B -m pytest -q --tb=short tests/test_execution.py::test_qualification_script_bytes tests/test_execution.py::test_preflight_request_bytes tests/test_execution.py::test_preflight_mount_filter tests/test_execution.py::test_frame_strict_version tests/test_execution.py::test_reject_invalid_wire tests/test_execution.py::test_protocol_binding tests/test_gate_b_file.py::GateBytes tests/test_gate_c_install.py::GateCBytes::test_unconfirmed_responses tests/test_residual.py::Request
git diff --check
git diff --cached --check
git status --short --branch --untracked-files=all
```
