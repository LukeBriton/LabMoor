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
| Plan | 执行计划 | Versioned proposal with costs, alternatives, evidence and expiry |
| Approval | 批准记录 | Scoped authority to consume a specific plan |
| Apply | 应用计划 | Verify authority, bind inputs and dispatch within approved bounds |
| External environment | 外部环境 | User-managed reference with time-scoped evidence |
| Managed environment | 受管环境 | Versioned prefix published after validation |
| Adoption | 只读关联 | Observe an existing resource without taking control |
| Experiment group | 实验组 | Related runs for comparison |
| Research Pilot | 研究试点 | Independent v3 execution candidate with a local workbench |
| Workbench | 研究工作台 | Loopback browser interface for the same controller and ledger as the CLI |
| Submission fence | 发送围栏 | Durable transition before a submission could reach a host |
| Original Attempt recovery | 原尝试恢复 | Check the first host and existing receipt without dispatching again |
| Admission | 准入 | Check declared resources, actual observations, bindings and cooperative reservations |
| Storage budget | 存储预算 | Local per-node limit shared across projects on one controller, separate from GPU memory and site quotas |
| Storage charge | 存储预算占用 | Bytes counted against the budget using pending requests, deployment costs and verified retention evidence |
| Retained storage | 留存占用 | Files remaining in a managed deployment at the time of an approved measurement |
| Runtime verification | 运行时核验 | Runner checks the actual interpreter, imports and requested device before releasing the entry point |
| Sealed output | 封存输出 | Terminal record of size and identity, with a content digest for transferable files |
| Remote checkpoint | 远端检查点 | Indexed metadata only in the research pilot |
| Cooperative trust | 协作信任 | Explicit trust in a specific reviewed shared path subject to residual replacement risk |
| Local brief | 本机实验摘要 | Expiring, explicitly shared static projection for a local read-only MCP client |
