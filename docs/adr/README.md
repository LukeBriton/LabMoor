# Architectural decision records

依据 [P00 验收](../evidence/P00/acceptance.md)。已接受的决策变更须另作记录。

| ADR | 状态 | 生效范围 |
|---|---|---|
| [0001](0001-local-first.md) | accepted | 本地优先、单一写者 |
| [0002](0002-stack.md) | accepted in part | 本地 Python、打包和依赖政策 |
| [0003](0003-runner-transport.md) | proposed | 仅 P01 系统 OpenSSH 只读基线获批 |
| [0004](0004-license.md) | proposed | 保持私有，未选公开许可 |
| [0005](0005-language.md) | accepted | 开发与文档语言 |
| [0006](0006-plan-and-identity.md) | accepted in part | 计划和身份原则，具体实现待验 |
| [0007](0007-connectivity.md) | proposed | 接入分层和可替换连接端点的实现边界 |
| [0008](0008-managed-easytier.md) | proposed | 可选受管核心、单目标转发与独立审批 |
| [0009](0009-managed-windows-policy.md) | accepted in part | 普通权限优先，已提升控制端仅可显式另批。实现细节与运行资格待验证 |
| [0010](0010-route-evidence.md) | accepted in part | 诊断与巡检分开授权，可独立批准受信覆盖网动态选路。实现与运行验收待证据 |
