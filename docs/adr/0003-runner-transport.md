# ADR-0003: Runner and transport strategy
Status: proposed

Decision candidate: fixed SSH helper invocation plus structured stdin/stdout and resumable file transport; user-level detached supervisor (or Pueue/approved scheduler adapter). No mandatory persistent connection or daemon. Investigate OpenSSH/SFTP on Windows, optional rsync, Pueue, jobd and slurm-mcp. Alternatives: full worker broker, raw tmux, Slurm. Critical uncertainty: logout cleanup policy and crash window between receipt and spawn. Qualify detached lifecycle and identity before GPU runs. Never interpret network failure as permission to relaunch. P00 chooses strategy; P02 freezes protocol after tests.

## P00 复核

建议先用系统 OpenSSH 实现只读检查。P02 首选普通用户每次作业独立监督与持久回执，P03 文件传输首选 SFTP 候选。远端语言、部署包与实际准入按 P01 证据再定。Weft 与 LabGPU 应先按相同硬约束复核，满足时回到直接采用或适配路线。见[路线比较](../evidence/P00/strategy.md)和[执行身份提案](0006-plan-and-identity.md)。

维护者批准系统 OpenSSH 仅用于 P01 只读巡检基线。此项不批准远端连接、执行后端或文件传输。
