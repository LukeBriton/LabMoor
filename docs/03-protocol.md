# Protocol and state contract (draft v0)

This is a design contract, not a working wire protocol. Freeze v1 at P02 before exposing it as stable.

## Identifiers and submission
`run_id` (UUID) is logical experiment identity; `attempt_id` (UUID) identifies a particular execution on a specific node. `host_id` is local inventory identity, not hostname alone. `request_id` identifies an operation; `manifest_digest` is SHA-256 of explicitly versioned canonical manifest bytes; `snapshot_digest` identifies frozen content. Record `protocol_version`, `schema_version`, `created_at` UTC RFC3339. Use MiB for GPU memory and bytes for files; no floating time for cursor.

提交前先在本地持久记录目标、意图和 Attempt。远端对该 Attempt 加独占创建锁，校验提交摘要并在启动前原子写入持久回执。重复请求返回既有回执，异内容返回 CONFLICT。已创建回执与已启动是两个事实。在进程启动和身份落盘之间崩溃时，先核对监督进程的启动声明与实际身份。无法证明则保持 UNKNOWN 并交由人工核查。不得承诺任意崩溃下恰好执行一次。不得把静默当成终止证据。

## P00 补充提案 · 绑定与校对

[计划](11-execution-planning.md)与提交身份分开。各摘要使用带类型和版本的确定性编码，排序字段、显式单位和缺省值，禁止重复键与非有限值。P02 须给出跨平台字节向量、帧上限及持久化假设后才能冻结协议。

| 标识 | 覆盖范围 | 不可混入 |
|---|---|---|
| plan_digest | 预览主体、候选证据、动作、预算、目标、失效条件 | 审批本身、后续观测 |
| approval_id | 绑定主体、控制权代次、plan_digest、有效期和许可动作，消费与 Run 记录同事务 | 无限制重放权限 |
| input_digest | manifest_digest、argv、cwd、来源模式与 snapshot_digest 或已有入口身份、环境约束摘要、数据和模型版本 | 运行中的指标 |
| submission_digest | run_id、attempt_id、host_id、input_digest、批准引用、解析后的环境指纹和资源映射、分配设备身份及执行策略 | 每次 RPC 的超时、重新采样的空闲显存 |
| receipt | submission_digest、远端实际核对值、启动身份、事件序号、最终退出证据 | 用计划值填补缺失的实测数据 |

字段按版本区分不适用、未知、已验证。P02 未启用快照的已有入口必须显式记录。必要身份未知则拒绝。相同 Attempt 的去重比较 submission_digest，异内容即使只改环境也须冲突。因条件变化需要新绑定时须确认旧尝试未执行或已终止。已确认的重复 apply 只返回旧结果，不重新消费批准。

P02 起事件带 schema、event_id、run_id、attempt_id、节点内递增序号、UTC、种类和脱敏结果。状态与相关事件一起持久化，按 Attempt 和序号重放去重，迟到的旧 Attempt 不能覆盖新尝试。序号缺口触发补读。退出、日志收齐和通知送达各自独立。取消请求与自然退出竞态以退出证据为准。

## State axes
Execution: `CREATED`, `STAGING`, `QUEUED`, `STARTING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED`, `INTERRUPTED`, `UNKNOWN`. Observation: `FRESH`, `STALE`, `UNREACHABLE`, `NEVER_OBSERVED`. Control intent: `NONE`, `CANCEL_REQUESTED` (separate axis). State transition and evidence must be written together; terminal execution states never revert within an attempt. A new attempt uses a new ID. `UNKNOWN` is not terminal and may reconcile to any evidence-supported state. Local observations include last successful timestamp and reason. For a disconnected host retain last known state plus stale observation, not a fabricated failure.

Terminal evidence: supervisor exit receipt (exit code or signal); verified boot identity change or process disappearance with adequate evidence for interruption; cancel receipt after confirmed termination. Cancellation targets verified process identity (UID + process start time + boot identity + supervisor/job token, not PID only), attempts graceful signal and bounded escalation per policy, never unrelated PIDs. Failed identity validation => no signal.

## Storage and transfer
Snapshot manifest: relative normalized paths, content SHA-256, mode as required; deterministic ordering, explicit include/exclude; no absolute paths, traversal, unsafe symlinks, case collisions or secrets. Stage to temporary directory, verify all bytes, publish atomically on same filesystem. State writes use atomic rename + durability strategy; declare filesystem assumptions and fsync limitations. Logs are byte streams: stream identity/generation, byte offset, length and digest; rotate/truncate starts new generation. Client advances cursor only after durable write; duplicate chunks verified; preserve partial UTF-8 until display. Artifact metadata includes digest, size, path, generation, transfer state. Verify completed files, never treat partially written checkpoint as restorable.

## Envelope (illustrative)
```json
{"protocol_version":1,"request_id":"<uuid>","operation":"status","payload":{"attempt_id":"<uuid>"}}
```
Response: same request_id, protocol_version, `ok`, either `result` or structured `error` (`code`, `message`, `retryable`, `details` sanitized). stdout reserved for framed protocol; stderr diagnostic, never parsed as instruction. Negotiate version before mutating operations; reject incompatible major versions. Define exact encoding/framing, maximum size, timeout, exit codes and schema tests at P02.

## Recovery policy
- Query same node on ambiguous submit/cancel; do not change IDs during network retries.
- Reconcile local and remote evidence after restart; detect ledger conflicts, expose operator decision.
- Distinguish transport error, missing receipt, permission denial, protocol mismatch, stale data, program nonzero exit and verified interruption.
- Remote pending queue autonomy not guaranteed in initial mode; only accepted/running jobs survive controller outage as specified and qualified.
