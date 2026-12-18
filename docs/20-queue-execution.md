# P05-B · 本地执行夹具与恢复

[本地队列](19-local-queue.md)已通过 P05-A 限定验收。[ADR-0016](adr/0016-queue-execution.md) 与 P05-B Local [限定通过](evidence/P05/batch-iii.md)。测试边界是一个受信操作系统用户、一个控制端、同一份未回滚的私有目录和显式提供的临时 CPU 测试端。只供受控的开发验证，不能据此批准真实执行。

## 接口与验证入口

使用现有 `queue plan`、`enqueue` 和 `reserve`，仅接收带明确 synthetic 来源的 CPU 请求。`gpu_count` 和 `min_free_mib` 均为 0，无逻辑资源、外部解释器或环境指纹要求。执行入口在 [scheduling.dispatch](../src/labmoor/scheduling/dispatch.py)。传输由测试代码显式注入，此夹具接口没有默认传输、字符串加载插件、SSH 入口或自动调度。[生产 CPU 候选](21-queue-cpu.md)另有入口，不接受合成队项。不要把不可信 Python、任意程序或实际网络适配器传入测试接口。

```python
from labmoor.scheduling import dispatch


def rehearse(home, run, attempt, fixture, artifacts):
    preview = dispatch.prepare(home, run, attempt, fixture, artifacts)
    # Caller reviews the complete preview. apply also requires an independent TTY approval.
    return dispatch.apply(home, run, attempt, preview["plan_digest"], fixture)
```

- `Fixture` 指定已选合成主机和 profile、临时 HOME、普通 UID、系统解释器路径及摘要和一个本地帧回调。回调只收发 v2 字节，调用者负责其可信性、运行时限和隔离。Python 接口无法约束恶意回调。固定单进程夹具，30 秒期限，双流各 65536 B，OMP 线程数 1，TERM 宽限 2 秒，不升级信号。CPU 和内存仅为规划条件，无操作系统级限额承诺。
- `prepare` 由已冻结的清单、入口与 argv 构造 v2 描述符，绑定原 Run、Attempt、批准、预留、请求、夹具身份和明确产物白名单。只读已冻结的快照，不重选工作区。新的预览替代同次旧预览，时限不超过原队列许可。`apply` 接受执行计划摘要，另经交互确认，随后重算计划、资源和身份。入队确认不授予执行权。过期、旧摘要、能力不足或更换目标均拒绝。
- `queue show`、`queue list` 可查看当前阶段及已绑定的 `local_fixture`。队列 JSON 的 `execution=not_submitted` 和 `dispatch_eligible=false` 仅指远端派发。已消费的夹具尝试也可用既有离线 `status`、`events`、`summary` 查阅，`local_fixture=true`。旧 apply、远端刷新、信号和同步路径拒绝这些记录。不要在同一私有目录交替运行旧版控制器。
- `dispatch.reconcile(home, run, attempt, fixture)` 只向同一夹具请求原回执。`dispatch.recover` 用相同参数单独确认并取回当前终态 Attempt 的清单产物。每个文件都核对分块、前缀、世代、整件摘要与独立末尾复读，按 Attempt 发布并读回。若需要失败尝试的产物，应在预留下一次之前取回。没有为此模式实现日志续传、取消、历史尝试下载或清理。

## 持久化与恢复

| 最后已提交的事实 | 恢复行为 |
|---|---|
| RESERVED，无意图 | 无传输。确认或写事务中断不消费执行批准，可在时限内重新核对与批准。资格变化只更新检查，保持原预留 |
| PREPARING | 执行批准、计划、同一 Run 和 Attempt、提交摘要与准备意图已原子落盘。仅首次调用可握手和分块准备。重放 apply 只读。可用 `abort_unsent(home, run, attempt)` 确认撤销，事务检查成功才记 NOT_SENT 并释放。即使原调用稍后完成传送，也无法取得提交权。可能留有未清理的临时副本 |
| IN_FLIGHT | 最终复检与提交意图已落盘，包括刚写完但尚未发送的崩溃窗口。只有取得该转换的调用可尝试一次 submit。执行事实从 UNKNOWN 开始。超时、丢回执、boot 不一致、事件断裂、无法确认启动或控制器重启均保留占用，只校对原身份。没有回执也不能重投 |
| 已验证 exited | 执行事实和释放在同一事务生效。成功需启动证明，终态不可回退。只有 FAILED 或 NOT_SENT 且仍有预算和时限时才回到 QUEUED。新尝试需手工预留、生成新摘要、独立批准，固定原夹具和输入。用尽则 EXHAUSTED。旧 Attempt 迟到不能改写当前行 |
| 已发布产物 | 校验与执行分开，取回失败不改变退出事实。若发布后本地记账中断，仅允许重读相同字节，不覆盖漂移内容 |

撤销后每次开始新块前都会复核状态，提交前还有一次单独的事务检查。已经通过检查的在途传输可能继续，不能从撤销推断零残留。取回确认后和每次读块前重新核对当前 Attempt。离线执行视图同时检查队列记录与历史尝试的完整关联。

复用 SQLite 版本 1 的 `plans`、`runs`、`audit`。当前尝试与 `queue_runs` 交叉核验。新批准在同事务把上一条已终结的执行行存入 `queue_history`，保留原计划、批准、回执和事件，再写入同一 Run 的新 Attempt。行或摘要不一致即停止。事务期间不进行传输或用户交互。调用异常后先读状态，不按异常名称推断能否重试。只保证单一台账中每个执行意图至多一次消费，不保证进程恰好启动一次。

## 复现

从源码树运行 `python -m pytest -q tests/test_dispatch.py`。纯本机替身构造可核对的 v2 消息，模拟失败和并发。普通 Linux 用户另执行 [RealPipe](../tests/test_dispatch.py)，在独立临时目录调用原 p03.1，丢弃提交响应，以新控制端进程恢复指定小文件。测试替代交互确认，不接触真实库存或节点。
