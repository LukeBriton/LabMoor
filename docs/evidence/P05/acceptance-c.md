# P05-C · 维护者限定验收

维护者接受 [P05-C 清理与验收矩阵](closeout.md)及 [ADR-0017](../../adr/0017-queue-cpu.md)，严格限于矩阵的已验证范围。受测实现 `b35d8043060cf16ae7faa783d569ad553059a489`。[本机和托管资格](batch-iv.md)中的开发失败、[现场首次停止及补充批准](field-results.md)和各项未验证分支均保留。

单个可信 Windows 控制端、一份完整台账、原 p10 协作共享普通账户与节点本地存储。生产 CPU 队列冻结 81 B 快照，系统观测、能力、执行分开批准。限定接受有界 SSH 双流、单节点原尝试校对、结果取回与另批的逐项精确清理。一次提交只收到 `accepted`，`START_UNVERIFIED` 时保留占用，另一控制进程经批准核实原事件前缀、启动及退出 0。这验证保守处理异步确认。现场未丢失确认，不保证恰好一次。共 17/19 次 SSH，16 项均确认缺位，无剩余许可。

Batch V 启动时 `git status --short --branch --untracked-files=all` 仅 `## main...origin/main`，HEAD、上游及 `git ls-remote --exit-code origin refs/heads/main` 实读均为 `ae580b6f79113c894bb8392519e8ac5a62c88ead`。沙箱 Schannel 无凭据后在原用户上下文只读核实。与受测实现相比 src、tests、examples、打包及工作流均无差异。

P05 仍开放。未接受多机现场调度、GPU、对抗隔离、系统资源强制、研究时长、真实丢确认或远端重启恢复。P05-A、P05-B Local 和 P04 Core 原范围不变，P04 Field 仍因 `other_write` 受阻，Advanced 延期。
