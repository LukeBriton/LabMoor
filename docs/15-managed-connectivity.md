# P01-N · 单次受管连接

维护者已按 [ADR-0008](adr/0008-managed-easytier.md)、[ADR-0009](adr/0009-managed-windows-policy.md)和 [ADR-0010](adr/0010-route-evidence.md) 限定接受[一次 6092 ms 的 Gate B](evidence/P01/trusted-overlay.md)。Windows 10 x86_64、已提升本机、v2.6.4 三件套、指北网络、配对 TCP No-TUN、trusted-overlay 两跳无地址中继、p10 一次严格验钥的系统巡检，五次路由快照无观测差异，确认进程、监听和临时配置清理。[首次会话的系统路由差异](evidence/P01/gate-b-operation.md)仍未解释。保留历史报告原文。

[生产 CLI 集成](evidence/P01/integration-acceptance.md)已按 [ADR-0011](adr/0011-managed-integration.md) 限定验收。维护者在上述 Windows 环境完成一次待用授权撤销和两次独立批准的 p10 巡检，先仅系统，再系统加 GPU。两次均确认清理、五次 Windows 采样无观测差异，离线复读匹配。普通用户实际组网、其他网络或发行版和无人值守启动均未验证。每次实际使用仍须另批。

## 选择与登记

默认沿用已审核的库存 mode。native 和已就绪的 external-overlay 仍用直接 SSH 及原许可。单台可显式加 `--via native` 或 `--via external`，须与 mode 相符。后者由操作者确认路径已就绪，LabMoor 不管理外部实例。只有 external-overlay 的单台主机显式选择 `--via managed --refresh` 才能启动受管会话。批量不接受 --via，原批量刷新仍只选直接许可。未知状态应停止。无 SSH 试探、回退或跨主机重试。

先确认既有私有清单中的账户、SSH 密钥引用和信任库。使用本人控制的本地绝对路径，排除映射盘、共享、同步及仓库。$profileFile 是原 TOML，$runtime 是已核验的专用运行子目录。其父目录包含该 TOML、easytier-core.exe、easytier-cli.exe 和 Packet.dll。无需重建配置、复制凭证或打开 GUI。以下仅示意明确选择已提升模式，普通用户请选 unprivileged。现有目录及权限不符即停。

```powershell
$reg = @('network','register','--host','lab2','--file',$profileFile,
         '--runtime',$runtime,'--route-policy','trusted-overlay',
         '--privilege','elevated-explicit','--port','50222','--rpc-port','50223')
$preview = labmoor --home $store @reg --json | ConvertFrom-Json
$preview
# 私下核对计划和实际引用后才保存
labmoor --home $store @reg --confirm $preview.preview --json
labmoor --home $store network provider --host lab2 --json
```

登记固定 no-tun-paired-tcp、2.6.4-8428a89d 和[三项可信散列](evidence/P01/gate-b-resolution.md)。两个端口默认 50222、50223。必须选 direct 或 trusted-overlay 和权限模式。仅提升模式可另加 --retain-differences 留存必要路由差异。登记与查询均不启动子进程。状态区分 registered、configuration_available、authorized、controller_locked、residual、review_required。network 在本地读取时为 unknown，不能推断在线。network status 仍是下文独立的文件检查。

## 一次授权及巡检

先取得真实操作许可。审批和启动都要求交互终端，提示写 stderr，JSON 写 stdout。每次按提示分别确认该网络的 TCP 对端、动态地址、控制通信和路由信任，一次启动及两项监听，最后确认一次指定巡检。再次批准会替换旧待用许可。启动时确认外部路径缺席及本地条件。elevated-explicit 另须在已提升的本机现场接受风险。拒绝、过期或无法区分权限时停止。不能从配置、摘要或历史资格许可恢复确认。

```powershell
labmoor --home $store network approve --host lab2 --valid-for 600 --json
labmoor --home $store doctor --host lab2 --refresh --via managed --json
labmoor --home $store doctor --host lab2 --cached --via managed --json
```

系统默认 system=true、gpu=false、envs=[]。另一次独立的 `network approve --host lab2 --gpu` 才批准系统加 [P01 GPU v2](14-host-inspection.md) 固定只读查询。附加驱动模块和编译器元数据须同时指定 --gpu --gpu-details。复用同一刷新命令，检查提示中的精确范围。禁用环境、负载及运行时初始化。工具缺失或故障须报告部分结果，不能据此宣布受管 GPU 资格。

