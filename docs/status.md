# 项目台账

| 阶段 | 状态 | 依据与下一步 |
|---|---|---|
| P00 | accepted | [维护者验收](evidence/P00/acceptance.md)，含 [P00-Q](evidence/P00/p00-q.md) |
| P01 Core | accepted | [维护者验收](evidence/P01/acceptance.md)限于已验证的 0f4b712 范围。A2 可另批 |
| P01-N · Gate B | accepted in scope | 维护者接受[受信覆盖网实测](evidence/P01/trusted-overlay.md)的单次 Windows 提升模式 p10 系统巡检及清理。保留[首次未解释的系统路由差异](evidence/P01/gate-b-operation.md)及[独立路由诊断](evidence/P01/route-diagnostics.md) |
| P01-N-I · 生产 CLI 集成 | accepted in scope | [维护者限定验收](evidence/P01/integration-acceptance.md)。fd78e48 [四项托管验证](evidence/P01/integration-qualification.md)通过。p10 一次撤销、两次独立巡检、清理及离线核验通过。范围见 [ADR-0011](adr/0011-managed-integration.md) |
| P01 | closed | 2026-12-16 按当前已验证的产品范围关闭。保留 [p9 NVIDIA 故障](evidence/P01/nvidia-incident.md)及首次 Windows 路由差异。每次真实操作仍须独立授权 |
| P02 | awaiting qualification | 维护者接受[托管复验](evidence/P02/hosted-839083e.md)、[共享 UID 协作候选模型](adr/0012-existing-run.md)、[p10 预检 A](evidence/P02/p10-preflight.md)、[测试文件创建 B](evidence/P02/p10-file.md)、[首次安装 C](evidence/P02/p10-install.md) 和 [Q6 握手](evidence/P02/p10-handshake.md)。维护者认可 [D 的正面证据](evidence/P02/p10-disconnect.md)，D 缺运行中观测，仍未通过。维护者接受 [E 的本机确认丢失模型](evidence/P02/p10-lost-ack.md)，D、E 合并满足运行中恢复要求。维护者接受 [F 的直接子进程取消](evidence/P02/p10-cancel.md)，SIGTERM 和等待结果 -15 相符。[G1 残留核查](evidence/P02/p10-residual.md)已核对 17 个对象，六个原进程均已消失。累计 37/38 次 SSH，[G2 清理提案](evidence/P02/p10-residual.md#清理申请)待独立批准。协议 v1 和 ADR-0012 未冻结 |
| P03–P09 | pending | 尚未开始，实施须另行授权 |

继续私有开发。[ADR 裁决](adr/README.md)按范围生效。
