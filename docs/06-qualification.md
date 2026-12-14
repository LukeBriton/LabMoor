# Verification and qualification plan

## Test tiers
T0 pure local unit tests: no network or GPU. T1 controlled local Linux runner/process integration (temporary directories; no real research jobs). T2 mock/fault-injected SSH and transfer: simulate network cuts, ambiguous ACK, disk/permissions. T3 real authorized Windows local + Linux SSH CPU jobs. T4 real authorized GPU and environment builds. T5 optional multi-host broker/mobile and reboot, with separate approval. A tier passing never implies later tiers pass.

| Case | Phase | Observable oracle |
|---|---|---|
| Q01 invalid manifest / missing values | init/P01 | nonzero exit, no side effects |
| Q02 unreachable host / stale probe | P01 | observation unavailable with timestamp; offline local state intact |
| Q03 host-key mismatch | P01 | failure, no auto-accept or remote mutation |
| Q04 close IDE/SSH/controller | P02 | harmless job continues, receipt + full output after reconnect |
| Q05 drop ACK after submit; concurrent duplicate | P02 | one attempt, same receipt or explicit UNKNOWN, no second start |
| Q06 crash at receipt/spawn/identity boundaries | P02 | reconcile or stop safely, no assumed exactly-once |
| Q07 PID reuse / wrong owner / cancel race | P02 | no wrong signal; cancellation evidence correct |
| Q08 controller restart and remote reboot | P02/P09 | correct boot identity and interruption semantics, no duplicate |
| Q09 partial upload/digest mismatch | P03 | no published invalid snapshot or job launch |
| Q10 dirty tree edits after submit | P03 | running snapshot unchanged |
| Q11 secrets, traversal, symlinks, archive bombs | P03 | denied without leak/escape; bounded handling |
| Q12 partial pull, rotation/truncation/UTF-8 | P03 | correct byte recovery, generation and cursor; no duplicates |
| Q13 build failure/disk full | P04 | incomplete env not reusable; other runs unchanged |
| Q14 mismatched CUDA/driver/toolkit | P04 | distinct fields, clear incompatibility or approved test |
| Q15 dataset absent/weight version mismatch | P04 | fail preflight, no silent download |
| Q16 GPU race/stale observation | P05 | best-effort only; recheck/queue; no other-user intervention |
| Q17 partition and multi-node retry | P05 | ambiguous attempt remains bound; no relocation |
| Q18 cached UI + stale badges | P06 | usable offline, no fabricated real-time data |
| Q19 malicious log/bot message | P07/P08 | no command execution, no secret exfiltration |
| Q20 checkpoint partial/migration | P09 | checksum/compatibility/termination proof before resume |

## Host qualification record template
Host alias (sanitized), authorized scope, date/time UTC, client OS/Python/OpenSSH, server distro/arch/boot ID redacted as needed, actual UID independence (known/unknown), shell, writable root and capacity, NVIDIA driver/GPU access, CUDA runtime/toolkit separately, package manager and network availability, login cleanup policy, allowed test command/time, actual observations, failures, cleanup and operator approval. Do not put actual IP/user names/secrets in tracked files.

## Initial verification
This archive includes local schema validation tests only. No remote qualification performed; no assumption of Windows pass. CI matrix is proposed and has not run on GitHub. See status and init verification report.
