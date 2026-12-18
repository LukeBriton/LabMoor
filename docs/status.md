# 项目台账

| 阶段 | 状态 | 依据与下一步 |
|---|---|---|
| P00 | accepted | [维护者验收](evidence/P00/acceptance.md)，含 [P00-Q](evidence/P00/p00-q.md) |
| P01 Core | accepted | [维护者验收](evidence/P01/acceptance.md)限于已验证的 0f4b712 范围。A2 可另批 |
| P01-N · Gate B | accepted in scope | 维护者接受[受信覆盖网实测](evidence/P01/trusted-overlay.md)的单次 Windows 提升模式 p10 系统巡检及清理。保留[首次未解释的系统路由差异](evidence/P01/gate-b-operation.md)及[独立路由诊断](evidence/P01/route-diagnostics.md) |
| P01-N-I · 生产 CLI 集成 | accepted in scope | [维护者限定验收](evidence/P01/integration-acceptance.md)。fd78e48 [四项托管验证](evidence/P01/integration-qualification.md)通过。p10 一次撤销、两次独立巡检、清理及离线核验通过。范围见 [ADR-0011](adr/0011-managed-integration.md) |
| P01 | closed | 2026-12-16 按当前已验证的产品范围关闭。保留 [p9 NVIDIA 故障](evidence/P01/nvidia-incident.md)及首次 Windows 路由差异。每次真实操作仍须独立授权 |
| P02 | accepted and closed in scope | 2026-12-17 UTC [维护者限定验收](evidence/P02/acceptance.md)。原 Windows 控制端、p10 协作共享 UID、节点本地存储、既有覆盖网、CPU 直接子进程。D 仍未通过，D 与 E 合并满足运行中恢复，F 在直接子进程范围通过。[G1 核查](evidence/P02/p10-residual.md)及 [G2 清理](evidence/P02/gates.md)完成，SSH 38/38，17 项均已移除。[协议 v1](03-protocol.md) 限定冻结，[ADR-0012](adr/0012-existing-run.md) 按实测范围通过 |
| P03 | accepted and closed in scope | 2026-12-18 UTC [限定验收矩阵](evidence/P03/acceptance.md)经维护者批准。保留[Q2 失败与 Q3 修正](evidence/P03/q3.md)。[Q4 复验](evidence/P03/q4.md)、[A/B 与控制端关机恢复](evidence/P03/field-matrix.md)通过。[清点](evidence/P03/inspection.md)及[清理](evidence/P03/closeout.md)完成，33 项均缺位，SSH 32/32。[ADR-0013](adr/0013-snapshot-workflow.md) 限定通过，[协议 v2](evidence/P03/protocol-v2.md) 限定冻结 |
| P04 | qualification candidate · field evidence incomplete | [Batch I](evidence/P04/batch-i.md) 托管、[Batch II](evidence/P04/batch-ii.md) 未识别和 [Batch III](evidence/P04/batch-iii.md) 链接定位已获认可。[Batch IV](evidence/P04/batch-iv.md) 单独核实链接，物理目录阶段拒绝，未到达标记。本批 SSH 1/1 加 1/3，累计 4 次，无剩余授权。无现场 E0、静态指纹或执行结论。E3 限同机合成 CPU 检查。[ADR-0014](adr/0014-local-environments.md) 待裁决，P04 未验收 |
| P05–P09 | pending | 尚未开始，实施须另行授权 |

继续私有开发。[ADR 裁决](adr/README.md)按范围生效。
