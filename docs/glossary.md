# Terminology / 术语

| English | 中文 | Meaning |
|---|---|---|
| Controller | 控制器 | Intent, local ledger, scheduling, reconciliation |
| Runner | 执行器 | User-level remote execution and receipts |
| Broker | 常在线代理控制节点 | Optional persistent control/notification service |
| Run | 实验运行 | Logical experiment, one or more attempts |
| Attempt | 执行尝试 | One execution identity, fixed host |
| Snapshot | 代码快照 | Immutable content addressed deployment |
| Receipt | 回执 | Durable remote execution evidence |
| Reconciliation | 状态校对 | Compare local intent with remote evidence |
| Observation | 观测状态 | Fresh/stale/unreachable; not execution state |
| Artifact | 实验产物 | Logs, metrics, checkpoints, other outputs |
| Environment fingerprint | 环境指纹 | Versioned inputs and compatibility constraints |
| Best-effort scheduling | 尽力调度 | No hard GPU isolation on unmanaged hosts |
