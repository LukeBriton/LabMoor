# 上游研究范围与复查方法

[固定版本证据与许可](evidence/P00/upstream.md) · [逐项需求映射](evidence/P00/matrix.md) · [路线比较](evidence/P00/strategy.md)

| 优先级 | 项目 | 影响决策的证据 |
|---|---|---|
| 直接替代 | Weft、LabGPU | 原生 Windows、OpenSSH 别名、无 sudo、断线、快照和凭证。先评估直接采用和上游贡献 |
| 执行和队列 | Pueue、jobd、slurm-mcp、ssh-scheduler、GPU Task Spooler、mle-scheduler | 启动确认丢失、取消身份、共享 GPU、重试预算、日志与依赖成本 |
| 环境及科研管理 | ClearML、ClearML Agent、SkyPilot、dstack、Dora、Conda、Micromamba、conda-lock、conda-pack、uv、Pixi、Mutagen、nvitop | 分开比较环境、资源描述、传输和追踪的能力，避免预设完整平台 |

复查先锁定版本，记录仓库、日期、提交、实现及测试路径、维护与发布样本、SPDX 或待核事项。分别标识文档声明、源码审查、本地复现和真实主机资格。审查升级时重新映射 R01–R31，明确哪些发现会改变路线。实测与复用须另行授权，不把 README、模拟或上游测试文件当作已通过的主机验证。
