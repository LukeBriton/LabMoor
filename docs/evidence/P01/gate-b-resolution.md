# P01-N · Windows 依赖、权限与配置复核 · 2026-12-16

基线为 main 的 `64fbd76bdbe67775996df205c530a260b36f6c8d`，开始时工作树干净。保留[首次预检](gate-b-preflight.md)和[独立诊断](gate-b-diagnostic.md)。**Core 已能报告版本，Gate B 尚未执行。** P01 Core 保持 review-ready。没有授权或开展 P02。

## 发行包与失败定位

复核[官方 Windows x86_64 v2.6.4](https://github.com/EasyTier/EasyTier/releases/expanded_assets/v2.6.4) 的本机 ZIP，32657720 字节，SHA-256 为 `27af91e270e554709b048bd32327fefd2dfce5062ae1e8701af7550c6f525f84`。用 Python 标准库 zipfile、hashlib、struct 在内存枚举一个目录 easytier-windows-x86_64/ 和下列全部七个文件，读取 PE 普通导入表和延迟导入表。文件摘要由该 ZIP 内的字节计算。

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| easytier-cli.exe | 9973248 | d8783e851e944b44a9b71b39fd02f227ec0a2a82b3165c55ead5dd32dcde53a1 |
| easytier-core.exe | 24395776 | da7eb2d24b5416f3d3407636949e964a0750e3f9dc53a828cb6799a57ead445d |
| WinDivert64.sys | 94144 | 8da085332782708d8767bcace5327a6ec7283c17cfb85e40b03cd2323a90ddc2 |
| easytier-web-embed.exe | 24742912 | 38b32ae7cf07c8ceaea3daf55d0ecb823cc6885d611d302450750fa1dff0edf5 |
| wintun.dll | 427552 | e5da8447dc2c320edc0fc52fa01885c103de8c118481f683643cacc3220dafce |
| easytier-web.exe | 21818368 | 59448d5fefbb6e73c1525c167bbbcd1c20df45d2f196f11ba6203dc9cfd64757 |
| Packet.dll | 220032 | c7c03a87eac7243ccbe331554624b18803010b740e311fc8cfddb573096eacac |

- Core 为控制台程序。普通导入表包含 Packet.dll 的 11 个函数及 advapi32 的 StartServiceCtrlDispatcherW，未见延迟导入。CLI 没有导入 Packet.dll。Packet.dll 的直接依赖 advapi32、iphlpapi、kernel32、shell32、version、winmm、ws2_32 均有同名系统文件。未发现 Core 对 wintun.dll 或 WinDivert64.sys 的直接 PE 导入。这些观察不能排除后续按需加载。
- 此前仅含 Core 的副本和补齐前的专用目录均缺 Packet.dll。检查 Windows、System32、System 和 System32 下的 Npcap 目录也未找到它。[加载时链接](https://learn.microsoft.com/en-us/windows/win32/dlls/using-load-time-dynamic-linking)发生在用户入口前。[DLL 搜索顺序](https://learn.microsoft.com/en-us/windows/win32/dlls/dynamic-link-library-search-order)说明了程序目录的重要性。[系统错误对话框](https://learn.microsoft.com/en-us/windows/win32/api/errhandlingapi/nf-errhandlingapi-seterrormode)可能使无人值守调用表现为等待。没有上次的加载器追踪或对话框证据，不能补写具体异常码。
- 固定版[入口](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L1546-L1584)先设语言和异常处理，再调用服务分派器。成功连接 SCM 时主线程驻留。普通控制台调用通常得到 [1063](https://learn.microsoft.com/en-us/windows/win32/api/winsvc/nf-winsvc-startservicectrldispatcherw)，源码对这个 0x427 错误继续解析 CLI，其他错误走 panic。没有实测本次 SCM 返回值。版本处理先于组网，不要求退出 GUI 来做此项检查。
- [上游 Windows 打包说明](https://github.com/EasyTier/EasyTier/blob/main/README.md)提醒只装可执行文件会遗漏伴随文件。[第三方对较早版本的记录](https://github.com/pmh1314520/MCTier/blob/master/THIRD_PARTY_NOTICES.md)也报告 Packet.dll 加载依赖。[上游管理器安装问题](https://github.com/EasyTier/easytier-manager/issues/26)和[驱动运行问题](https://github.com/EasyTier/EasyTier/issues/2487)处于不同路径。以上仅作线索，判断依据为本包导入表和本机对照。

## 两次独立批准的离线实测

Windows 10 10.0.19045 AMD64，Python 3.13.7。两次均在非提升受限沙箱，TokenIsElevated=0，TokenElevationType=1，ordinary 通过。各用独立空临时目录，核对路径、无重解析点、无宽泛写权限、ZIP 和两份文件的 SHA-256。只提取 Core 和 Packet.dll。读取私有 ZIP 需在宿主完成，执行均回到沙箱。绝对路径、无 shell、CREATE_NO_WINDOW、工作目录为各自隔离目录，环境仅保留 SystemRoot、WINDIR、ProgramData 中已有项。命令行审计限制每次只创建一个进程。

| UTC 起始日期 2026-12-15 | 唯一命令及预算 | 实测 |
|---|---|---|
| 17:22:46 | `easytier-core.exe --version`，observer.query 限 10 秒 | 125 ms，退出 0，29 字节，去除行尾后精确匹配 `easytier-core 2.6.4-8428a89d` |
| 17:27:54 | `easytier-core.exe --check-config --config-file - --disable-env-parsing`，限 2 秒 | 129 ms，退出 0。标准输入仅为纯合成的成对 TCP/UDP 样本经 no-tun-paired-tcp 生成的单目标配置，含下述 ACL。丢弃标准输出和错误 |

两次均自然退出，未用到强制终止及额外 2 秒收尾。分别核对副本散列并确认临时目录已移除。未再次运行 CLI。其历史版本见首次预检。第二项按[源码](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L1596-L1638)仅校验 TOML，不能证明 CLI 参数合并、所有字段生效、映射、访问控制或网络互通。

**结论**　沿用前次 10 秒预算、启动方式和沙箱，补齐直接依赖后在通常的 2 秒门槛内成功。遗漏 Packet.dll 是前两次失败最有支持的解释。没有证据要求延长时限、安装驱动或服务、提升权限或干预外部实例。未独立控制每次的系统负载或实例状态，不能断言前两次卡在同一条指令。

另经批准，从同一 ZIP 只向原私有 Core 目录排他创建 Packet.dll，写入前后核对摘要及仅本人和 SYSTEM 的 NTFS 授权，未替换原有程序。没有安装、复制私有凭据、操作 GUI、申请 RPC、发起 SSH 或启动真实覆盖网。

## 指北配置与实际能力

沿用既有私有 profile.toml。没有重新提取指北，也没有把它当作当前 GUI 导出。宿主用实际文件调用 easytier.plan、Plan.recheck 和 Runtime.check，目标和信任锚均为合成占位。在解释器内拒绝子进程及网络调用。逐项断言网络身份相等、对端集合与顺序符合策略、原文件字节不变。没有生成真实操作许可或写出转换文件。

| 私有来源字段或缺省行为 | 本次处理与边界 |
|---|---|
| network_identity 下的两个字段 | 校验名称及秘密，仅在内存保留两者。仅凭格式不能确认该网络接受独立客户端 |
| instance_id、instance_name、hostname | 不复用 ID，另生成固定的非个人实例名和主机名。需确认允许新实例 |
| dhcp 已开 | 保留。[地址冲突处理](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/instance/instance.rs#L824-L909)根据覆盖网已有地址选址，No-TUN 下也能分配，不等同于修改物理接口。地址冲突可能触发重选，会话中本机身份变化即停 |
| peer 仅含 URI，共三对 | [TCP 和 UDP 是不同连接器](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/connector/mod.rs#L231-L248)。三组各自同地址同端口，无法推断传输可替代。[UDP](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/tunnel/udp.rs#L878-L904)可占用通配临时端点。No-TUN 可有 UDP，当前观察器不允许自有 UDP 绑定 |
| listeners 四项通配，rpc_portal 通配 | 不继承 TCP、UDP、WG、WS 监听。[缺省监听](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L940-L956)可能生成多协议，强制空列表及 --no-listener。[RPC](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/rpc_service/api.rs#L178-L211)缺省或仅给数字会用通配地址，端口为零会选空闲口。显式回环和 /32 白名单，SSH 转发与管理分开，仅授权两项 |
| flags.bind_device 关闭，dev_name 非空 | [前者](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/connector/mod.rs#L270-L278)控制出站绑定地址选择，保留 false。经核准的网络路径仍须确认。[后者](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/instance/virtual_nic.rs#L500-L550)用于虚拟网卡，No-TUN 下不复用 |
| flags.proxy_forward_by_system 开启 | [系统栈转发捷径](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/instance/instance.rs#L101-L133)只在非 No-TUN 生效。新配置固定 false，不改 Windows 全局代理。No-TUN 仍启动用户态 IP 代理 |
| flags.enable_kcp_proxy、enable_quic_proxy 开启 | [发起和接收](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/instance/instance.rs#L1051-L1074)独立控制。两者都属于可选能力，首轮禁用发起、输入及对应中继。需要加速或兼容性依赖时重新评审 |
| flags.relay_all_peer_rpc 开启 | [外网准入](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/foreign_network_manager.rs#L949-L964)可因该开关越过名单拒绝。关闭并将[默认通配名单](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/config.rs#L31-L75)显式设为空，按[匹配规则](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/global_ctx.rs#L373-L385)拒绝非空外网名。另设 disable_relay_data 限制[业务转发](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/peer_manager.rs#L986-L1015)。自身经中继和控制面通信仍需独立批准 |
| 未指定 P2P、打洞、发现 | 关闭常规 P2P、[TCP](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/connector/tcp_hole_punch.rs#L565-L577) 和 [UDP](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/connector/udp_hole_punch/mod.rs#L575-L587) 打洞、对称打洞、UPnP，显式置空两组 [STUN](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/global_ctx.rs#L292-L302)。[need_p2p 例外](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/connector/mod.rs#L24-L52)仍可能触发其他连接，不能把静态对端集当成强制出站白名单 |

**实测裁定**　strict 返回 UNREVIEWED_OVERLAY_FLAGS。no-tun-all-peers 保留 6 项，省略 0，运行静态检查返回 TCP_PEERS_REQUIRED。no-tun-paired-tcp 保留 3 项并报告省略 3 项，补齐 DLL 后通过静态 Runtime.check。两个候选均未授权。没有核实 TCP 可独立工作、GUI 等价、协议互通、实际拓扑、DHCP 或真实目标路由。

### 仅监听回环仍需保护本机服务

No-TUN 的 [TCP](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/gateway/tcp_proxy.rs#L754-L771) 和 [UDP](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/gateway/udp_proxy.rs#L285-L320) 代理可能将发往自身虚拟地址的数据交给回环服务。上游[端口保护](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/global_ctx.rs#L759-L785)不涵盖任意本地应用。生成配置按 [ACL 枚举](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/proto/acl.proto#L8-L31)设置三条默认丢弃的链，只允许出站至核准目标 /32 的 SSH TCP 端口。拒绝从原配置导入 ACL。

[上游过滤器](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/acl_filter.rs#L318-L395)允许匹配出站记录的回复，也放行非 Data 和不能解析的包。应用 ACL 并不等于系统隔离。真实试验前需确认主机和覆盖网的信任边界、转发数据经过的链、控制通信及残余风险可接受。需要强制隔离时应在独立获准的隔离环境先验证，不能放开本机端口来排错。

## 本机权限与下一道关卡

1. **程序要求**　版本和语法检查均已在未提升进程成功。[ICMP 代理](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/gateway/icmp_proxy.rs#L218-L248)尝试创建原始套接字，No-TUN 容忍失败。Windows [限制原始套接字](https://learn.microsoft.com/en-us/windows/win32/winsock/tcp-ip-raw-sockets-2)。提升会改变暴露面，现有 TCP/UDP 表也不能证明没有原始套接字。尚未证明所有实际组网步骤可在普通权限运行。
2. **普通用户资格**　上轮宿主与桌面均提升且[没有关联令牌](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ne-winnt-token_elevation_type)。本轮沙箱用私有路径复检遇到 PermissionError。宿主有权只读复检，但不能通过 ordinary。两边的结果不能拼成一次合格运行。重开同一终端不能解决此问题。
3. **本机可选方案**　优先在已有、可合法访问所需文件的非提升 Windows 登录会话内，只读核对实际令牌、程序与私有目录访问能力、目标信任引用、进程和端口，不调用厂商程序。没有合适会话时可用已有的独立普通用户控制端和它自己的可信引用。Windows [受限令牌](https://learn.microsoft.com/en-us/windows/win32/api/securitybaseapi/nf-securitybaseapi-createrestrictedtoken)可以限制子进程权限，但不能证明普通桌面兼容性或代替私有文件授权。本轮不创建令牌、账户或服务，不调整 UAC 和 ACL。
4. **若仅有当前提升桌面**　下一步为评审 [ADR-0009](../../adr/0009-managed-windows-policy.md) 的一次性本地提升模式。优先隔离普通权限子进程。该模式未获接受、未实现，不能用开关跳过 ordinary。保留 No-TUN，拒绝系统改动。即使批准设计仍需实现、回归和新的操作授权。

### 单会话申请草案（尚不可执行）

待上述权限和隔离满足、网络所有者确认允许新实例和纯 TCP 后，按[规范](../../15-managed-connectivity.md)私下补齐操作者、真实程序和 profile 引用、三个文件摘要、UTC 截止、唯一目标与账户、主机信任、网络及巡检摘要。建议沿用已有独立信任的单一主机，重新核实其适用性。历史直连许可不沿用。

- 确认没有可复用的外部路径。GUI 由操作者决定是否退出。存在冲突、来源不明、地址或身份变更均停止。仅一次 managed.refresh，窗口最长 30 分钟。Core 和 CLI 各一次 --version，各限 2 秒，匹配 2.6.4-8428a89d。
- no-tun-paired-tcp 仅在逐项批准三条 TCP 对端和省略三项 UDP 后可选。明确批准动态地址、加密握手、保持连接、路由及控制消息。首选直达一跳，不批准额外中继、网络发现或主动探测。若不能排除未批准的额外通信就不启动。需中继时重新绑定唯一下一跳。
- 仅一个启动实例，30 秒内最多 30 组采样，SSH 前后各一组。只允许 127.0.0.1 的 TCP 50222 至唯一目标和 50223 管理口，route list 和 port-forward list 各至多 32 次，每组共 2 秒。禁止额外 TCP 试连。现有观察器快照只核验被观察时的状态。
- 一次严格 HostKeyAlias 验钥的公钥 SSH，独立授权 system=true、gpu=false、envs=[]，连接 5 秒、本机 20 秒、远端 12 秒。无 NVIDIA 依赖，无重试或换路。
- 只对自建句柄强制终止，等待至多 10 秒。核实自有监听、敏感临时配置、锁及系统状态，保留单次消费标记。任何异常停止，无法确认退出或残留时保留现场，另批恢复。

## 回归与交接

本机 Windows 10，Python 3.13.7。使用仓库已有隔离环境，未增依赖。下表 Python 模块命令的共同前缀为 `& .\.venv\p00q-dev\Scripts\python.exe -I -B -m`。

| 命令 | 结果 |
|---|---|
| pytest -q tests/test_managed.py | 90 通过，均为合成测试 |
| pytest -q -rs | 263 通过，另 3 子测试通过。Linux 管道选择器、目录描述符两项跳过，0 失败 |
| ruff check . | 通过 |
| ruff format --check . | 84 个文件符合格式 |
| mypy --strict src | 16 个源文件通过 |
| mypy --strict --platform linux src | 16 个源文件通过，仅静态检查 |
| labmoor validate examples/experiment.toml --json | ok=true，schema_version=1，execution=not_submitted |
| 文档与索引本地检查 | FILES.md 对照 git ls-files --cached --others --exclude-standard，96 文件。相对链接、代码围栏、JSON、TOML、Python 语法和行尾检查通过。31 项需求、32 个案例、21 个固定版本索引一致 |
| git diff --check | 通过 |

- R01、R02、R20 及 Q01 相关输入边界由 test_explicit_peer_policy、test_paired_cli_preview_only、test_reject_unsafe_conversion 覆盖，拒绝不完整配对及未知策略，离线输出不含秘密。
- R02、R19、R21 和 Q03、Q30 的本阶段子集由 test_packet_required_before_execution、test_policy_and_dll_invalidate_approval、test_ordinary_required_even_with_verified_files、test_target_only_overlay_rules、test_controller、test_opt_in_refresh_stops_after_identity_failure 覆盖。模拟拒绝变更、冲突、错路、身份异常及未确认清理。没有新增远程取证或托管 CI。

以下为 `git status --short --branch --untracked-files=all` 及本次完整变更范围。无暂存、提交或推送。

```text
## main...origin/main
 M FILES.md
 M docs/15-managed-connectivity.md
 M docs/adr/README.md
 M docs/status.md
 M src/labmoor/commands.py
 M src/labmoor/easytier.py
 M src/labmoor/observer.py
 M tests/test_managed.py
?? docs/adr/0009-managed-windows-policy.md
?? docs/evidence/P01/gate-b-resolution.md
```
