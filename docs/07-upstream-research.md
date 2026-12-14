# Upstream research plan (P00)

These are candidates, not dependencies and not independently qualified by this archive. Record access date, exact upstream revision/tag, license SPDX and obligations, supported platform, release/maintenance history, actual source paths and tests, and whether claims are verified or only documented.

| Candidate | Inspect |
|---|---|
| https://github.com/Nukesor/pueue | user-level daemon, job queue, persistence/logs, process group and restart semantics |
| https://github.com/musharna/jobd | broker/worker, GPU selection, MCP, partition semantics, deployment assumptions |
| https://github.com/WenzhuoXu/slurm-mcp | SSH bare-metal/Slurm backend, ledger, identity, agent interface, reconnect |
| https://github.com/benblack769/ssh-scheduler | staging, SSH execution, results transfer, Windows support |
| https://github.com/clearml/clearml | tracking, environment/task lifecycle, broker dependency, offline limits |
| https://github.com/clearml/clearml-agent | user-level environments, dependency cache, remote queue semantics |
| https://mutagen.io/documentation/synchronization/ | one-way sync, agent install, security/excludes, Windows |
| https://docs.skypilot.ai/ | job spec/resource abstraction, existing node requirements |
| https://dstack.ai/docs/ | fleet deployment/permissions, GPU scheduling concepts |
| https://docs.astral.sh/uv/ and https://pixi.sh/ | environment lock, platform/accelerator profiles, offline build |
| https://github.com/XuehaiPan/nvitop | NVML queries, GPU identity, license/API |

## Decision worksheet
For each: R01–R22 mapped to native/adapter/missing/unknown; license compatibility; ordinary-user install; Windows control; controller disconnect; remote restart; ambiguous submit/cancel; log resume; GPU ownership; environment immutability; secrets; required services; test evidence. Compare reuse (dependency or adapter), upstream contribution, or own small implementation. Do not copy code before license review. Do not fork or contact maintainers without approval. A README claim is not a verified behavior.

P00 exit: reasoned recommendation with explicit unknowns, no fabricated benchmarks, proposed ADR updates and smallest viable architecture. If an upstream component meets requirements, reuse is favored over reimplementation while retaining LabMoor's local-first control plane.