本次 GPU 实测中，两个设备均有完整的逐卡观测，两项查询均返回 OK，仅缺 `toolkit:no_metadata`，所以 CLI 保留 `PARTIAL` 和退出码 6。维护者接受该次 GPU 正常路径。其他部分结果仍应逐项检查 missing、tools、身份及清理状态。驱动报告的 CUDA 能力不能证明 Toolkit 已安装或运行负载可用。

以下命令独立使用。revoke 只关闭尚未消费的待用操作，不能取消已开始的进程。到期和撤销后仍可读匹配的历史缓存。

```powershell
labmoor --home $store network revoke --host lab2 --json
labmoor --home $store gpu list --host lab2 --via managed --json
labmoor --home $store cache backup --host lab2 --via managed --json
labmoor --home $store cache restore --host lab2 --via managed --json
```

## 私有记录、审计与恢复

- [登记](../src/labmoor/provider.py)使用 --home/managed 下的 provider-HOST.json v1，原 inventory v1 不变。严格核验字段、随机登记代次、主机 profile、信任、程序及来源引用、文件身份、转换结果、SSH 参数、权限和网络策略。只存引用和绑定，不保存 TOML、生成配置或私钥内容。替换、未知版本或策略变化时拒绝旧绑定，重新预览登记，新代次不沿用许可或观测。无自动迁移。
- [一次许可](../src/labmoor/operation.py) v1 含随机 ID、主机、目录、操作者与令牌、策略、范围及 UTC 窗口。默认 600 秒，可选 90–1800 秒，进入时需余量超过 65 秒。专用 runtime 排他保存 approved 记录。现场确认后重新校验，先排他写 decision 消费或撤销，启动前另有原 used 标记。保留各次 result 摘要及结论。主目录写者用 controller.lock 互斥，核心用 runtime/managed.lock 互斥。拒绝自动回收旧锁。常规 JSON 上限 256 KiB，私有同目录临时文件 flush、fsync 后替换。依赖本地文件系统排他创建、原子替换与可信时钟，无断电事务或全目录回滚保护。
- [受管缓存](../src/labmoor/managed_cache.py)每主机单份 cache 与 backup。v1 绑定主机、账户及 SSH 信任、登记、运行组件、网络计划、选路、权限及本次巡检，记录 UTC、来源、失败、身份、清理和 Windows 审计。重新校验结果摘要与观测结构。仅发布已清理且五次无差异的合规观测，300 秒后 stale。失败替换本来源当前值，保留操作结论。恢复只写匹配本机登记及结果凭据的缓存。不要恢复授权目录。任一来源的身份隔离都会隐藏两个视图，只有该来源新的成功刷新可解除其标记。不会合并或累计两个来源的设备。
- doctor 的 network_starting 记录已进入启动步骤，route_ready、ssh_verified、inspection_complete、cleanup_confirmed 各自独立。windows_samples 和 windows_audit 给出五次观察的完整性及变化。任何差异、启动后的缺样或未确认清理均须复审。中断后优先查 network provider，再查 --cached。任一锁、review 标记、遗留 core.toml 或未知文件都应保留。私下核对本次 decision、result、控制端存活状态、进程创建及所有权、监听、文件标识和系统路由。无法证明归属或确认退出时请管理员协助，禁止凭 PID 或名称终止。确认退出、两口无监听、复核差异后，由操作者另批归档本次残留和解除阻塞标记，保留消费及身份隔离记录，重新审批。无自动崩溃恢复、路由回滚或清理命令。

## 现在可用的离线操作

1. 按[巡检指南](14-host-inspection.md)选择 SSH 别名、确认目标账户、非交互身份文件与已核验的主机公钥。直达主机保留 native。已有外部组网使用 external-overlay，路径由操作者确认，原命令无需 EasyTier 核心。
2. 为受管候选选择一个 external-overlay 的固定 IPv4 目标。离线核对用户自备程序的完整 SHA-256 和独立可信来源。下例变量均指向已批准的本地私有引用。使用绝对路径和本地受限目录，不要把秘密放在命令行。
3. 先看状态，再生成计划。status 在 Windows EXE 摘要相符时检查同目录 Packet.dll 并返回 packet_dll_verified，未检查时为 null。版本、运行实例、入网、映射和 SSH 身份仍未知。核心缺失或散列不符时拒绝计划。DLL 缺失允许离线预览，运行前强制拒绝。

