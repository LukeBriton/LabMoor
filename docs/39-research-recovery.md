# 离线核对研究任务的预留

提交后失去连接，先在原工作台打开「预留核对」。查看仍预留的尝试，或粘贴完整
Run UUID 查询一项。也可以从概览列表选择「核对预留」。记下原 Run、Attempt、
发送状态、观察时间与下一步。页面不连接远端，不轮询。回到首页重新核对才会取得最新列表。

这个入口从 dev19 开始提供，面向已有 **research v1** 控制根的原操作员。
[本机 CPU 练习](27-local-controller.md)使用另一类控制根和队列。
在练习根核对本机任务，请打开控制器的任务中心。不要把研究数据库复制到练习根。
不需要升级 Runner，未向 Agent 增加读取研究预留的权限。

## 从终端核对

使用已核对的 dev19 或后继兼容版本。`$Python` 为该版本的解释器，
`$Research` 为获准查看的原研究控制根绝对路径。只运行需要的行。

```powershell
& $Python -I -B -m labmoor --home $Research research recovery --json
& $Python -I -B -m labmoor --home $Research research recovery --limit 5 --json
& $Python -I -B -m labmoor --home $Research research recovery --before $Cursor --limit 5 --json
& $Python -I -B -m labmoor --home $Research research recovery --run $Run --json
```

用上页的 `recovery.next` 作为 `$Cursor`。值为 null 时已到末页。默认每页 10 项，
范围 1 至 25。按最初预留的顺序从新到旧，每次请求使用一次独立的只读事务。
游标记录在此期间结束也可以继续往前查。新记录需回首页查看。
`$Run` 用原 Run UUID，单项查询不可同时分页，可查已结束及未发送记录。

## 如何阅读

| 看到的证据 | 下一步 |
|---|---|
| `BEFORE` | 仍在发送前准备。核对原发送端，保留记录 |
| `UNSENT` | 有未发送记录。检查原批准范围 |
| `CROSSED` 和 `NONE` | 已放行发送，尚无接收依据。保留资源，按原 Attempt 核对，勿另行重投 |
| `RECEIPT` | 有接收回执。对照 `execution` 和 `observed_at` 检查上次观测 |
| `CANCEL_REQUESTED` | 已发起取消。等待原尝试的终态证据，再核对是否取消 |
| `TERMINAL` | 对照原结果，区分成功、失败、取消和拒绝 |
| `REFUSAL` 或 `ABSENCE` | 查看原拒绝或可靠缺位证明，保留核销依据 |

`STALE` 只说明观测过期。`UNREACHABLE` 只说明最近一次联系不可达。
原登记、Runner、调查或部署出现问题时，先独立核对原节点、账号与存储的延续性。
若提示发送状态待核对或身份变化，不能仅凭当前空闲、主机名一致或一次验钥通过就释放资源。
此页不会接管、撤销、取消、重连或迁移。读取失败时保留原根，使用既有 `research verify`
核查本机证据。不要据此把预留计为零。

## 数值范围

- `total` 包含范围内全部研究记录，`held` 是其中仍预留的条数。列表跨页汇总原根，
  单项只统计该 Run。每行保留原申请量，即使该项已经结束。
- 核数、MiB 主存和 GPU 卡位只汇总仍预留的申请。卡位按请求数累加，同一卡可能多次出现。
  其他控制器、旧队列和他人的任务不在其中。安排新任务仍须独立查验权限与实际容量。
- `storage_bytes` 是单项毛计费的十进制字节串，尚未抵扣单独测量值。看节点存储余额请使用原预算页。
- `at` 是本次本机核对的 UTC 时间。各行的观测和结束时间来自原证据，可能为空。
  `evidence` 是去除自身后的本次输出摘要，时间改变时也会改变。它无法用来批准任务。
  输出保留关联标识，请按项目私有记录保管。
