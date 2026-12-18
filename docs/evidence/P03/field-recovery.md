# P03 · 实机关机与 A 恢复

**原 Run、Attempt 和远端 boot 均匹配，A 成功，退出 0。** 恢复阶段用 8 次 SSH，累计 19/32。全程未补交。以下为 2026-12-18 UTC。

| 时间 | 来源与事件 |
|---|---|
| 13:55:26 | p10 回执中的 started，随后在关机前校对确认 [A 运行中](field-a.md) |
| 13:55:46.361 | 原 Windows 控制端私有交接就绪，后续终端退出 |
| 13:57:41.302 | Windows System，User32 1074，正常关机请求 |
| 13:57:47.706、13:57:50.302、13:57:51.016 | EventLog 6006、Kernel-Power 109、Kernel-General 13 |
| 14:02:26 | 原 p10 回执中的 exited，位于控制端关机与下次启动事件之间 |
| 14:07:04.979 | Windows Kernel-General 12，新启动事件。Kernel-Boot 27 类型 0。系统 LastBootUpTime 对应 14:07:04.500 |
| 14:07:18.053 | EventLog 6005。该窗口未见意外关机事件 41、6008 |
| 14:10:38.219 | 完成私有证据与离线恢复核查 |
| 14:13:17 | 原 A 校对取得终态，随后续读和取回产物 |

操作者正常关机并重新登录。用 `Get-WinEvent` 查询本机 System 事件，用 `Get-CimInstance -ClassName Win32_OperatingSystem` 核对启动时间。事件 13 至 12 相隔约 **553.96 秒**，较约八分钟的目标长约 74 秒。该间隔反映系统事件时间，未测量物理断电时长或两机精确时钟偏差。未单独采集 IDE 退出时间。未发起自动关机。

## 先离线找回，再授权取回

原操作者报告已重启并要求继续。核实同一控制端、操作者、解释器、库存、台账摘要和完整性交接、现场工具标识、已消费审批、原项目的两处修改及初次同步文件。核对 [Q5](q5.md)、[Q6](q6.md) 和 [Q7](q7.md) 信任、身份、隔离与原有路由。窗口提示只在两批协作和站点授权仍有效时继续，沿用生产交互确认。未自动启动组网。

```powershell
$list = labmoor --home $store runs list --json | ConvertFrom-Json
labmoor --home $store status $run --json
labmoor --home $store reconcile $run --json
labmoor --home $store sync $run --blocks 1 --json
labmoor --home $store artifacts $run --json
labmoor --home $store summary $run --json
```

$run 由交接记录和 SQLite 按计划 ID 唯一匹配。前两条离线结果为 RUNNING / STALE，仅代表关机前最后观测。末条离线重读本地结果。

| 操作 | SSH | 实测 |
|---|---:|---|
| reconcile | 2 | hello 后核对原提交摘要、快照、boot、输入证明及原三个事件前缀。只新增 exited。状态 SUCCEEDED，无信号、输出错误或截断 |
| sync | 3 | stdout 从 237 续取 5533 B，完整长度 5770 B。stderr 从 0 取得 9 B。两流世代与原证明一致，原前缀不变，逐字节符合序号 0–419 和预期结束行。COMPLETE、logs_synced=true |
| artifacts | 3 | hello、10 B 内容、偏移 10 的 0 B 末尾复核。文件世代、长度与摘要相同，独立发布，状态 VERIFIED |

[两次输出及摘要](field-b.md)均以原始字节复核。A 使用原冻结源码完成运行，未读到控制端后来修改的内容。此次没有现场注入断盘、日志轮转、远端重启或损坏。
