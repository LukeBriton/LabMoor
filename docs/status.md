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
| P04 Core | accepted and closed in scope | [维护者限定验收](evidence/P04/acceptance.md)与 [ADR-0014](adr/0014-local-environments.md) 限 `be380e7` 的本机外部关联、可信 CPU 检查、受限离线构建与同机复建、逻辑资源映射和证据边界 |
| P04 Field | blocked | [Batch V](evidence/P04/batch-v.md) 物理基目录 `other_write`，累计 SSH 5 次，无剩余许可。无现场关联或指纹，单独跟踪 |
| P04 Advanced | deferred | 项目兼容、通用 Conda、GPU、E4 与环境感知执行另行实施和验证 |
| P05-A | accepted in scope | [Batch II](evidence/P05/batch-ii.md)，`d7bccac` 四格通过，[ADR-0015](adr/0015-local-queue.md) 限本地规划、不可变队列和协作预留 |
| P05-B Local | accepted in scope | [Batch III](evidence/P05/batch-iii.md)，`713f531` 四格通过。[ADR-0016](adr/0016-queue-execution.md) 限受控 CPU 夹具、台账衔接、独立批准与恢复 |
| P05-C | accepted in scope | [维护者裁决](evidence/P05/acceptance-c.md)与 [ADR-0017](adr/0017-queue-cpu.md) 限 `b35d804` 单节点生产 CPU，首份回执仅 accepted，校对原 Attempt 后确认成功。SSH 17/19，16 项均缺位，无后续许可。P05 仍开放 |
| P05-D | accepted in scope | 维护者接受 `06e28ac` [本机与托管四格](evidence/P05/batch-v.md)及 [ADR-0018](adr/0018-placement.md) 已验证的放置修订，未包含现场多机执行 |
| Research Pilot · P04 Field / P05-D Field / P05-E / P06 | in progress | [ADR-0019](adr/0019-execution-modes.md) 原则批准，[一次性范围](adr/0020-research-pilot.md)包含独立候选、真实环境及本地工作台。P04 原阻塞证据保留，P05 开放 |
| P07–P09 | pending | 仅允许在主流程可用后考虑 P07 本地窄接口 |

继续私有开发。[ADR 裁决](adr/README.md)按范围生效。
