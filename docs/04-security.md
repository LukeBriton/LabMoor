# Security, permissions and privacy

Status: proposed. Threat model: shared GPU server, intermittent network, potentially hostile log content, accidental credential inclusion, same-UID peers, compromised remote host, bot abuse. Not a sandbox for hostile training code. Remote operations use ordinary user rights only. The independent [ADR-0009](adr/0009-managed-windows-policy.md) decision permits an explicitly approved, already elevated local Windows controller for one managed qualification session. Ordinary operation needs no elevation.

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
