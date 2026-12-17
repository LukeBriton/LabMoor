# P02 · p10 分步授权

[839083e 的四项托管检查](hosted-839083e.md)已通过，保留 [96709ba 的格式失败](hosted-96709ba.md)。**[预检 A](p10-preflight.md)、[文件创建 B](p10-file.md)、[首次安装 C](p10-install.md) 和 [生产握手](p10-handshake.md)各用一次 SSH，授权均已用完。** 以上证据均已获维护者接受。[D 已用完 10 次 SSH](p10-disconnect.md)，两次校对均只见终态，缺运行中恢复，未通过。不得补投。[E 已用完 10 次 SSH](p10-lost-ack.md)，实测取得运行中观测。F 与收尾均未授权。P01 巡检许可不延用。不得启动受管 EasyTier、改账户、调整服务、启用 linger 或更改 SSH 配置。

维护者确认 p9、p10、p11 的 SSH 账户各有多人使用。只有 p10 是本次 [cooperative-shared-uid 候选](../../adr/0012-existing-run.md)。操作者已确认 p10 本次 Runner 位置使用适用的节点本地存储。不据此推断其他路径或其他主机的 UID、HOME 或后端。维护者经验是通常无需调度器，小量 HOME 测试可行，2 MiB 预算可接受。此前有程序在断线后继续，也有程序在关闭 VS Code 窗口时结束。以上不证明站点政策、配额或退出时的行为。

## A · 一次只读 SSH，已完成

以下保留原批准边界。维护者明确说明未核实非交互启动配置，允许仅此次尝试。这项决定不延用至 B 或其他操作。

仅从原控制端使用 [P01 A-G](../P01/integration-qualification.md) 原私有 inventory 中唯一的 p10，原共用普通账户、原地址及端口、原本地 IdentityFile 引用和 UserKnownHostsFile，走操作者已建立的 external-overlay 直达路径。批准仅适用于下述固定命令的一次尝试，任何失败均不重试。没有单独明确批准就不连接。

- 本机离线复核已通过。静态导入原别名与库存全字段相同。身份文件存在且引用及文件标识匹配，未读私钥。精确端点匹配 3 条已知主机公钥。原 profile 和完整信任文件摘要与历史绑定相符，无阻断 P02 绑定的身份隔离。复核时用审计钩子禁止写入、子进程和连接。在线可达性、当前服务端密钥、实际 UID 和 HOME 仍未验证。
- 执行前私下重核批准范围、固定测试路径的只读许可、可信 POSIX shell、无写入的启动配置、原路径就绪、库存和信任绑定。任一变化即停。只用 [transport.client_args](../../../src/labmoor/transport.py) 原端点模式，系统 OpenSSH `-F none -T`、BatchMode、StrictHostKeyChecking=yes、UpdateHostKeys=no、IdentitiesOnly=yes。禁用代理、转发、复用、交互认证和回环替代。仅追加一个命令参数，shell=False，stdin 为空后关闭。ConnectionAttempts=1，连接上限 5 秒，客户端进程上限 20 秒。
- [preflight.py](preflight.py) 原始 ASCII 为 **5999 字节**，含末行 LF，SHA-256 为 `662f8d1936926e0d13f4e5cd34abdf869ec6fab513fac44401dc76fa20190e94`。固定前缀 `exec /usr/bin/python3 -I -S -B -c ` 拼接完整原文的 shlex.quote，命令 **6035 字节**，SHA-256 为 `c2662da9d35c5c91686d8395c9ab131af2c9835d2e7ac775f5d1b4608b1eb26a`。逐字节比对后才能发送，不代入任何库存或用户输入。
- 只运行此探针。不得创建文件、目录或锁，不安装或执行 Runner，不运行 smoke.py 或其他测试进程，不检查 GPU，不接触 p9、p11。仅接受退出码 0 和一行含 LF 至多 8192 字节的 ASCII JSON。底层 bounded 的 stdout、stderr 硬上限分别为 65536、8192 字节，调用方另验上述 JSON 限制。错误流和返回内容均不可信，原始结果保留在私下。超限、截断、歧义或身份不符即停。

### 只读证据与停止条件

