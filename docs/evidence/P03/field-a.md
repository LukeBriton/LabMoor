# P03 · A 首次执行和关机前交接

2026-12-18 UTC，[Q7](q7.md)通过后使用 8 次 SSH，批次 I 共 **9 次，累计 11/32**。取得原 Attempt 的 RUNNING 观测、已验证输入和 237 B stdout 前缀。后续见[实际关机恢复](field-recovery.md)。

## 离线准备

- 独立普通 Git 项目无 HEAD，main.py 和 helper.py 在索引中，helper.py 的工作树字节不同于索引对象。message.txt 显式未跟踪。三个文件均匹配[样例](../../../examples/snapshot-project/main.py)，原始 LF 字节另存私有盘。清单按文件名排序共 532 B，快照 `e51e41326cfa9c0500aba9f4979f6a12a0558ca7196dde63a448b81ca1bab4be`。无删除、忽略或未列入的所选文件，其他路径默认排除。
- 用独立演练台账运行两份离线 plan。用内存合成记录演练已受理、运行中、日志游标及交接回读。测试正确的顶层 `plan_digest`，拒绝仅内嵌或错误摘要。未调用交互确认或消费正式审批。实测前正式试验库仍为空。保留 [P02 Gate D 原失败](../P02/p10-disconnect.md)。
- 下列命令以[生产 CLI](../../../src/labmoor/snapshot/planning.py)参数表示。私有变量代表当次已验证路径和标识。实际按返回码及顶层 ok 逐步继续。计划在 13:55:16 创建，13:55:23 消费，14:00:16 到期。确认前重建完整计划，对照 SQLite 原文、顶层摘要、身份、快照、有效期和 3 次连接。按计划 ID 查唯一 Run。

```powershell
$p = labmoor --home $store plan --snapshot $jobA --json | ConvertFrom-Json
$a = labmoor --home $store apply $p.plan.plan_id --confirm $p.plan_digest --json | ConvertFrom-Json
$run = $a.run.run_id
labmoor --home $store reconcile $run --json
labmoor --home $store sync $run --blocks 1 --json
```

## 执行与初次同步

[系统解释器](q5.md)路径和摘要匹配，生成的 launch.py 摘要经重建核对。解释器参数为 `-I -S -B -u`，执行启动文件，项目入口 main.py，argv=["420"]。单 CPU 直接子进程，540 秒期限，grace_seconds=2，escalate=false，每流 16384 B。PATH=/usr/bin:/bin、LC_ALL=C.UTF-8、CUDA_VISIBLE_DEVICES 为空、OMP_NUM_THREADS=1。仅准一个 out/report.txt，单项与合计均限 4096 B。

| 操作 | SSH | 观测 |
|---|---:|---|
| apply | 3 | hello、一次 put、一次 submit。冻结内容逐字节相同。put 返回 end=532、ready=true。13:55:26 受理，首份回执只有 accepted，状态 UNKNOWN / START_UNVERIFIED，尚无启动证明 |
| reconcile | 2 | hello、校对。13:55:35 发出校对帧。原回执扩展为 accepted、supervisor、started，各一次。FRESH / RUNNING / NONE。实际入口、解释器摘要、工作目录、快照及提交身份通过验证 |
| sync | 3 | hello、两流各一次 pull。stdout 为序号 0–18 的完整 237 B，stderr 0 B。两流 PARTIAL，logs_synced=false。游标、世代和前缀摘要均已核对 |

只在初次同步通过后修改本地试验项目的 helper.py 与 message.txt，main.py 未变。未触碰冻结副本。交接时离线 runs list 和 status 对应唯一原 Run，记录控制端、私有位置、操作者、Run、Attempt、绑定、审批消费、计划及提交摘要、启动标识、事件、双流游标、预算与 Windows 原启动事件。私有交接记录已同步、回读，SHA-256 为 `a2f888ad0dd9d42030dc6b3f990974d5cc523a9801f13f0025c8e5aa50675365`。13:55:46.361 就绪，控制进程退出 0。未向交接数据写入凭据或可执行恢复脚本。
