# ADR-0003: Runner and transport strategy
Status: accepted in part (P01, P02)

## P02 限定决定

在 P01 系统 OpenSSH 巡检基线上，接受 [ADR-0012](0012-existing-run.md) 中已有入口的固定 SSH 命令、规范 stdin/stdout 帧、普通用户脱离会话监督及持久回执。范围限[受测的单节点模型](../evidence/P02/acceptance.md)。SFTP、可恢复文件传输、替代执行后端和调度器仍为提案。任何现场操作均需另批。

## 原始候选方案

Decision candidate: fixed SSH helper invocation plus structured stdin/stdout and resumable file transport; user-level detached supervisor (or Pueue/approved scheduler adapter). No mandatory persistent connection or daemon. Investigate OpenSSH/SFTP on Windows, optional rsync, Pueue, jobd and slurm-mcp. Alternatives: full worker broker, raw tmux, Slurm. Critical uncertainty: logout cleanup policy and crash window between receipt and spawn. Qualify detached lifecycle and identity before GPU runs. Never interpret network failure as permission to relaunch. P00 chooses strategy; P02 freezes protocol after tests.

## P00 复核

建议先用系统 OpenSSH 实现只读检查。P02 首选普通用户每次作业独立监督与持久回执，P03 文件传输首选 SFTP 候选。远端语言、部署包与实际准入按 P01 证据再定。Weft 与 LabGPU 应先按相同硬约束复核，满足时回到直接采用或适配路线。见[路线比较](../evidence/P00/strategy.md)和[执行身份提案](0006-plan-and-identity.md)。

P00 时维护者批准系统 OpenSSH 用于 P01 只读巡检基线。该决定当时未覆盖远端执行后端或文件传输。
