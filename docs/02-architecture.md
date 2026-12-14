# Architecture / 架构

状态：proposed. See ADRs; implementation starts only after P00 gate.

```mermaid
flowchart TD
  IDE[Local IDE / Codex] --> CLI[CLI / future MCP]
  UI[Future dashboard / bot] --> CORE[Controller core]
  CLI --> CORE
  CORE --> DB[(Local SQLite + snapshot store)]
  CORE --> T[Transport interface: OpenSSH / SFTP]
  T --> A[Linux runner A]
  T --> B[Linux runner B]
  A --> R[(Run receipts / logs / environments)]
  B --> S[(Run receipts / logs / environments)]
```

## Components
- Controller: local authoritative intent, host inventory, snapshot builder, scheduler, artifact pull, ledger, reconciliation. Optional background service later; local CLI may run one-shot. No mandatory inbound ports.
- Runner: minimal user-level helper, validates signed-in SSH identity and manifest, durable per-attempt record, starts detached supervisor/approved backend, writes output and completion receipt. No LLM, no general HTTP service in initial topology.
- Transport: system OpenSSH with existing host aliases/known_hosts, structured RPC over stdin/stdout, SFTP baseline candidate; do not concatenate untrusted shell strings. Probe transfer capabilities; rsync optional (Windows availability not assumed). Remote command fixed to trusted helper path/protocol, user arguments transmitted as data.
- Environment adapters: existing env read-only first; conda/micromamba or uv selected after baseline. Build staged immutable env and mark complete only after tests. Local wheel/cache strategy where remote internet restricted; no unapproved downloads.
- Scheduler: filter hard requirements; rank by env/data locality, queue and risk; timestamps mandatory. Admission cannot enforce isolation from non-cooperating users. Remote per-user locks + final recheck.
- Ledger: SQLite single-controller writer or serialized transactions, versioned migrations, backup/restore. Remote receipts are authoritative for actual local execution, local ledger authoritative for intent. Avoid shared SQLite over network FS. If multiple controllers proposed, require explicit ownership/fencing protocol.
- UI/MCP/Bot: same core operation contracts; UI not responsible for scheduling. Broker is optional and must not become a mandatory dependency of already running jobs.

## Proposed storage
Local platform-specific config/state/data (decide path convention before P01); per-project manifest tracked in Git, private inventory outside repository. Remote configurable root under user's authorized storage, e.g. `.labmoor/{runner,snapshots,environments,runs,cache}`. `runs/<run_id>/<attempt_id>/` contains intent, receipt, stdout/stderr, events and artifact metadata. Dataset/model paths resolved outside snapshots, never implicitly copied. Directory permissions restrictive; all path components validated; no symlink escape.

## Failure domains
Controller crash: remote job continues; reconcile ledger. Network partition: no fresh information; no duplicate relocation. Runner crash: durable evidence may be incomplete, mark unknown until process identity/receipt reconciled. Host reboot: boot identity changes; mark interrupted only with evidence; explicit restart policy. Disk full: surface failure and preserve evidence where possible. Remote policy may terminate user jobs; do not evade policy.

## Security boundary
SSH auth is transport identity, not authorization of arbitrary commands. Treat a shared UID or compromised remote host as untrusted; do not send secrets. Controller cannot enforce protections against remote admins/same UID. No public bind by default. See security document.

## Extension interfaces (not implemented)
Transport, RunnerBackend, EnvironmentBackend, ArtifactStore, ResourceProbe, NotificationAdapter; keep abstractions narrow until two real implementations justify generalization. Define versioned request/response before coding remote execution.