```powershell
labmoor network status --core $core --sha256 $trustedDigest --json
labmoor --home $store network plan-easytier --host lab2 --file $profile `
  --core-version 2.6.4 --core $core --sha256 $trustedDigest `
  --port 50222 --rpc-port 50223 --json
```

`network import-easytier` 仍可对 2.4.3 或 2.6.4 的合成小样本做只读预览。plan-easytier 针对 2.6.4 的不同子集，加载一次私有 TOML，在内存生成新配置。输出为私有审批摘要、目标代号、替换字段名、端口及未授权状态。文件内容、密钥、地址及程序路径均不回显。审批摘要也应留在本机。以上命令不保存配置、不登记网络、不连接，不会授权后续操作。

## 变换边界

[计划实现](../src/labmoor/easytier.py)限制输入 64 KiB。依据固定版[核心入口](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs)与[配置定义](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/config.rs)。指北来源的私有 TOML 仅在 LabMoor 内存里检查。与现用 GUI 的等价性未核实。

在上述 plan-easytier 命令中可显式加入 `--profile-policy`。策略均只预览，不改变原文件。检查 profile_policy、peer_count、udp_retained、udp_omitted、replaced_fields 后再决定是否批准。不要用另一策略自动重试。

| 策略 | 对端及转换 |
|---|---|
| strict（默认） | 严格输入白名单，拒绝 bind_device、dev_name 和开启系统转发的来源。保留全部合规对端 |
| no-tun-all-peers | 允许下表所列的显式 No-TUN 转换，保留全部对端。含 UDP 时不能通过当前运行预检 |
| no-tun-paired-tcp | 同样的转换。仅当每个 UDP 都有精确同 IPv4、同端口的 TCP 对端时，才允许省略 UDP。保留所有 TCP 及其顺序。不推断服务等价，须另行确认 TCP 足够 |

