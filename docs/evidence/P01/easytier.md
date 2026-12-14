# P01-N · EasyTier 可选接入评估

2026-12-15。建议先复用操作者已建立的网络。后续有独立需求时，再批准验证用户已安装的独立核心和单目标回环转发。P01 核心无 EasyTier 依赖。研究只查阅公开文档、发行记录与固定版本的源码文本，未读取私人指南中的节点或凭据，未获取二进制、启动核心、开端口或加入网络。

| 模式 | 网络由谁管理 | SSH 目标与边界 | 当前证据 |
|---|---|---|---|
| native | 操作系统 | 审批的直接端点 | 本地参数和故障测试 |
| external-overlay | 操作者或外部应用 | 已有路径，同一套系统 OpenSSH，无进程控制 | 与 native 参数一致，现网待验 |
| managed-overlay | 将来可选的单独适配器 | 只返回一项获准映射与独立 SSH 身份 | 公开资料和设计，待 Gate B |
| 间接访问 | 另行设计 | 跳板、可执行代理和 SOCKS5 均未开放 | 配置拒绝测试 |

## 版本与依据

- [v2.4.3 发行记录](https://github.com/EasyTier/EasyTier/releases/tag/v2.4.3) 对应 `2145ef40b9d778a137f6ca433441cea4ba5accd0`。[包信息](https://github.com/EasyTier/EasyTier/blob/2145ef40b9d778a137f6ca433441cea4ba5accd0/easytier/Cargo.toml#L6-L12)、[配置](https://github.com/EasyTier/EasyTier/blob/2145ef40b9d778a137f6ca433441cea4ba5accd0/easytier/src/common/config.rs#L32-L49)、[网络身份](https://github.com/EasyTier/EasyTier/blob/2145ef40b9d778a137f6ca433441cea4ba5accd0/easytier/src/common/config.rs#L220-L252)、[RPC 与转发](https://github.com/EasyTier/EasyTier/blob/2145ef40b9d778a137f6ca433441cea4ba5accd0/easytier/src/common/config.rs#L394-L403)、[启动转换](https://github.com/EasyTier/EasyTier/blob/2145ef40b9d778a137f6ca433441cea4ba5accd0/easytier/src/launcher.rs#L577-L600)和[实例逻辑](https://github.com/EasyTier/EasyTier/blob/2145ef40b9d778a137f6ca433441cea4ba5accd0/easytier/src/instance/instance.rs#L867-L908)可见共享秘密、RPC、port_forward 和转发刷新路径。no_tun、KCP 与 QUIC 代理默认关闭。发行说明有 KCP 和 QUIC 修复。未核实该版本的全部 CLI 开关、默认监听与端口转发实现。
- [v2.6.4 发行记录](https://github.com/EasyTier/EasyTier/releases/tag/v2.6.4) 对应 `8428a89d2dabc94c97d370ec607c6ca142473626`。[包信息](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/Cargo.toml#L6-L12)、[配置](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/config.rs#L42-L75)、[身份差异](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/config.rs#L375-L392)、[转发字段](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/common/config.rs#L551)与[启动转换](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/launcher.rs#L739-L772)显示新增的中继控制、无共享秘密的凭证节点路径及继续支持的代理标志。核心入口包含[配置文件](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L109-L112)、[关闭监听](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L258-L261)、[No-TUN](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L388-L392)、[转发](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L576-L579)和 [RPC](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/core.rs#L767-L777) 选项。发行记录提及 QUIC 代理修复和需管理员权限的 Windows UDP 广播中继，后者排除。
- [官方发行平台表](https://easytier.cn/guide/download.html)和 [GUI 安装说明](https://easytier.cn/guide/installation_gui.html)提供 Windows x64 GUI 与独立命令行程序线索。Windows 10 可列为候选。GUI 可能保存额外界面状态、服务配置或版本特有字段，禁止假定 GUI 导出的所有设置均可原样交给另一版核心。先确认实际核心、架构、完整性、选项及现网准入策略，再做同版本和跨版本测试。尚无本机二进制、普通用户权限或互通结论。
- [现行参数说明](https://easytier.cn/guide/network/configurations.html)与[转发示例](https://easytier.cn/guide/network/port-forward.html)支持评估无 TUN 和回环转发。转发页面的复数字段描述与示例中的单数表名存在差异。两个固定版本的内部配置均有单数 port_forward。不能用当下网页推定旧版文件、运行默认值、构建特性或混合版本的线协议。当前只验证两版共有字段的合成子集。

## 配置处理与证据层次

针对 2.4.3 时期配置，优先识别 TOML 的 [network_identity]、[[peer]] 和 [flags]。若有 RPC、监听器、转发、额外代理或凭证节点专用字段，停止导入并由操作者私下核实版本和差异。绝不把未经审核的原始文件用作启动参数。

```powershell
labmoor network import-easytier --file examples/easytier.synthetic.toml --core-version 2.4.3 --json
```

[预览器](../../../src/labmoor/overlay_preview.py)限制 UTF-8 输入 64 KiB、32 条 peer、每个 uri 最多 512 字符。仅允许 network_name、可选 network_secret、布尔 no_tun 及不透明 peer.uri。只返回版本提示、是否出现秘密、节点数、No-TUN 请求和预览状态。提示值只收 2.4.3、2.6.4。无 URI 可达性或语义校验，未判定 TOML 能否启动。合成用例覆盖合法输入、秘密脱敏、错误版本、格式、RPC、监听及转发拒绝。无实际配置转换、凭据保存或生命周期模拟。

未来把公开策略、私有网络引用、加入凭据、进程参数和单独批准的服务映射分别管理。网络名、peer、摘要和 enrollment secret 均按敏感数据处理。秘密只通过独立受限本地存储引用，若核心必须读文件，使用受限临时目录、独占 ACL、受控生命周期和失败清理。避免命令行秘密、继承 ET_* 环境、原始日志和通用 RPC。无可接受的控制面隔离就停。

## 回环方案的待验证条件

1. 候选路径为系统 OpenSSH → 127.0.0.1 独占高端口 → 独立核心 → 审批的单一覆盖网 SSH 服务。No-TUN 有望省去虚拟网卡。需实测无全局路由变化、无提权、无未授权 UDP/TCP 或管理监听。关闭组网监听、关闭 RPC 和允许一条本地转发是三个独立条件。TUN 可能需要驱动及系统变更，排除在首轮外。
2. 优先让受控进程直接绑定约定端口并核实监听者和地址。避免预探测后释放再信任。冲突、通配地址、IPv6 意外暴露、错误目标或无法核实所有权都拒绝。回环可被其他本地用户访问，须评估服务滥用及同机威胁。不提供任意目的地址、广域 SOCKS 或可执行 ProxyCommand。
3. TCP 字节流可作为 SSH 及其 SFTP 子系统的候选承载。远端身份使用独立预置的 [HostKeyAlias](https://man.openbsd.org/ssh_config#HostKeyAlias) 或已验证等效方案。需验证非默认端口的查找规则、错误映射、未知密钥和端口复用。P01 直连导入不支持此指令。回环服务可达不能替代远端密钥及账户验证。未实测 SFTP。
4. NAT 打洞、直接连接、发现、公共节点及中继可能产生目标以外的通信。需事先核准节点及允许的出站范围，验证受限网络、丢包、直连失败和中继限制。无法满足范围就退出。KCP/QUIC 代理保持关闭，无需改造 SSH。离线只读缓存，不下载、不唤起、不静默切换网络。

## 后续接口与进程所有权提案

- 接口仅需输入逻辑 ID、获准端点 ID、单项服务、策略版本与网络引用，返回实际 TCP 端点、预期远端身份和可选的本次资源句柄。每个端点独立授权，分别绑定账户和信任锚。地址、别名或逻辑 ID 相同均不足以合并。跨路径关联需重新证明主机与账户一致。身份失败不换路，未来重连必须保留 Attempt 并先核对未知结果。
- 操作者指定已安装核心的绝对路径、散列与版本。另获批准后才运行受限版本检测，按该版已核验的配置文件参数传递一个经审核的本地文件。避免搜索工作目录、自动升级、启动服务或接管 GUI。先核实外部实例，遇到同网、归属不清或重复启动时拒绝，已有路径交还 external-overlay。
- 用私有互斥记录、进程句柄、启动时间、路径和配置摘要确认所有权。启动后依次核实自身活性、监听、网络加入、指定映射、获准目标可达性。SSH 单独验权。按[独立 Gate B](gates.md)限制等待和清理。出错只给固定类别与脱敏状态，退出只处置本次可证明拥有的资源。程序崩溃后禁止仅凭 PID 终止进程。
- 未来在隔离测试中模拟假就绪、重复实例、过期句柄、端口抢占、超时、退出失败及已有 GUI 实例。上述模拟尚未执行。另批后再做 Windows 10 普通用户和两版现网验证。拟议操作如下，目前会返回参数错误。

```powershell
# Future only
labmoor network status
labmoor network connect network-B
labmoor network disconnect network-B
```

实验室便携配置包可列出逻辑主机、端点、认证类型、网络引用、声明的公钥或指纹、权限建议与来源。严禁携带共享 SSH 私钥，入网凭据另交。导入后须带外验钥并重新审批。VS Code Remote SSH 可另行预览导出独立文件或由用户显式选择 Include，禁止自动改写用户配置或传递巡检许可。

## 许可证和维护成本

两版根目录 [2.4.3 LICENSE](https://github.com/EasyTier/EasyTier/blob/2145ef40b9d778a137f6ca433441cea4ba5accd0/LICENSE) 和 [2.6.4 LICENSE](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/LICENSE) 均为 GNU LGPL v3 文本。参照 [GNU 条款](https://www.gnu.org/licenses/lgpl-3.0.en.html)进行设计分流。未完成具体发行物或全部传递依赖审计，公开发布须另行审查 ADR-0004。

| 方式 | 后续成本与判断 |
|---|---|
| 引用用户自备程序 | 优先。独立进程、无随包副本，仍要核实来源、版本、权限和接口兼容 |
| 应请求下载 | 需要明确许可、来源校验、离线策略和分发责任判定，暂缓 |
| 随包提供二进制 | 逐件审核核心、GUI、驱动、动态库和第三方声明，落实许可通知及对应源码等义务，暂缓 |
| 链接或嵌入 | 另查组合作品、替换与重新链接权利、安装信息等条件，增加构建和更新负担 |
| 修改后再发布 | 逐项核实变更标记、许可延续、源码提供及第三方权利，当前无此授权 |