1. 核对 Linux、非 root 且相同的实际和有效 UID、HOME 规范路径及权限、架构、UTC、boot ID、探针自己的 procfs 启动计数与父进程、选择器、setsid、管道、waitpid、fsync 和 replace 接口。核对 /usr/bin/python3 的实际版本 ≥3.11、两位次版本的真实 /usr/bin/python3.X 路径、sys.executable 和 /proc/self/exe 身份一致。只读此系统 ELF 的元数据、执行权限和 SHA-256，最多 128 MiB。3.12 仅为示例，不支持时停止，不安装或切换 Python。
2. 查 HOME 的只读标志和普通用户可用字节。仅查固定的 `$HOME/.labmoor-runner-v1` 和 `$HOME/labmoor-qualification` 两个目录状态。后者符合属主和模式要求时才核对指定 smoke.py 的元数据及摘要，限读 1 MiB。拒绝链接、文件多重硬链接和异常权限。不列目录、不读取既有 Runner 内容，不调查其他进程、历史、凭据或实验。若测试路径可能属于他人且无权核对，停止。
3. 对 HOME 及已存在且通过检查的这两个目录用 O_PATH 打开，核对文件身份。从[自身 fdinfo](https://docs.kernel.org/filesystems/proc.html) 前 4096 字节取 mnt_id，按 ID 和设备号在[自身 mountinfo](https://man7.org/linux/man-pages/man5/proc_pid_mountinfo.5.html)中匹配，每次至多 1 MiB 加 1 字节越界检测。仅追加匹配的文件系统类型，不导出挂载表、来源、选项或无关路径。目录不存在时只有 HOME 的候选信息，不推断将来目录的挂载。
4. ext4、xfs、btrfs 等只能列为本地盘候选。NFS、CIFS、Ceph、Lustre 等按网络或分布式存储处理。FUSE、overlay、unknown、无匹配、跨设备或共享情况不明均暂停。类型、相同设备号和一次观测无法证明节点独占、配额、锁、原子性或耐久性。负责人须确认 HOME 在 p10 的实际后端、其他节点可见性、原子 mkdir 与排他新建、同目录替换、文件及目录 fsync。网络盘、共享运行根或持久化假设不成立时不部署。优先另行核准站点已有的节点本地 HOME。若只能使用其他本地盘，先另提固定根路径设计，重审安装器、启动入口、运行时及包身份并重新验证。禁止临时改 HOME 或用链接绕过。

### 分步授权及执行前提

维护者在 P02-Q5 分别限定了归档安装和脱离会话运行的权限。B 的小文件写入许可不适用于部署或作业。C 的安装许可不包含握手或执行。

各次实际 CPU 作业须独立核实执行权限，限原普通账户、指定入口、一个短时脱离会话的 CPU 进程和原总计 2 MiB。以 A 的私有绝对路径、UID、端点和解释器摘要为准。Slurm 等调度器负责给作业排队、分配资源和安排启动。必须经调度器提交、直接运行政策不明或禁止脱离会话时停止。D 的单次存活证据不能推断一般登出清理政策。核查和清理各自另批。

沿用唯一控制端及负责人，继续协调独占时段，排除其他控制端或节点并行写入。B、C 已登记的对象仅在原身份匹配并获准时使用。相同 UID、权限、文件名或摘要不能证明所有权。遇到竞态、身份变化、其他遗留物或不确定性时保留现场，不复用、不覆盖、不清理。

## B · 仅独占创建测试目录和脚本，已完成

维护者在 P02-Q4 中将 B 与部署及后台执行分开。操作者确认对本次共用账户 HOME 写入有权，指定目录获准，其他使用者及控制端在操作期间不会使用或并发改动该位置，原 2 MiB 总预算适用，没有已知站点禁令。操作者知悉 HOME 可能跨节点共享，确认这两个对象无归属冲突。B 无需先实测登出存活或确认脱离会话政策。未独立核实非交互登录初始化的风险依然存在。

A 在 2026-12-17 UTC 07:52 观察到两个目录及脚本缺失。B 在 UTC 08:08 经同一外部覆盖网、原账户、原端点和严格验钥，用单独批准的额外一次 SSH 在原位置创建并核验下列对象。连接 5 秒、客户端 20 秒，无重试。未执行脚本，未创建 Runner 根。

解释器限定为 A 验证的真实系统 ELF 路径和摘要。程序由操作者核准，位置为该账户 `$HOME/labmoor-qualification/smoke.py`，cwd 为其父目录。以下 UTF-8、LF、末行有换行，SHA-256 为 `fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062`。

```text
import sys, time
print("started", sys.argv[1], flush=True)
time.sleep(45)
print("finished", sys.argv[1], file=sys.stderr, flush=True)
```

[固定工具](create_smoke.py)仅在同一条连接内进行下列操作，见[精确字节和实际结果](p10-file.md)。

1. 按 A 的本机私有记录复核 UID、boot、HOME 规范路径、设备与权限、系统解释器路径与摘要，确认两个目标目录仍不存在。不得跟随链接。发现变化或无法确认原存储及目录归属即停。
2. 仅独占创建 `$HOME/labmoor-qualification`（0700）。在核实身份的目录描述符下，用 O_CREAT、O_EXCL、O_NOFOLLOW 以 0600 新建 `smoke.py`。只写上方 134 字节，计入原 2 MiB 总额。同步文件、目录及 HOME。
3. 只读复核目录和文件身份、类型、属主、模式、文件单一硬链接、长度及 SHA-256，记录本次独占创建清单。响应限一行含 LF 至多 8192 字节的 ASCII JSON。已有对象、部分写入、摘要差异或确认丢失均保留现场，不覆盖、不自动清理、不补试。安装、握手、执行、取消和清理均不在 B 内。

### D–F 的程序参数，须另批

文件或解释器不符即停。程序实际命令向量为 `["<A 核准的系统解释器>","-I","-S","-B","-u","<已核准的绝对入口>",例次]`。声明的 argv 只含一个例次字符串，依次为 disconnect、lost-ack、cancel。声明 env 仅 OMP_NUM_THREADS="1"，固定环境见[操作契约](../../16-existing-run.md)。每次 90 秒上限，TERM 后 3 秒允许升级 KILL，stdout、stderr 各 4096 字节。无 GPU、环境激活、依赖下载、数据集、模型、sudo 或其他写入。每次批准单独的五分钟计划，串行执行。

## C · 首次安装及单独握手均已完成

维护者接受[首次安装证据](p10-install.md)。安装时只用[首次安装工具](first_install.py)排他创建 `$HOME/.labmoor-runner-v1`（0700）和一个按包摘要命名的 .pyz（0600），同步并原样回读 34612 字节。B 目录和脚本复核未变。未在安装时运行归档。禁止重装。

[Q6 实机记录](p10-handshake.md)包含操作者确认、实际请求和响应核验、计时及本机审计。生产握手仅一次，已确认 p02.1、归档 SHA-256、原 UID 和 boot。单独 inspect 的额度已用完，不追加预检或握手。

## D · 一次授权已用完，未通过

操作者单独确认本次直接运行合法、无需调度器、节点本地存储和 2 MiB 预算适用、原控制端独占、已协调其他使用者并接受共享 UID 和登录初始化风险。原 p10 的 disconnect 计划仅 apply 一次，原控制端关闭发起进程和连接后，作业完成，退出 0。两次独立确认的 reconcile 均为 FRESH / SUCCEEDED / NONE，两流各读一次，字节完全匹配。

[逐次记录与缺口](p10-disconnect.md)说明本地辅助脚本在第一次校对前出错，未能在 45 秒内取得 FRESH / RUNNING / NONE 和当时的进程存活证据。不得复用旧计划、重投或追加连接。

## E · 已通过，单次授权已用完

维护者接受 D 的正面证据，允许用独立试验 E 补齐运行中恢复要求。原 p10 的 lost-ack 仅提交一次，真实 SSH 已成功返回 submit 答复。[一次性本机适配器](lost_ack.py)在交回生产控制器前丢弃该答复，注入 SSH_TIMEOUT。原计划重复 apply 只读旧 Run，零 SSH。新控制进程先后取得 FRESH / RUNNING / NONE 和 FRESH / SUCCEEDED / NONE，原 Attempt 只有一次启动，退出 0，两流逐字节匹配。

[D](p10-disconnect.md) 和 [E](p10-lost-ack.md) 合并满足运行中恢复要求。D 历史结论不变。不得复做 D、E，确认丢失的实测范围限上面的注入模型。

## F · 独立取消试验申请草案，尚未授权

拟申请原控制端、原 p10 共用普通账户、原端点与严格验钥、原 external-overlay、原 p02.1、A 的解释器与 B 的原 134 字节脚本。例次仅为 `cancel`。沿用 45 秒 CPU、90 秒期限、3 秒 TERM 宽限、直接子进程升级策略、每流 4096 字节、OMP_NUM_THREADS=1 和空 CUDA_VISIBLE_DEVICES。限一个新 Run、一个 Attempt、一个监督者和一个直接子进程。须重新核实直接执行和取消权限、调度政策、节点本地存储、含 D/E 在内的 2 MiB 总额度、原控制端独占和共享账户风险。

须先离线演练完整交接和计时，再另批五分钟计划及各项生产交互。只在新鲜的运行证据、原 boot、同一提交和两个进程身份均匹配时单独批准一次取消。监督者只能对自己尚未回收的直接子进程发信号。无法确认身份或已终止时禁止发送。不得追加提交、轮询、人工发信号或清理。尚未生成 F 计划。

| 另批步骤 | 动作、最大 SSH 尝试数和验证 |
|---|---|
| 独立取消 | 另批 1 次 submit。reconcile 验证正在运行后再独立批准 cancel。再次 reconcile 并检查事件与两流。只允许该 Attempt 监督者核验直接子进程，核对已发送信号和 wait 结果。自然退出或身份不明不算取消通过。6 个网络动作至多 12 次 SSH |
| 收尾 | 先审批只读残留和终态核验 1 次，再凭精确清单另批清理与核对 1 次。仅限本次独占创建、身份未变且已确认终止的运行记录、输出、包及空根。已有测试文件、其他版本、账户配置和外部路径保持不变。没有通用清理 CLI |

整套方案上限为 38 次 SSH（A 1、B 1、C 1+1、D 10、E 10、F 12、收尾 1+1）。A、B、C 安装和独立握手各用一次，D 和 E 各用 10 次，累计 **24/38**，余下 14 次仅为规划上限。整套最多 3 次提交、1 次取消，已提交 2 次、取消 0 次。每次连接限 5 秒、客户端总等待 20 秒，不加试。各项均须独立授权。授权超时、身份变化、路径或网络变化、磁盘异常、额外进程、输出异常和退出证据缺失时立即停止变更。仅在批准预算内校对原 Attempt，否则保留现场并申请单独只读核查。禁止重启共享主机和清理不明对象。保存脱敏 UTC 时间线、版本、提交与包摘要、审批范围、回执事件摘要、输出核对、失败及残留。没有这些证据不得冻结协议。

### 计时和人工操作

45 秒从程序实际开始计。F 需要收到提交结果、确认 reconcile、发起两次 SSH、审阅 RUNNING、另行确认取消并再发两次 SSH。单次等待上限 20 秒，四次上限合计已超过 45 秒，无法保证赶上。先在本地演练阅读和确认耗时，不预填确认语。若不能稳定留出余量，暂缓 F。可另批仅 F 改用同目录独立的 smoke-cancel.py，唯一改动为 time.sleep(70)，134 字节，摘要 `7be3ac3e3685bac85db7fab9012991436eb0ca1044cfe4b5e96a10339c0c009b`。仍须单独确认文件来源、计划和时间预算，不延长 90 秒期限，70 秒仍不能保证成功。原文件、连接额度和其他例次均不变。若时间不足或已退出，如实记录，禁止追加提交。

以下按原有 Windows 交互式 PowerShell 和已核验 wheel 准备。**现阶段不要执行网络命令。** 各段分步使用，不能整段自动执行。沿用私有库存根变量 $store，$job 指向对应例次经审批的仓库外声明。仅需声明中原 host ID 和已核实 UID，不重填 SSH 连接资料。保留本人终端的 stdin 和 stderr，不重定向确认。先逐项核对安装模块及摘要。

```powershell
$lm = (Resolve-Path '.\.venv\p02-wheel\Scripts\labmoor.exe').Path
& $lm runner bundle --json
```

Q6 的单独握手已完成，不再调用 runner inspect。

仅在 F 获批后生成对应计划。下列命令不得用于已执行的 D 或 E。私下记录完整 Run 和 Attempt，任意不确定结果只校对原尝试，不用新计划替代。

```powershell
$preview = & $lm --home $store plan $job --json | ConvertFrom-Json
$preview.plan | ConvertTo-Json -Depth 8
$planId = $preview.plan.plan_id
$digest = $preview.plan_digest
```

```powershell
& $lm --home $store apply $planId --confirm $digest --json
```

提交客户端退出后关闭发起端。新终端使用原 $lm 和 $store，离线按计划定位并核对本次 Run，将其完整 UUID 作为 $run。只在批准额度内执行两次 reconcile，每次为新进程。第一次必须确认 FRESH、RUNNING、control=NONE 后才另批一次 cancel。第二次 reconcile 核对信号与实际退出。禁止轮询补试。

```powershell
& $lm --home $store runs list --json
& $lm --home $store status $run --json
& $lm --home $store reconcile $run --json
```

```powershell
& $lm --home $store cancel $run --json
```

第二次校对后离线查看前缀，再按批准各读一次双流。Base64 只在私下按字节比对。F 核实 cancel_requested、signal_requested、signal_sent、exited，负信号值一致且终态 CANCELLED。请求确认、进程消失或普通退出均不能替代。

```powershell
& $lm --home $store receipt $run --json
& $lm --home $store events $run --json
& $lm --home $store logs $run --stream stdout --offset 0 --limit 4096 --json
& $lm --home $store logs $run --stream stderr --offset 0 --limit 4096 --json
```

### 最终残留核查

先离线保存原始授权、三组提交绑定、回执事件前缀、输出核对结果及终态证据。再另批一次只读核查，仅限已记录的根、包、三个精确 Attempt 目录、receipt.json、stdout、stderr、cancel 和本次独占创建的对象。核对属主、模式、无链接、内容身份、终态与已记录的进程身份是否仍活跃。遇未知对象、异常临时文件、缺失终态或归属不明，保留现场。不得按名称终止、重启或删除预存文件。仅据核查得到的逐项清单单独审批至多一次清理及同连接复核，未获批不删除。
