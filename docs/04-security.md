# Security, permissions and privacy

Status: proposed. Threat model: shared GPU server, intermittent network, potentially hostile log content, accidental credential inclusion, same-UID peers, compromised remote host, bot abuse. Not a sandbox for hostile training code. Remote operations use ordinary user rights only. [ADR-0009](adr/0009-managed-windows-policy.md) covers the original elevated Windows Gate B session. [ADR-0011](adr/0011-managed-integration.md) separately covers the qualified interactive CLI sessions. Each elevated session requires fresh risk confirmation. Ordinary direct operation needs no elevation.

| Risk | Required behavior |
|---|---|
| SSH MITM | Existing known_hosts; strict verification; operator handles key rotation out of band; no auto-trust. |
| Credential leakage | No API keys, auth.json, .env, SSH private keys, agent forwarding, inherited local env wholesale, proxy/bot tokens on worker; explicit allowlist. Scan staged payload and logs; cannot guarantee detection of all secrets. |
| Same UID | Explicitly report as no isolation; recommend individual accounts; never assume directory mode protects against same UID/admin. |
| Command injection | Fixed remote helper command, typed JSON/argv payload, avoid shell=True, test metacharacters, newline, Unicode, quoting; remote env overrides allowlisted. |
| Path escape | Validate canonical relative paths, resolved roots, symlink/hardlink policy, archive traversal, case collisions; avoid follow links; atomic staging. |
| Wrong process | Verify owner/boot/start identity and supervisor token; no process kill by name or stale PID; no other-user action. |
| Data exposure | Explicit artifact allowlist; no default model/dataset upload; log redaction best effort; third-party notices opt-in with minimal summary. |
| MCP/log injection | Treat remote output as untrusted; no arbitrary shell MCP/Bot; user confirmation for sensitive actions; cap output. |
| Bot abuse | Sender allowlist, authenticated events, replay protection, scoped job commands, confirmation for cancel/resume; no credentials on shared workers. |
| Unbounded compute | Explicit host authorization, resource request, retry cap, safe dry-run, no GPU reservation promises without cooperative scheduler. |
| Cleanup | Own verified managed objects only; preview + approval; never delete dataset/model caches by default. |

## Permissions / background lifecycle
Only authorized SSH user, writable storage, existing GPU device access, approved process persistence. No sudo/driver install/admin firewall changes. `systemd --user` or linger only if policy allows; do not enable without consent. No bypass of logind, quota or scheduler policies. First real test uses harmless CPU job and explicit host/command/time limit; GPU and package downloads separately approved. Controller and worker do not require public inbound port in P01–P05.

## Local data
Private inventory, SSH config and credentials outside Git; optional OS keyring for future broker secrets. Dashboard binds loopback by default; remote access needs separate ADR, authenticated access and TLS/tunnel policy. Audit records identify actor, operation, IDs, outcome, timestamp without raw secrets; local logs may include research data; backup/retention opt-in. Never publish research code/logs without explicit authorization.

## Incident handling
On secret detection abort staging, identify affected file without exposing value, advise operator rotate if exposure occurred. On host mismatch or unknown task state stop mutations and reconcile. On policy denial explain rather than work around. Document vulnerabilities privately until disclosure policy approved.

## P00 补充约束（提案）

- 已知主机清单、SSH 别名和主机密钥都须匹配。操作者须信任本地 SSH 配置及其跳板配置。探测禁用代理转发、隐式端口转发和交互输入。未知配置能力应报告受限。不得通过查询执行远端项目代码、激活脚本或安装检查器。
- 计划、通知、缓存、环境导出和错误同样需要脱敏。包源 URL 可带凭证，清单禁止内联秘密。日志只作为数据呈现，传给本地 Agent 前须说明其模型服务可能在第三方，需另行授权并限定片段。
- 确认绑定操作者、控制权代次、计划摘要、主机、动作和期限。修改计划使原确认失效。构建、下载、启动、取消、恢复、清理和向外通知分别授权，禁止 MCP 或 Bot 直接传入任意命令。
- 只读关联不授予进程控制权。共享 UID 下身份无法证明时只提供授权范围内的观察。控制器交接缺少排他证明时停止写入。

## P01 具体边界

