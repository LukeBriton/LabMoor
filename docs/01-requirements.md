# 需求基线 / Requirements

状态：proposed；M=must for indicated phase, S=should, L=later. IDs stable; changes via ADR or tracked requirement revision. 验收见 qualification 与 roadmap。

| ID | 优先/阶段 | 要求与可观测验收 |
|---|---|---|
| R01 | M/P01 | 本地开发不依赖远端在线；本地 Git/IDE/Agent；离线访问本地状态。 |
| R02 | M/P01 | LLM 凭证不上传；SSH host key 验证，私钥留控制端；配置及输出脱敏。 |
| R03 | M/P01 | 多 SSH 主机、结构化探测，记录来源、UTC 与过期状态；区分驱动、runtime、toolkit。 |
| R04 | M/P02 | Job ID、attempt ID、远端 durable receipt；重复提交不产生重复执行；同 ID 不同内容冲突。 |
| R05 | M/P02 | 关闭 IDE/SSH 或控制端后，在已批准且实测的服务器政策下继续执行；记录 exit code。 |
| R06 | M/P02 | 进程身份和所有权校验；取消意图、信号与最终退出分别记录；不触碰他人任务。 |
| R07 | M/P02 | 网络状态与执行状态分离；提交结果不明需同节点 reconciliation；不可达不自动跨节点重试。 |
| R08 | M/P03 | 不可变 source snapshot（含选择的未提交内容）；digest 验证、原子发布；拒绝半成品。 |
| R09 | M/P03 | 日志远端持久化并增量回收；断点、截断/轮转、去重、最后同步时间；失败可重试。 |
| R10 | M/P03 | artifact allowlist、体积限制、路径/符号链接安全；大型数据/模型默认不上传或下载。 |
| R11 | M/P04 | 环境声明、依赖锁定、平台与构建输入指纹；可复用、不可变、构建失败隔离；smoke test。 |
| R12 | M/P04 | dataset/model 逻辑 ID 和版本/路径映射；缺失资源可诊断；不擅自下载或搬运。 |
| R13 | M/P05 | GPU 数量、UUID、显存 MiB、其他资源过滤；fresh probe；用户级锁；best effort 无独占保证。 |
| R14 | M/P05 | 本地队列与等待理由、可配置重试预算；新 attempt 明确归属；禁止模糊状态重试。 |
| R15 | S/P06 | 本地 Web UI、日志、指标、TensorBoard 兼容；标记 stale data；默认 loopback。 |
| R16 | S/P07 | 本地 MCP/CLI JSON；只读与写操作权限分级；显式审批；无任意 shell。 |
| R17 | S/P08 | 可选常在线控制器、持久通知队列、飞书/Discord adapter；去重、授权与敏感操作确认。 |
| R18 | S/P09 | 明确 checkpoint 适配协议；完整性验证；原作业已终止才跨机恢复；记录血缘。 |
| R19 | M/all | 无 sudo 默认路径；失败时 fail closed；不改变系统、他人作业及管理员政策。 |
| R20 | M/all | CLI 稳定错误码、机器可读输出、可测试协议；本地 Windows/Linux、真实远程 Linux 分级验证。 |
| R21 | M/all | 日志与本地台账可备份；操作审计；清理必须显式且只限 LabMoor 所有对象。 |
| R22 | L/P09 | Slurm adapter、可移植恢复、可选 broker 高级部署；未承诺实时 GPU 迁移。 |

## 非功能约束
- 正确性优先于低延迟。提交/取消未知时禁止伪造成功；以可恢复记录为准。
- 小规模个人集群（初始目标 2–10 台）而非百万级调度。性能阈值 P00 后依据真实网络与数据测量。
- 启动/查询不得隐式启动训练、升级环境、开放网络服务；配置只读验证无网络副作用。
- 不默认将代码、日志、文件或模型传给第三方；外部通知默认只发送摘要且明确 opt-in。
- 可移植性、无障碍及 i18n 是 UI 后续验收项；不能阻碍 P01–P05。
