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

## Research Pilot · 限定使用边界

本节说明[研究试点](23-research-workbench.md)已实施的保护及前提。早期验收仍按各自
范围有效。[ADR-0020](adr/0020-research-pilot.md)的一次性窗口不会自动续期，历史
连接和保留部署本身不给予后续访问权。

### 本机信任

- 私有控制器根、应用目录、本地操作系统账号、交互终端和浏览器配置文件均须可信。
  不要放到源码树、云同步盘或多人共享目录。控制器保存真实目录、配置、现场命令证据、
  未筛选的原始日志和实验结果。仓库忽略规则、投影筛选和文件模式都不能隔离同一账号。
- [工作台](../src/labmoor/workbench/server.py)只监听 `127.0.0.1`。每个控制器只允许
  一个实例。静态 GET 只有内置清单。POST 要求精确 Host 和 Origin、指定自定义头、
  JSON、单一长度和至多 128 KiB 正文。只接受配对、会话管理与类型明确的动作，拒绝跨站来源、
  压缩和分块请求。无任意路径、SSH 选项、命令、PID 或信任材料接口。
- 私有一次性 HTML 只用于配对。片段从浏览器地址清除，会话能力限同一服务和标签存储。
  禁止公开监听、转发、分享配对页、存储或日志。配对文件三分钟失效，短会话最长八小时。
  dev20 可选[记住此浏览器](adr/0079-browser-return.md)。同一个人浏览器配置可在原进程
  运行期间返回和续期。仅 IndexedDB 存不可导出的签名密钥和随机绑定编号，服务端仅在
  内存保留对应密钥。清除站点数据、取消记住、换配置、重配或停机后不能再以原设置
  返回。能使用同一浏览器配置的人能以操作员身份使用工作台，切勿在共享设备开启。
  关闭标签不等于撤销该设置。离开设备前取消记住并关闭工作台，或主动重新配对。
  本机控制台主动重新配对会撤销旧标签和未消费的工作台审批。浏览器扩展或同账号恶意
  程序仍可能窃取能力。不要使用不可信的本机浏览器环境。
- 操作审阅和批准分离。远端动作绑定用户、控制器、端点、配置和摘要，逐次明确核准，
  未提供专用私有授权器时不接受批量无人值守执行。多节点读取分别复核每台主机。
  一个可见窗口内的跟踪或同步有轮数、时间和字节上限。另开页面、刷新或重连不会
  恢复此前的读取许可，也不会自动启动排队实验。

### 共享节点和恢复

- 仅运行已审阅的可信直接进程。严格路径策略仍是默认值。存储和环境前缀分别批准
  协作信任。物理路径链、所有权、写位、粘滞位、ACL 和挂载均需复核。任何共享可写
  祖先都可能导致目录替换。指纹、身份复核和新建私有目录只能缩小风险。无法承诺
  抵御同一 UID、管理员、受污染的共享包或恶意远端。数据只读和资源声明依赖合作。
- 冻结源码通过正向选择、路径校验、内容筛选与摘要复核。用户仍须人工检查隐藏凭据、
  模型加载、依赖副作用、子进程和外部写入。进程使用固定解释器选项和最小环境，
  不复制 SSH 密钥、代理套接字、访问令牌或本机个人配置。下载、后台派生与进程树
  回收不在试点范围。GPU 共享状态会变化，复检与实际使用之间仍存在竞态。
- [节点重接入](adr/0044-node-readmission.md)须先独立核对站点维护、端点、存储和
  空闲情况。新调查和本机摘要无法代替现场证明。保留原绑定历史和全部存储计量。
  只允许符合条件的空闲节点在原根另建独占目录，禁止借此绕过 SSH 身份隔离。
- [双卡](adr/0045-dual-gpu.md)逐卡复核身份、容量和显存，任一卡失败即停止准入。
  仅认可一个受监督的进程。脚本仍须自行验证并行行为和每卡峰值。
- research-3.3 和 3.4 按本控制器的已确认运行记录及声明显存预算允许共用同一卡。整卡
  利用率无法说明正在计算的进程归属。共享前须核对站点要求，按峰值加余量申报。
  峰值超出预算、显存碎片或其他进程继续分配都可能造成 OOM。普通任务默认无
  运行截止时间，启动许可到期、断开连接或关闭工作台不会终止已运行的任务。
- 连接或认证异常优先保留原主机绑定和状态。遇到 SSH 身份隔离，按[恢复说明](23-research-workbench.md#ssh-身份待核实)
  复核。禁止删除隔离记录、替换主机公钥或为了试连重新提交。原部署、引导摘要、
  账号、主机启动身份和 Attempt 必须相符。工作台状态与终态回执、文件完整性是三项
  独立证据。控制器只能停止本次受管、身份再次匹配的直属子进程。
- GPU 发信号要求 pidfd。CPU 无 pidfd 时仅在监督者独占未收割直属子进程、
  再次验证匹配的条件下支持有限后备路径。请求终止只发送 SIGTERM，未收到对应
  退出证据时继续保留不确定状态。没有强制杀死、超时必停或操作系统级配额保证。
- [训练追踪](adr/0046-training-progress.md)仅解析同步过的有界完整行和已核验的
  结果文件。数值由脚本自述，核验文件无法保证指标真实。作者说明及备注仅供本机，
  请勿填写凭据或私有路径。长窗口需终端或工作台另批，禁止自动续期。
- 浏览器只呈现受限日志和结构化指标。完整文本只按原实验、原名称和完整校验结果
  落到本机私有目录。报告和 [TensorBoard 导出](adr/0022-local-tensorboard.md)
  仍属私有研究材料。[静态摘要、限时共享](24-local-agent.md)和[受托 CPU 试验](25-reviewed-studies.md)
  独立授权。共享只能披露选定对象的限定投影，可另批结构化数值、离线草稿或待审请求。
  受托模式只能使用操作员审过的候选合同，限定单主机、数值选择、短时串行和原回执，
  不接受路径、命令、任意文件、取消、改环境或新授权。工具权限不约束另行开放的本机
  终端或账号权限，使用前核对客户端的全部权限与数据去向。
- 资源标注和比对基线仅供本机操作员，目录身份无法证明数据内容。共享账号下核对
  外部进程需要明确同意，限单个已知 PID 和指定目录。不扫描、不接管、不还原启动参数。