[巡检契约](14-host-inspection.md)限定本地可信目录、授权与系统客户端。现有 OpenSSH 配置仅用于静态导入选中别名，传输忽略通用配置。禁止将主机清单、活动缓存、许可、网络配置与真实探测结果放进源码或分发包。现有 VPN 的加入、路由和退出归操作者。配置文件、客户端、系统解释器和固定工具须经 Gate A 核验。主机密钥不可验证时停止，不自动换路。

## P05-A 本地队列

[队列](19-local-queue.md)的合成模式不授予真实主机权，P01 缓存不授予提交权。本地计划与确认会显示主机标识、路径、argv 和源文件清单，须保留在可信控制端。协作预留无法限制他人。模糊 Attempt 只保留原身份等待独立校对，禁止投往其他节点。

## P04 环境与资源

[本机环境核查](18-environments.md)要求独立私有存储和可信的显式路径。关联与静态观测不执行环境代码。构建只写全新前缀，导入与复用另批。不得把含凭据的文件、包源 URL、个人配置或未审查代码作为声明或验证输入。Python 导入与解释器启动均可执行本机代码，审核钩子不提供安全隔离。SSH、GPU、下载、实验执行和历史前缀清理不在权限内。

## P03 快照与结果

[单节点操作手册](17-snapshot-run.md)限定精确文本文件、可信 Git 配置与本地盘、显式上传和启动预算、原节点绑定、按 Attempt 的结果路径与独立下载许可。共享账户可以篡改同 UID 文件，摘要及可重放回执依赖合作方不干预。只运行可信单进程项目，禁止传输秘密、依赖包、数据集和模型。日志可能包含未识别的敏感信息，保持私有且按不可信字节处理。

## P02 已有入口

[操作契约](16-existing-run.md)要求逐操作授权。仅使用原生或操作者已建立的路径，不借用巡检许可。私有台账按本机操作者绑定，独立核对已登记账户、已知主机密钥、凭据引用和目标 UID。只读握手、提交、查询、日志和取消独立于另批的部署与清理。仅运行获准单进程，程序可读写账户权限下的数据。拒绝凭据参数和含秘密的日志，Base64 只用于安全呈现字节，不提供保密。

[ADR-0012](adr/0012-existing-run.md) 限定接受 p10 协作共享 UID、节点本地存储和单控制端模型。清理依赖逐项身份核对、独立批准和不干预约定，同 UID 仍可能在检查与删除之间替换名称。同一远端 UID 无法证明个人身份。取消限本机操作者已批准并绑定的原 Attempt，由其监督者核实自己的直接子进程。约定归属、原提交、监督者或子进程身份存疑即禁止控制。其他同 UID 进程仍能访问或篡改记录、放置取消标记或自行发信号，不能把回执当作个人行为证明。

## P01-N-I · 受管 CLI 在本地的信任边界

- [受管契约](15-managed-connectivity.md)沿用清单和 SSH 引用。将 --home 及其 managed 子目录放在本人控制的非同步本地盘，Windows 预先核对继承 ACL，禁止不可信父目录、映射盘或共享写入。应用及 runtime 目录另有强制 DACL、组件、文件身份与重解析点检查。私钥只核对引用和文件标识。操作者须独立审查原 TOML、对端和账户，不能用预览摘要替代。
- 登记、覆盖网信任、一次网络操作、固定巡检、现场提升风险及消费分离。终端和文件系统属于可信计算基。同账户、管理员或被篡改的解释器可以伪造终端或重写文件。摘要用于检错。拒绝重定向的确认、自动提权、备用路径和无人值守启动。操作记录与观测须按私有数据保护。仅备份缓存，禁止回滚整个授权目录。
- Windows 10 x64 的[限定证据](evidence/P01/trusted-overlay.md)不证明其他系统的令牌行为或进程隔离。高权限 Core 能接触原始套接字、第三方 DLL 及不可信网络输入，同机进程可能写 RPC。No-TUN、监听核查和五次路由采样无法强制所有包路径。未解释的首次系统差异保留。清理不确定或审计变化时保留现场，禁止自动改路由或按名称、PID 终止进程。
- 任一提供方未解决的 SSH 身份失败隔离该主机两个视图。恢复备份不恢复执行权或清除隔离。不把管理口、回环地址或路由投影当作主机身份。
