# 项目台账

| 阶段 | 状态 | 依据与下一步 |
|---|---|---|
| P00 | accepted | [维护者验收](evidence/P00/acceptance.md)，含 [P00-Q](evidence/P00/p00-q.md) |
| P01 Core | review-ready | [修正版本四组 CI](evidence/P01/hosted-0f4b712.md)全部通过，[A-G](evidence/P01/gpu-gate.md)真实逐卡通过，[A1](evidence/P01/nvidia-incident.md)保留故障对照。待维护者验收，A2 可另批 |
| P01-N · Gate B | 预检受阻 | [独立诊断](evidence/P01/gate-b-diagnostic.md)中 Core 版本查询 10 秒超时。指北配置已在本机私有目录导入，仍需解决配置兼容性和普通权限运行问题。未组网，不阻塞 Core 评审 |
| P02–P09 | pending | 需要前序阶段验收与另行授权 |

继续私有开发。[ADR 裁决](adr/README.md)按范围生效。
