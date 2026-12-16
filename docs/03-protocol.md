# Protocol and state contract · P02 v1 candidate

已有入口使用以下可测试候选。[托管矩阵](evidence/P02/hosted-839083e.md)已通过，获准 SSH CPU 实测待补，协议尚未冻结。后文 v0 设计保留作范围对照，快照、增量传输及其他阶段字段不进入本候选。

## 已实施的帧与身份

- [编解码](../src/labmoor/execution/codec.py)采用标准库 JSON，按 Unicode 码点排序键，无空白，紧凑分隔符，ensure_ascii=true，非 ASCII 用小写十六进制转义。字符串不做 Unicode 归一化，禁止重复键、非有限数和浮点字段。摘要是 SHA-256 小写十六进制，对 `["labmoor",1,kind,value]` 的规范字节取散列，不含换行。文件身份直接散列原始字节。单位为秒和字节。时间形如 `2026-12-16T01:02:03+00:00`。
- 跨平台向量为 `{"a":"\u6c34 \ud83d\ude80","z":[1,true,null]}`，原文 a 的值为“水 🚀”。kind 为 vector 时摘要为 `697524d8ad7e1d36b542936948e2b2a93bacddf71836e436524eaf5df261e9c2`。另有 [Windows 和 Linux 共用测试](../tests/test_execution.py)。
- 一次客户端调用只发一个规范对象加 LF 后关闭 stdin，总长至多 65536 字节。stdout 同界，必须精确匹配规范编码。stderr 最多 8192 字节，不解释内容。请求字段恰为 operation、payload、protocol_version=1、request_id、schema_version=1。响应回显 operation 和 request_id，额外含 error，成功为 null，失败为固定代码且 payload 为空。无法解析请求时丢弃不匹配的响应。客户端连接 5 秒，单次进程 20 秒，未得到可信答复的变更只准在原主机校对。
- hello 空对象握手返回 version、runner、uid 和 boot。每次网络动作先握手，再执行同一固定摘要的入口。未知版本、UID、调用绑定或摘要不符停止。submit 发送 validate_submission 所列不可变对象。receipt、status、events、reconcile、cancel 发送 run_id、attempt_id、submission_digest。logs 另含 stream、offset、limit，流为 stdout 或 stderr，单次最多 16384 字节，结果含原偏移、流和标准 Base64。
- submit 之前本地生成独立 UUID，plan 覆盖五分钟预览、摘要、预算、操作人、操作及绑定。input 包含规范 manifest、已有入口、实际 argv、cwd、最小环境、snapshot=null。submission 覆盖原 spec、input_digest、审批 ID、计划摘要、SSH 绑定、Runner、到期、Run 与 Attempt，排除请求 ID。不存在设备分配、数据、模型及依赖锁字段。
- 成功响应返回 events、live、boot、cancel_pending，日志另有 log。事件按 Attempt 从 1 递增，含 schema_version、event_id、at、kind、sequence、payload 和三项引用。无任意文本载荷。[重放器](../src/labmoor/execution/evidence.py)校验全量短流，至多 16 项。accepted、supervisor、started 依次证明接受、监督和启动。launch_error 表示未确认启动。控制记录为 cancel_requested 或 deadline、signal_requested、signal_sent 或 signal_unverified。output_error 独立。exited 附退出值、双流长度及截断位。旧前缀、缺口和冲突不推进游标，显式 reconcile 从头补读。
- 错误分协议 INVALID_MESSAGE、INCOMPATIBLE，身份 IDENTITY_MISMATCH、INPUT_CHANGED、APPROVAL_EXPIRED，回执 CONFLICT、MISSING_RECEIPT、INVALID_RECEIPT，运行和存储 PERSISTENCE、UNSUPPORTED_RUNTIME、LOG_UNAVAILABLE、SUPERVISOR_LAUNCH、UNKNOWN。传输、事件缺口和本地错误另报。无自动重试。作业退出值独立于 RPC 成败，具体命令见[操作手册](16-existing-run.md)。

## v0 设计记录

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
