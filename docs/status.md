# 项目台账

| 阶段 | 状态 | 依据与下一步 |
|---|---|---|
| P00 | accepted | [维护者验收](evidence/P00/acceptance.md)，含 [P00-Q](evidence/P00/p00-q.md) |
| P01 Core | review-ready | [修正版本四组 CI](evidence/P01/hosted-0f4b712.md)全部通过，[A-G](evidence/P01/gpu-gate.md)真实逐卡通过，[A1](evidence/P01/nvidia-incident.md)保留故障对照。待维护者验收，A2 可另批 |
| P01-N · Gate B | 离线验证部分通过，真实运行待授权 | [补齐依赖后的对照](evidence/P01/gate-b-resolution.md)通过版本和合成语法检查。指北配置可显式转换，待确认普通用户上下文、通信范围及隔离。未组网，不阻塞 Core 评审或 P02 |
| P02–P09 | pending | 需要前序阶段验收与另行授权 |

继续私有开发。[ADR 裁决](adr/README.md)按范围生效。