| 输入 | 处理 |
|---|---|
| network_identity | 仅接受非空名称和共享秘密。作为敏感数据处理，限制长度及字符，重新编码，禁止环境变量替换 |
| peer | 输入一至八个明确 TCP 或 UDP IPv4 对端，先完整校验再应用所选策略，拒绝重复、任意主机名、凭据 URL 和意外路径。每个对端、所需中继及出站通信仍需审批 |
| 实例名、实例 ID、主机名、旧地址和 DHCP | 固定非私有名称 labmoor，省略实例 ID 由核心生成，启用 DHCP，不复用 GUI 身份和地址。需管理员确认该网允许新实例及动态分配 |
| listeners、rpc_portal、RPC 白名单、STUN | 移除导入值。禁用普通监听，清空 STUN 列表，单独指定回环管理端口和白名单 |
| flags | 强制 No-TUN 和加密，限制 P2P，关闭 IPv6、打洞、UPnP、中继数据、广播、KCP 和 QUIC 双向代理，显式清空通配中继名单。始终拒绝关闭加密及启用出口的输入 |
| 显式 No-TUN 转换 | 允许原 proxy_forward_by_system 为真，生成时强制关闭。保留 bind_device 布尔值，校验并移除虚拟接口名 dev_name。设备绑定可能影响物理出站路径，须审核 |
| ACL | 不导入原始规则。按选定目标生成覆盖网数据规则，入站、转发和出站默认丢弃，只添加一条目标 IPv4 /32 和 SSH 端口的出站 TCP 许可。匹配回复依赖上游出站记录，控制消息和未识别包不受同等约束 |
| 端口转发 | 拒绝导入现有映射，按[转发配置](https://easytier.cn/guide/network/port-forward.html)只生成一条 TCP 规则。目的地址和端口只来自指定 SSH profile |
| 其他字段 | 未核实的配置、路由、额外代理或认证模式均阻止计划。拒绝时先私下审核，不能直接删字段绕过策略 |

**管理端口是独立风险。** [v2.6.4 RPC 源码](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/rpc_service/api.rs#L164-L195)会把缺省或单独的数字端口映射到通配地址。适配器显式传递回环地址和白名单。一个 SSH 监听加一个本地管理监听需分别批准。如果只允许一个总监听，当前候选不满足条件。回环并不隔离同机用户。配置无法单独证明没有默认发现、额外监听或出站通信。目标版本的完整 GUI 转换和混合版本互通仍未验证。

## 2.6.4 观察器和会话

[easytier-core](https://github.com/EasyTier/EasyTier/releases/tag/v2.6.4) 负责组网，同版 easytier-cli 查询本地核心。Windows x64 还需要同包 Packet.dll。LabMoor 不分发或自动安装这些文件。常规 doctor、原生及既有网络均不依赖它们。受管 CLI 复用 [managed.refresh](../src/labmoor/managed.py)，不提供无人值守启动、常驻 connect 或断线回退。

1. 按操作者确认的路径选择一次。native 或已就绪的外部网络走独立直连授权，未知状态停止。仅在明确没有外部路径时考虑受管许可。managed-v3 绑定策略、程序、配置原文和生成内容、主机 profile、信任库及端口。gate-b-v7 再绑定操作、SSH 参数、用途、路由策略、Windows 采样序列、私有留存选择、权限模式、提升时的令牌与目录标识、同目录 CLI、固定 DLL 散列、版本、私有根、可选中继和截止时间。仅允许[固定发行三件套](evidence/P01/gate-b-resolution.md)，程序和路由自报均须为 2.6.4-8428a89d。旧摘要失效。摘要只用于核对操作者的实际批准。
2. [Windows 观察器](../src/labmoor/_winstate.py)用 [Tool Help 快照](https://learn.microsoft.com/en-us/windows/win32/api/tlhelp32/nf-tlhelp32-createtoolhelp32snapshot)识别已知核心、GUI 和服务名。持有本次 Popen 句柄并轮询存活状态。用 [TCP](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getextendedtcptable) 和 [UDP](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getextendedudptable) 的 IPv4/IPv6 所属 PID 表检查冲突。只允许本进程两个指定回环 TCP 监听。拒绝其他绑定，包括本进程 UDP 端点，因此资格运行只接受 TCP peer。外部实例、缺权限或表异常均停止，不接管进程。锁只约束同目录参与者，不能发现所有改名的便携程序。
3. [只读观察](../src/labmoor/observer.py)使用固定 --rpc-portal、--output json，依次运行 [route list](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L1725-L1830) 和 [port-forward list](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L2002-L2038)。校验本地行的固定名称、动态地址、版本，到目标的明确路径和唯一 TCP 转发的两端，按 [protobuf](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/proto/common.proto) 和 [地址编码](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/proto/common.rs#L53-L65) 核对。不用可能含配置的详细 node 输出。每次 stdout 限 64 KiB，stderr 丢弃，监听归属在查询前后重验。本地身份与路由只为入网提供间接证据，不能证明对端 SSH 身份或所有通信合规。
4. 启动最多 30 秒、30 次被动采样，每组 CLI 共限 2 秒。仅等待尚未就绪的监听、路由和空映射，错误即停。进程、计划、当前会话和新鲜度必须匹配。首次 SSH 前重新采样，期间本机虚拟地址变化即停。无 TCP 预探测。唯一一次 SSH 用目标的 HostKeyAlias，22 端口用目标地址，其他端口用方括号地址及原端口。严格验钥及公钥认证，验证完整观测后再次采样。验钥或执行失败不重试、不换路。瞬时快照不能消除两次检查间的变化或限制全程流量。
5. 内部回执交给受管缓存做最终检查，命令行只返回脱敏阶段结果和适用观测。失败不返回成功回执。
6. 首次占用写入一次性 used 标记，失败也不复用。managed.lock 下排他创建 core.toml。Windows [terminate](https://docs.python.org/3/library/subprocess.html#subprocess.Popen.terminate) 强制结束自建句柄，等待最多 10 秒，非优雅退出。核实监听消失及对象身份后仅清除本次配置、可能生成的空 easytier.log 和空锁目录。无法确认退出、监听残留、意外文件或控制器崩溃时可能保留现场。禁止按 PID 或名称清理，恢复另批。

## Windows 权限和信任边界

- unprivileged 为默认。保留 ordinary 检查及本机普通权限确认。拒绝混用提升许可。选路只依赖原生或外部路径状态，不用权限错误触发提升。
- elevated-explicit 仅限已提升的本地控制端。使用 [GetTokenInformation](https://learn.microsoft.com/en-us/windows/win32/api/securitybaseapi/nf-securitybaseapi-gettokeninformation) 复核进程提升状态、提升类型和用户 SID 摘要。绑定审批后仍须独立提供 elevated-local-v2 风险确认、转发和管理口批准、入网许可与 managed-inspection-v5 巡检许可。系统为默认，GPU 必须独立批准。不请求 UAC 提升，不切换令牌。
- [专用目录检查](../src/labmoor/_wintrust.py)限制应用目录内容，检查所有者、简单 DACL、继承、重解析点、文件类型及硬链接。要求本机操作者和 SYSTEM 独占授权，允许本机管理员组拥有继承对象。身份文件只核对引用及文件标识，不读取私钥内容。SSH 目录及上层目录、本机管理员、操作员、系统库和本机 RPC 可达进程仍须可信。
- 高权限期间通过 [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew) 持有仅允许共享读取的句柄，覆盖程序、DLL、来源、信任和身份文件及生成配置。关闭环境替换，生成后核对字节。复验可降低替换风险，不能排除目录竞争、[DLL 搜索](https://learn.microsoft.com/en-us/windows/win32/dlls/dynamic-link-library-security)、高权限第三方进程或本机管理员的干预。
- 受限配置不能隔离管理员进程。No-TUN 仍可尝试原始 ICMP 套接字，网络输入及同机可写 RPC 有实际风险。不得更改系统路由、防火墙、代理、网卡、服务和驱动。无法接受残余风险时保持停用，可另审隔离控制端。

## 兼容性及通信范围

固定 [CLI 合并逻辑](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L848-L945)可将单个显式配置文件和参数合并。只传一个文件、禁用环境替换、显式 --no-listener 和独立 RPC 参数。No-TUN、禁用系统代理、DNS 接管、出口、打洞、KCP/QUIC 输入及转发均由新配置指定。空 STUN 列表与[省略时采用默认服务器](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/global_ctx.rs#L292-L302)有别。已在指北来源候选上观察到动态地址并验证两种 CLI JSON。与运行中 GUI 的等价性及其他版本互通仍未知，额外字段先阻止执行。

[禁止为他人中继数据](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/peer_manager.rs#L986-L1015)不保证没有路由交换、控制 RPC 或经其他节点转发的自身数据。禁用自动 P2P 和打洞可能令目标不可达。默认只接受目标直接一跳，仍需批准静态 peer 和控制通信。另一可选策略在 Runtime.via 中独立批准一个虚拟下一跳，仅接受经过该直接相邻节点的两跳路由。受信覆盖网可按下文另批动态选路。上述检查不能强制核心选路。需要 UDP、发现、自动打洞或超出已批范围的中继时另议策略，不自动放宽。

## P01-N-R 路由诊断

见 [ADR-0010](adr/0010-route-evidence.md)和[实测](evidence/P01/route-diagnostics.md)。仅限另批的一次性资格流程，无公共自动启动入口。

1. 路由诊断使用 easytier.plan 的 route_only=True、managed-routes-v1 计划和独立的权限确认。配置不含端口映射，三条数据链默认拒绝，无 SSH 例外。仅准管理监听，检查空转发表。managed.diagnose 最多等待 30 秒、30 组，看到目标路径即停止，缺少下一跳也不继续试探。诊断计划和许可都不能进入 refresh 或 inspect。
2. [路由分类](../src/labmoor/routes.py)限制 64 KiB、256 行，验证本机、唯一 IPv4、前缀和严格整数跳数。直达要求一跳且标为 DIRECT。单中继要求目标两跳，下一跳与另批 via 完全匹配且为直接相邻节点。待分配地址、目标行未出现、歧义、变化和不符合策略分别处理。恶意、过期或跨请求结果不能放行。诊断输出不改变路由许可。
3. 将新建的 [Audit](../src/labmoor/route_audit.py) 传给会话，在成功与异常后均可读 summary()。记录 UTC、每次请求序号、进程与计划的会话内摘要、路由分类及 SSH 尝试状态。默认只在内存汇总。另批 retain_differences 后仅在已核验的提升模式私有 runtime 下排他写入必要的下一跳或逐项差异，最多 1 MiB，不写整表。无可保存内容时不创建文件。留存与清理需操作者决定。
4. [Windows 观察](../src/labmoor/_winroutes.py)先取基线，再于启动前、核心运行中、确认退出清理后及稳定期采样。启动前和稳定期各等待一秒。运行前后已有差异时阻止 SSH。成功路径仍须检查 windows_review_required，存在差异或缺样时不得宣布无条件通过。未确认退出时保留现场。禁止自动回滚路由。

## P01-N-T 路由策略

使用 [Runtime.route_policy](../src/labmoor/observer.py) 明确选择。它与 TOML 转换策略和 Windows 权限模式相互独立。未指定时沿用旧语义，有 via 则要求该中继，无 via 则只准直达。无法识别的策略或冲突参数均拒绝。

| 策略 | 必需的目标行 | 换路条件 |
|---|---|---|
| direct | 一跳且下一跳为 DIRECT，禁止 via | 已出现的路径不能变化 |
| single-relay | 两跳且下一跳等于另批 via，须有唯一的一跳 DIRECT 邻居行 | 直达、无地址或其他中继都不接受 |
| trusted-overlay | 同样的一跳，或两跳。两跳有下一跳 IPv4 时核实直邻。明确为空串时允许中继地址未知，邻接身份保持未知 | 可在原范围内重新选路，禁止 via，禁止三跳及以上 |

仅在独立批准下，将指定网络、原始及转换配置、初始 TCP 对端、控制通信、动态选路和中间节点信任限制落实到同一时窗。Preflight.overlay_approval 使用 managed.overlay_binding 绑定 gate-b-v7 的网络许可。此确认、提升确认和网络许可均进入巡检许可。摘要只用于核对，计算摘要本身没有授权效力。普通及提升模式下的 trusted-overlay 均仅限一次获准的只读巡检，不能用于无转发诊断。使用其他路由策略时不得携带受信覆盖网许可。

启动、SSH 前后均重新解析当前进程的新响应。目标缺失仅允许在初次就绪前等待。拒绝省略字段、null、非法前缀、重复地址、错误跳数、自指或不一致直邻。已确认的本地身份或转发丢失时停止。中继地址不可见时无法认证或追踪同跳数下的中继切换。快照无法保证实际包路径或严格出站隔离。对中继身份有硬性要求时，须另审认证机制。失败后不回退到其他策略、直连或其他主机。

## 历史 Gate B 系统巡检的审批边界

所有既往会话许可均不可复用。执行前按同一计划分别批准网络和一次巡检，已提升控制端还须批准独立权限范围。首次会话未解释的 Windows 路由差异须保留，后续会话逐次评估。

- 优先选择普通用户，已提升的本机操作者须另批 elevated-explicit，记录操作者、开始和 UTC 截止，最长 30 分钟。提供可信本地目录、核验过的程序位置、各自散列和构建字符串。官方 [Windows x86_64 发布清单](https://github.com/EasyTier/EasyTier/releases/expanded_assets/v2.6.4)中 easytier-windows-x86_64-v2.6.4.zip 的 SHA-256 为 27af91e270e554709b048bd32327fefd2dfce5062ae1e8701af7550c6f525f84。该值只核对压缩包。两个 exe 及 Packet.dll 必须各自独立核验。批准各一次 --version，单项 2 秒，任一不符停止。
- 私有登记一份源 TOML 引用和计划摘要，批准新实例、动态 IPv4、指定网络、逐项 TCP peer、控制通信及所选路由策略。trusted-overlay 还须明确批准动态选路及其剩余风险。No-TUN。禁止系统路由、代理、网卡和防火墙改动。由操作员对照执行前后的实际状态，无法确认时阻塞。确认 GUI 或外部核心不存在，不能停止它们。
- 批准 127.0.0.1:50222 到唯一核定 SSH 服务的映射，另批 127.0.0.1:50223 管理口及两项本地 CLI 查询，每项最多 32 次含 SSH 前后复核。回环白名单不提供同机用户身份隔离，管理面存在写能力。无法信任本机访问边界时拒绝执行。
- 私下绑定目标地址及 SSH 端口、账户、可信 known_hosts 引用及 HostKeyAlias、IdentityFile 引用。单独批准一个 system=true、gpu=false、envs=[] 的探针，一次 SSH、5 秒连接、20 秒本机等待、12 秒远端。仅核实系统，不以 GPU 结果判定网络。无其他主动连接测试。
- 核对上述时限、启动与退出、强制终止风险及残留处理。仅一次自建核心。任何身份、版本、监听、路由、时窗、观察、授权或清理异常均停止并脱敏报告。须取得实际程序、入网、监听归属、SSH 身份、系统观测及退出清理证据方可判定通过。
