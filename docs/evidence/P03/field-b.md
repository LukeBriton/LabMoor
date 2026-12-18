# P03 · B 与独立工作副本

**B 成功，退出 0。** 2026-12-18 UTC，[原 A](field-recovery.md) 终态、完整日志、产物与离线 summary 全部通过后，核对修改后的本地内容，只恢复试验项目的 helper.py 和 message.txt。恢复字节来自原私有备份。重新核对三份原文、Git 索引和选择来源。B 使用 11 次 SSH，累计 **30/32**。

```powershell
$p = labmoor --home $store plan --snapshot $jobB --json | ConvertFrom-Json
$b = labmoor --home $store apply $p.plan.plan_id --confirm $p.plan_digest --json | ConvertFrom-Json
$runB = $b.run.run_id
labmoor --home $store reconcile $runB --json
labmoor --home $store sync $runB --blocks 1 --json
labmoor --home $store artifacts $runB --json
labmoor --home $store summary $runB --json
labmoor --home $store summary $runA --json
```

- 14:13:32 创建新计划，14:13:37 消费，14:18:32 到期。与 [A](field-a.md) 同一 532 B 快照、入口、解释器、来源、环境及取回限额。argv=["10"]，期限 30 秒。计划、批准、Run、Attempt 和提交摘要分别不同。确认前复算入口、参数、排除项、顶层计划摘要及三次连接预算。
- apply 用 3 次 SSH，hello、一次完整 put、一次 submit。初始 accepted 回执为 UNKNOWN / START_UNVERIFIED。等待 15 秒后显示校对确认，未轮询。14:14:17 发出校对请求。校对用 2 次 SSH，确认 accepted、supervisor、started、exited 各一次。启动 14:13:39，退出 14:13:49。SUCCEEDED，无输出错误或截断。
- sync 用 3 次 SSH。stdout 序号 0–9，两流 COMPLETE，logs_synced=true。artifacts 用 3 次 SSH，取回指定文件并在末尾独立复核，VERIFIED。两次 summary 均离线。
- 两份子进程证明的 work、out 和双流文件身份摘要各自独立，跨 Attempt 无交集。工作路径和生成的启动入口不同。两次产物内容相同、文件世代不同。本地两组 Run/Attempt 结果路径和实际文件标识分别独立。B 后重新验证 A 的提交、状态、审批及本地结果均未变。远端树中各文件当前身份仍需独立清点。

| 原始输出 | 字节 | 实测 SHA-256 |
|---|---:|---|
| A stdout | 5770 | `458b11289b174240f3900e7eb62993b563fbbd77d477b54bf74e141476948bac` |
| B stdout | 120 | `f74d789af728f4dfa314ce5b24590dba53ac218a6f2dc60227fe5acb8e4ed68a` |
| 每次 stderr | 9 | `161069badc0cc23058b13d7c068e45205f4333aa15fd78db9d68f5c9f1ae8983` |
| 每次 out/report.txt | 10 | `9939bd0daf58fb08f1b34196aaa3e6d1a35f24d6264756276c1e48189d4563a6` |

全部符合[事前向量](qualification.md)。监督者保存的作业 stderr 为 finished 加 LF，与 SSH 客户端的空 stderr 分开检查。两次按顺序执行，未验证并行隔离。
