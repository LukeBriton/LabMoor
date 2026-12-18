# P03 · 最终只读清点结果

**2026-12-18 UTC，清点通过，累计 31/32 次 SSH。** 现场有 33 个对象。四个历史进程身份均为 absent，没有 different 或 present。清点未移除任何对象。剩余一次仅可在操作者另行批准实测清单和固定清理命令后使用。

## 授权与复核

维护者接受 [A/B 两批试验](field-matrix.md)。本次起始 `git status --short --branch --untracked-files=all` 只有 `## main...origin/main`。本地 HEAD、origin/main 和 `git ls-remote --exit-code origin refs/heads/main` 均为 `c2422df31be561aee696135478c1ca6800358da8`。原操作者另确认当前站点允许这一次读取、原 p10 共享普通账户权限与协作窗口有效、其他人不干预、原控制端唯一写入、节点本地 HOME 和配额满足条件、登录初始化无额外输出或写入，接受同 UID 风险。

- Windows 原控制端复算 [Q5](q5.md) 和 [Q6](q6.md) 绑定、两代归档、关机交接、启动事件、原 SQLite 台账、两份终态回执、28 份请求及响应、日志和产物。对照两份库存核实账户、端点、profile、系统 OpenSSH 9.5.4.1、凭据文件标识、完整信任文件和三条端点主机公钥，核查程序未读私钥内容。两类隔离标记均缺位。核对 GetBestInterfaceEx 和活动路由表，仍为已建立的 external-overlay 直达路由。
- 从原始帧和台账分别重建[已审提案](residual.md)。私有 review.json 的 SHA-256 为 `cb15c8c153cd6f585161f66ed2344e4e189d6c310f4296bc0d0372448b0e70b3`。[脚本](residual.py) 12064 B，完整命令 12165 B，规范 stdin 883 B 含 LF。三个材料逐字节匹配，未代入现场链接数或其他参数。
- 仅一次 `transport.bounded([*transport.client_args(host), command], packet, timeout=20, request_limit=883)`。沿用 [Q7](q7.md) 严格验钥、单次尝试、连接 5 秒、shell=False 和双流上限。审计钩子核实进程调用、环境、命令和输入，按实际启动计次。独立采集管道、越界标记与进程退出码。原始记录在原私有目录独占写入、同步和回读。

| 现场观测 | 实测 |
|---|---|
| 控制端 UTC | 14:48:07.815–14:48:08.579，单调计时 763.6042 ms，含本机分派记录开销 |
| 传输 | 启动 1，退出 0，未超时、重试或溢出。stdout 4915 B，stderr 0 B，限额分别为 65536、8192 B |
| 响应 | 一行规范 ASCII JSON 含末尾 LF，低于 8192 B 验收上限，重编码一致，ok=true，stage=complete |

## 对象、内容与进程

| 分组 | 目录 | 普通文件 | 现场核对 |
|---|---:|---:|---|
| 公共 | 1 | 2 | 根与归档身份同 Q6，p03.1 为 57461 B，共享 source 为 532 B |
| A job 和 Attempt | 4 | 11 | context 1712 B、incoming 532 B、launch 556 B、三份源码合计 532 B、报告 10 B、receipt 2975 B、verified 871 B、双流 5770 和 9 B |
| B job 和 Attempt | 4 | 11 | context 1710 B、incoming 532 B、launch 556 B、三份源码合计 532 B、报告 10 B、receipt 2972 B、verified 871 B、双流 120 和 9 B |

- **R02、R19、R21**　完整成员集合匹配。33 个对象与 HOME 同设备、原属主，inode 各异。目录均 0700，根、job、work、out、Attempt 的链接数严格为 `[6,3,3,2,2]`。24 个普通文件均 0600、单链接。全部逻辑大小 115136 B，其中普通文件 78272 B。脚本逐项累加 st_blocks × 512，分配量合计 196608 B，低于 4 MiB。响应只携带分配量总值。控制端另按对象尺寸复算逻辑总量，检查分配量单位和上限。
- **R08、R09、R10、R24、R28**　22 个已知文件内容摘要全部匹配。两份 receipt 分别验证规范编码、claim 形状、剔除 claim 后的提交与完整事件摘要，首次取得两份含 claim 的原文件摘要。清理将复核全部 24 个原始摘要。另核验工作与输出目录、双流身份及两份产物世代。未在公开材料中记录私有值。
- 只按两份终态回执的 supervisor 与 started 记录检查四个进程身份。脚本将 procfs 路径缺位和已出现不同属主或启动计数区分处理。此次四项均缺位，没有以 PID 复用推定缺位。未扫描节点其他进程。关机期间的实际恢复见[恢复记录](field-recovery.md)。

独立的本机只读复算禁用网络和子进程，核对完整双流、实际退出值、台账、路径树、链接数、逐项尺寸、摘要与计数。现场结果只反映本次观测，不能排除同 UID 后续替换。没有重跑 CI、项目或任何早期现场操作。提交范围为本记录、FILES.md、P03 证据索引、资格计划及项目台账。使用[文档检查](../P01/gb-verification.md)及 Git 差异检查。
