# 项目台账

| 阶段 | 状态 | 依据与下一步 |
|---|---|---|
| P00 | accepted | [维护者验收](evidence/P00/acceptance.md)，含 [P00-Q](evidence/P00/p00-q.md) |
| P01 | awaiting cross-platform qualification | [A-G](evidence/P01/gpu-gate.md)真实逐卡通过，[A1](evidence/P01/nvidia-incident.md)确认 NVML 错配。A2 未执行。[托管矩阵](evidence/P01/hosted-91cacde.md)三组通过，Windows 3.11 失败，已在工作树修正，待新 SHA 复核。[独立 Gate B](evidence/P01/gate-b-preflight.md)预检中 Core 版本查询超时，权限及配置尚待解决，未组网 |
| P02–P09 | pending | 需要前序阶段验收与另行授权 |

继续私有开发。[ADR 裁决](adr/README.md)按范围生效。
