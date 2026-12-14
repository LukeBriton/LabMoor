# Phase plan and gates

All phases pending at initialization. P00 first. Maintainer acceptance required before next phase. Phases are not estimated delivery dates. The initial package is not an accepted phase.

| Phase | Scope | Exit evidence / acceptance |
|---|---|---|
| P00 | Research, requirements, ADRs, threat/failure model, candidate reuse | Compare real source/tests/licenses for Pueue, jobd, slurm-mcp, ssh-scheduler, ClearML; identify reuse vs custom, baseline host questionnaire, choose runner/transport, confirm requirements and license decision or private-only policy. No remote activity unless separately authorized. |
| P01 | Local inventory, SSH probe, doctor, structured errors | Mock/offline fixtures + Windows/Linux checks; with explicit consent read-only real host probe; no secret exposure; stale states. |
| P02 | Independent runner and durable job lifecycle | Freeze protocol v1; harmless authorized CPU job; disconnect after acceptance and after spawn-before-response; reconnect; exit receipts; PID identity; cancel; no duplicate attempt; policy compatibility. |
| P03 | Snapshot deployment and artifact/log pull | Dirty tree capture, secret exclusions, path attacks, checksum/atomic publish, interrupted upload/pull, log rotation/truncation, later edit isolation. |
| P04 | Environment and logical resources | Existing environment first; at least one approved build adapter, failed build isolation, compatibility smoke test on two authorized nodes if available; missing data/model diagnostics. |
| P05 | Multi-node scheduler and local queue | Simulated then approved resource probes; stale rejection, cooperative lock, external contention, bounded retry, unknown submission no relocation, deterministic score. |
| P06 | Dashboard and metric integration | Local API/UI; Windows/Linux, responsive layout, keyboard/accessibility, stale display, local cached logs, TensorBoard event compatibility. |
| P07 | MCP/Agent integration | Scoped tools, explicit approval, injected log ignored, Codex local integration without transmitting credentials; end-to-end test. |
| P08 | Optional broker + notifications | Decide controller ownership and credentials; authorized test of long-lived broker, bot identity/replay handling, offline buffering and dedup; no public service by default. |
| P09 | Checkpoint recovery, optional Slurm backend, release qualification | Proven checkpoint adapter + lineage, remote reboot/migration test with approval; package, licenses, docs, supported matrix, reproducible release; defer Slurm if unavailable. |

## MVP definition
P01–P05 accepted: CLI end-to-end local snapshot -> remote detached execution -> network loss -> reconnect -> verified artifacts, with environment reuse and best-effort multi-host selection. P00 accepted prerequisite. UI/MCP/bot are later features; no feature promise without qualification.

## Gate procedure
1. Maintainer authorizes phase and any remote actions separately. Confirm scope and expected evidence; write phase plan in `docs/evidence/Pxx/`.
2. Agent records start Git status; reviews baseline, implements/tests with narrow changes. Keep real host data sanitized outside Git unless approved.
3. Record exact commands, versions, actual outcomes, changed files, test mapping, limitations, and decisions; include failure logs where safe. Do not claim unavailable platform qualification.
4. Mark review-ready in status only with evidence; stop. Maintainer may accept, request fixes, or waive a specific requirement with recorded rationale (never waive security by silence).
5. Commit/push only with explicit approval; record final revision when available. No phase advancement merely because tests passed.
