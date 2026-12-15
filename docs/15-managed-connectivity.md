# P01-N · 可选受管连接与 Gate B 申请

见 [ADR-0008](adr/0008-managed-easytier.md)、[ADR-0009 提案](adr/0009-managed-windows-policy.md)和[最新预检证据](evidence/P01/gate-b-resolution.md)。已实现本地计划、Windows 观察器和单次会话适配器。官方 Core 通过独立的离线版本和合成语法检查。只有合成测试覆盖生命周期，尚不能承诺免开 GUI 的日常巡检。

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

[easytier-core](https://github.com/EasyTier/EasyTier/releases/tag/v2.6.4) 负责组网，同版 easytier-cli 查询本地核心。Windows x64 还需要同包 Packet.dll。LabMoor 不分发或自动安装这些文件。常规 doctor、原生及既有网络均不依赖它们。唯一受管入口为资格专用的 [managed.refresh](../src/labmoor/managed.py)，不提供无人值守启动、常驻 connect 或断线回退。

1. 按操作者确认的路径选择一次。native 或已就绪的外部网络走独立直连授权，未知状态停止。仅在明确没有外部路径时核对两个独立批准。managed-v3 绑定策略、程序、配置原文和生成内容、主机 profile、信任库及端口。Runtime.binding 的 gate-b-v3 加入同目录 CLI、其散列、固定 DLL 散列、版本、私有根、可选中继和截止时间。Preflight.inspection 再绑定 scope。旧摘要失效，变更须重批。仅允许专用本地目录，拒绝重解析点，核实三份文件的 SHA-256 和两份程序的 --version。构建标识只允许 2.6.4 或 2.6.4-8428a89d，并要求程序与路由自报版本一致。[上游版本生成](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/constants.rs#L37-L42)。
2. [Windows 观察器](../src/labmoor/_winstate.py)用 [Tool Help 快照](https://learn.microsoft.com/en-us/windows/win32/api/tlhelp32/nf-tlhelp32-createtoolhelp32snapshot)识别已知核心、GUI 和服务名。持有本次 Popen 句柄并轮询存活状态。用 [TCP](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getextendedtcptable) 和 [UDP](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getextendedudptable) 的 IPv4/IPv6 所属 PID 表检查冲突。只允许本进程两个指定回环 TCP 监听。拒绝其他绑定，包括本进程 UDP 端点，因此资格运行只接受 TCP peer。外部实例、缺权限或表异常均停止，不接管进程。锁只约束同目录参与者，不能发现所有改名的便携程序。
3. [只读观察](../src/labmoor/observer.py)使用固定 --rpc-portal、--output json，依次运行 [route list](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L1725-L1830) 和 [port-forward list](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L2002-L2038)。校验本地行的固定名称、动态地址、版本，到目标的明确路径和唯一 TCP 转发的两端，按 [protobuf](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/proto/common.proto) 和 [地址编码](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/proto/common.rs#L53-L65) 核对。不用可能含配置的详细 node 输出。每次 stdout 限 64 KiB，stderr 丢弃，监听归属在查询前后重验。本地身份与路由只为入网提供间接证据，不能证明对端 SSH 身份或所有通信合规。
4. 启动最多 30 秒、30 次被动采样，每组 CLI 共限 2 秒。仅等待尚未就绪的监听、路由和空映射，错误即停。进程、计划、当前会话和新鲜度必须匹配。首次 SSH 前重新采样，期间本机虚拟地址变化即停。无 TCP 预探测。唯一一次 SSH 用目标的 HostKeyAlias，22 端口用目标地址，其他端口用方括号地址及原端口。严格验钥及公钥认证，验证完整观测后再次采样。验钥或执行失败不重试、不换路。瞬时快照不能消除两次检查间的变化或限制全程流量。
5. 成功回执仅留内存，含 UTC、主机、profile、managed 端点类型、网络计划、巡检许可摘要、scope、观测与清理结果。无持久受管缓存，不复用直连许可或混合库存。失败不返回成功回执。
6. 首次占用写入一次性 used 标记，失败也不复用。managed.lock 下排他创建 core.toml，网络秘密仅进文件。要求操作者事先核实本地 NTFS ACL、继承范围、程序目录和同机用户可信。程序没有独立审计 ACL，Unix 模式位在 Windows 上不足以保证隔离。Windows [terminate](https://docs.python.org/3/library/subprocess.html#subprocess.Popen.terminate) 强制结束自建句柄，等待最多 10 秒，非优雅退出。启动失败、取消和正常退出均走清理，核实监听消失后只删除本次配置及空锁目录。未确认退出、残余监听或控制器崩溃可能留下进程、敏感文件和锁。停止后人工核验所有权，独立审批恢复，禁止按 PID 或名称清理。

## 兼容性及通信范围

固定 [CLI 合并逻辑](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L848-L945)可将单个显式配置文件和参数合并。只传一个文件、禁用环境替换、显式 --no-listener 和独立 RPC 参数。No-TUN、禁用系统代理、DNS 接管、出口、打洞、KCP/QUIC 输入及转发均由新配置指定。空 STUN 列表与[省略时采用默认服务器](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/global_ctx.rs#L292-L302)有别。2.4.3 时代的完整 GUI 文件、协议互通、实际 DHCP 和发布包 JSON 均未实测，额外字段先阻止执行。

[禁止为他人中继数据](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/peer_manager.rs#L986-L1015)不保证没有路由交换、控制 RPC 或经其他节点转发的自身数据。禁用自动 P2P 和打洞可能令目标不可达。默认只接受目标直接一跳，仍需批准静态 peer 和控制通信。另一可选策略在 Runtime.via 中独立批准一个虚拟下一跳，仅接受经过该直接相邻节点的两跳路由。此检查不能强制核心选路。需要 UDP、发现、自动打洞或其他中继时另议策略，不自动放宽。

## Gate B 独立申请草案 · 未批准

已核验本机文件和指北配置。按[待决条件](evidence/P01/gate-b-resolution.md)先解决普通用户访问、允许的通信范围和本机隔离。此处端口是拟议值。执行前由维护者按同一计划分别批准网络和一次巡检。

- 责任人为获准的本机普通用户，记录操作者、开始和 UTC 截止，最长 30 分钟。提供可信本地目录、核验过的程序位置、各自散列和构建字符串。官方 [Windows x86_64 发布清单](https://github.com/EasyTier/EasyTier/releases/expanded_assets/v2.6.4)中 easytier-windows-x86_64-v2.6.4.zip 的 SHA-256 为 27af91e270e554709b048bd32327fefd2dfce5062ae1e8701af7550c6f525f84。该值只核对压缩包。两个 exe 必须各自独立核验。批准各一次 --version，单项 2 秒，任一不符停止。
- 私有登记一份源 TOML 引用和计划摘要，批准新实例、动态 IPv4、指定网络、逐项 TCP peer、控制通信和直达或单个核准中继。No-TUN。禁止系统路由、代理、网卡和防火墙改动。由操作员对照执行前后的实际状态，无法确认时阻塞。确认 GUI 或外部核心不存在，不能停止它们。
- 批准 127.0.0.1:50222 到唯一核定 SSH 服务的映射，另批 127.0.0.1:50223 管理口及两项本地 CLI 查询，每项最多 32 次含 SSH 前后复核。回环白名单不提供同机用户身份隔离，管理面存在写能力。无法信任本机访问边界时拒绝执行。
- 私下绑定目标地址及 SSH 端口、账户、可信 known_hosts 引用及 HostKeyAlias、IdentityFile 引用。单独批准一个 system=true、gpu=false、envs=[] 的探针，一次 SSH、5 秒连接、20 秒本机等待、12 秒远端。仅核实系统，不以 GPU 结果判定网络。无其他主动连接测试。
- 核对上述时限、启动与退出、强制终止风险及残留处理。仅一次自建核心。任何身份、版本、监听、路由、时窗、观察、授权或清理异常均停止并脱敏报告。须取得实际程序、入网、监听归属、SSH 身份、系统观测及退出清理证据方可判定通过。
