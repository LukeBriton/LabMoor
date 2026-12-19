# 为同一实验核对备用 SSH 路线

用途是在原节点仍保存实验、已有部署和独立入口均可核实时，通过选定的另一条直达路线
读取原回执。仅在受信控制端操作。不会提交、取消、搬移或重建实验。原路径、硬件、
环境、数据和文件的可用性仍需分别确认。

## 建立站点依据

1. 请站点运维确认同一台机器是否有获批的原生 SSH 入口。若只能通过机构 VPN
   访问，先按站点说明接入，再核实操作系统所选的实际路由、目标端口和访问时段。
   必须确认路径在原覆盖网退出时仍可用。当前没有第二条已获批的真实研究入口。
2. 通过独立可信渠道核对每个目标的主机公钥、账号和授权使用的凭据引用。
   应在原路径可信时登记并对同一个已知 Run 进行只读比对。先核对站点身份，再核对
   原部署引导器和回执。出现启动或挂载差异时保留历史，交站点确认，不替换旧绑定。
3. 若机构只提供堡垒机，需取得正式多跳接入规程、两跳独立信任和访问批准。
   当前候选拒绝跳板和代理指令。获得新授权、实现并验证逐跳约束前不接入。
   不建立反向隧道，不公开端口，不安装网关或站点代理。同一覆盖网下切换客户端、
   别名或管理方式不能证明路径独立。

## 受信终端登记

按[工作台手册](23-research-workbench.md)选择原控制根与已验证安装。准备独立的静态
SSH 配置和站点已核对的专用 `known_hosts`。下例中的地址、端口和路径均为占位值。
`Host` 为本机别名。实际配置只放在本机私有目录，不放进研究项目、仓库或对话。

```text
Host approved-path
    HostName node.example.invalid
    Port 22
    User PRIVATE_USER
    IdentityFile "PRIVATE_IDENTITY_FILE"
    UserKnownHostsFile "PRIVATE_KNOWN_HOSTS"
```

使用绝对路径或 `~/`。凭据只校验文件元数据，认证交由系统 OpenSSH。
信任文件只允许此精确目标的 1 至 8 行公钥，可有注释。22 端口使用目标名，其他端口用
`[目标名]:端口`。仅支持普通 Ed25519、RSA、ECDSA 公钥行。拒绝哈希主机名、
通配符、混合目的地和共享原信任文件。不要通过绕过已有校验补齐缺失的密钥。
登记后再编辑外部 SSH 配置不改变已封存的路线。凭据或信任变化会停止本次使用。

```powershell
$Run = 'ORIGINAL_RUN_ID'
$PathOptions = @('--run', $Run, '--config', 'PRIVATE_STATIC_CONFIG',
  '--alias', 'approved-path', '--network', 'institution-vpn', '--priority', '10')
Invoke-LabMoor research register-route @PathOptions --json
# 检查原部署、初始与备用绑定、依赖类型和顺序后，在五分钟内确认
Invoke-LabMoor research register-route @PathOptions --confirm REVIEW_STAMP --json
Invoke-LabMoor research routes --run $Run --json
```

`--network` 可用 `native`、`institution-vpn` 或 `external-overlay`，仅描述人工确认的网络依赖。
`--priority` 为 1 至 99 的展示顺序，小值优先，默认 50。每份部署最多八条有效备用路线，
本地登记历史上限 128 条。登记、列出或撤回都不连接服务器，不增加调度候选。

## 逐次批准与核对

在「实验记录 → 配置与证据 → 备用路线」按路线摘要核对，或在交互终端执行下列命令。
`ROUTE_DIGEST` 用上一条命令输出的 `items[].key` 替换。

```powershell
Invoke-LabMoor research route-status --run $Run --route ROUTE_DIGEST
```

确认时检查原 Run、原 Attempt、部署摘要和两条路线的绑定。批准窗口不超过 90 秒，
一次最多两次 SSH。先由原固定引导器核对节点、存储、Runner 与握手，再读取原状态。
两步复核操作人、许可、凭据元数据与信任。执行后撤销临时许可，原有占用只随原实验
合法状态转移。默认的「核对状态」仍使用主路径。不能通过备用路径上传、同步或取消。

| 界面状态 | 何时继续 |
|---|---|
| 尚未核对 | 确认站点许可、已登记的独立公钥与真实路径后，逐次审批 |
| 上次回执已核实 | 区分本次实验与同部署的其他实验。只证明上次核对，当前连通性未知 |
| 上次超时 | 保留原状态。查明路径已恢复后，显式重新审核 |
| 停用、未完成或记录不一致 | 不重试。保存传输和原回执，核对信任、部署与台账。原节点隔离时按原通道手续处理 |
| 已撤回 | 仅保留证据。若需再接入，先独立核准并登记新绑定 |

```powershell
Invoke-LabMoor research retire-route --route ROUTE_DIGEST --json
Invoke-LabMoor research retire-route --route ROUTE_DIGEST --confirm REVIEW_STAMP --json
```

本机权限与审计约束见 [ADR-0030](adr/0030-recovery-routes.md)。
[回环 SSH 验证](evidence/P05/alternate-routes.md)与[生产现场](evidence/P05/connection-recheck.md)分开记录。
