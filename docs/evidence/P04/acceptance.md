# P04 Core · 维护者限定验收

维护者按[原分项提案](core-proposal.md)接受并关闭 P04 Core，生产实现 `be380e7ed35d5c9db0229fc46bf7cfe0f7fe1d8e`。[ADR-0014](../../adr/0014-local-environments.md)仅在以下实测范围通过。

- R03、R25 / Q14、Q24、Q26。显式本机外部环境关联与静态指纹，保留观测来源、证据等级、时效、漂移检测和批准分离。P01 缓存仅按原范围使用，至多 E0。
- R11、R26 / Q13、Q24。可信解释器及指定导入的有界 CPU 检查，受限离线纯 Python wheel 构建、失败隔离、复用、独立等价复建。E1–E3 均受实际验证入口限制，E3 限同机合成试验。
- R12、R21、R23、R25 / Q15、Q23。本地 dataset 和 model 的逻辑映射与版本检查，绑定授权计划和就绪证据，拒绝缺失或变化。未授予环境感知执行权。

[Batch I](batch-i.md) 与[托管运行 50333298110](https://github.com/LukeBriton/LabMoor/actions/runs/50333298110)四格实际检出均为上述生产 SHA。[Batch V 复验](batch-v.md)含本机 520 通过、64 跳过及安装版 48 模块、两份归档核对。接收时本地 HEAD、origin/main、实际 main 同为 `ca62efbcf0b46411c5a85fb51588b0dfc37f1bc6`，工作树干净，产品、测试、示例、打包与 CI 相对受测版本无差异。保留 P00–P03 的[原裁决及限定范围](../../status.md)，协议 v1/v2 与冻结归档不变。

| 独立事项 | 裁决及边界 |
|---|---|
| P04 Field | blocked。[II](batch-ii.md) 未识别、[III](batch-iii.md) 识别链接、[IV](batch-iv.md) 物理阶段拒绝、[V](batch-v.md) 第二段其他用户写位，均保留原结论。没有实机 E0。不得继续探测既有前缀、放宽策略或改权限 |
| P04 Advanced | deferred。项目兼容、通用 Conda 重建、GPU 环境兼容、E4 与环境感知执行须独立实现和验证 |

在 P00–P03 已接受的基础上，维护者确认 P04 Core 足以授权 P05-A 本地开发。Field 和 Advanced 缺口仍限制相应生产派发与现场验证。没有新增主机、发布或托管授权。
