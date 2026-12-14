# Protocol and state contract (draft v0)

This is a design contract, not a working wire protocol. Freeze v1 at P02 before exposing it as stable.

## Identifiers and submission
`run_id` (UUID) is logical experiment identity; `attempt_id` (UUID) identifies a particular execution on a specific node. `host_id` is local inventory identity, not hostname alone. `request_id` identifies an operation; `manifest_digest` is SHA-256 of explicitly versioned canonical manifest bytes; `snapshot_digest` identifies frozen content. Record `protocol_version`, `schema_version`, `created_at` UTC RFC3339. Use MiB for GPU memory and bytes for files; no floating time for cursor.

Before sending any submit, commit intent and target to local ledger. Remote side acquires exclusive per-attempt creation lock, validates digest and atomically writes durable receipt before side effects. Same attempt + same digest returns existing receipt; same ID + different digest returns CONFLICT. Reconciliation must distinguish receipt-created from actually started. A crash after spawning but before recording identity is not safe to retry; use supervisor identity/claim and inspect before relaunch; if proof unavailable mark UNKNOWN and require operator. Do not promise exactly-once process execution across arbitrary crashes. No automatic cross-host retry without verified termination; operator override requires explicit risk acknowledgment and audit.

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
