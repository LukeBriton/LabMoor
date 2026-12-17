# P02 · p10 分步授权

[P02 限定验收已完成](acceptance.md)。**SSH 38/38，提交 3/3，显式取消 1/1，全部授权已用完。** [A](p10-preflight.md)、[B](p10-file.md)、[C](p10-install.md)、[Q6](p10-handshake.md) 各用 1 次 SSH，[D](p10-disconnect.md) 和 [E](p10-lost-ack.md) 各 10 次，[F](p10-cancel.md) 12 次，[G1](p10-residual.md) 和 G2 各 1 次。D 保留未通过结论，D、E 合并满足运行中恢复要求。保留 [96709ba 的格式失败](hosted-96709ba.md)和 [839083e 的四项托管复验](hosted-839083e.md)。

维护者确认 p9、p10、p11 的 SSH 账户各有多人使用。只有 p10 完成了本次 [cooperative-shared-uid 实测](../../adr/0012-existing-run.md)。操作者已确认 p10 本次 Runner 位置使用适用的节点本地存储。不据此推断其他路径或其他主机的 UID、HOME 或后端。维护者经验是通常无需调度器，小量 HOME 测试可行，2 MiB 预算可接受。此前有程序在断线后继续，也有程序在关闭 VS Code 窗口时结束。以上不证明站点政策、配额或退出时的行为。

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

### D–F 的实际程序参数，授权已用完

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

## F · 已通过，单次授权已用完

维护者接受 E 在本机丢弃成功响应这一模型下的证据，D 的历史结论不变。F 沿用 B 的原始脚本及 45 秒睡眠，未创建延长版。新 Run 只提交一次。独立校对确认监督者和直接子进程存活后，操作者另行确认一次取消。标记答复仍为 RUNNING。监督者核验后发出 SIGTERM，终态回执记录等待结果 -15，执行 CANCELLED，控制 CANCEL_REQUESTED。见 [F 实机记录、计时和边界](p10-cancel.md)。

截至 F，累计 **36/38 次 SSH**，共 3 次实际提交、1 次取消。最后两次分别用于独立批准的 G1 核查和 G2 清理。

## G1 · 原只读申请与执行边界（授权已用完）

以下为 G1 执行前固定的范围。[实际批准、响应和清理申请](p10-residual.md)已归档。申请限原控制端对原 p10 共用普通账户做 **1 次 SSH**。沿用原私有库存、原凭据引用、原 external-overlay、严格验钥的系统 OpenSSH 和原 A 系统 Python 3.12.3。连接 5 秒，客户端总计 20 秒，ConnectionAttempts=1。禁止代理、转发、复用、信任更新、重试及其他主机。此次申请只包含下列固定工具、输入与同连接核验，不执行 Runner、测试程序、取消或删除。

| 材料 | 精确边界 |
|---|---|
| [只读工具](residual.py) | 原始 ASCII，LF 含末行，**7913 字节**，SHA-256 为 `388c4b4f2cf254f613c7e2351c3f74dee7b47e376d104cb7764abaa380486730` |
| 固定命令 | `exec /usr/bin/python3.12 -I -S -B -c ` 拼接完整工具原文的 shlex.quote。**7952 字节**，SHA-256 为 `077a76cf886b4c49bc43657678591d161838445b2e388ea96419aa075763930b`。作为单个远程命令参数，shell=False，不插值任何私有值 |
| stdin | 原控制端已排他保存 **696 字节**及 SHA-256。紧凑 ASCII JSON，键排序，末尾一个 LF。无命令、脚本原文、私钥或审批令牌。上限 1024 字节，多读 1 字节拒绝越界 |
| 响应 | 仅接受 SSH 退出 0、规范单行 JSON 含 LF 至多 8192 字节、ok=true 且 stage=complete。生产 bounded 的 stdout 和 stderr 硬上限分别为 65536 和 8192 字节。原始结果只留本机私有目录 |

固定输入按 [private.encode](../../../src/labmoor/private.py) 编码，各摘要为规范字节的 SHA-256 小写十六进制。三个字段及顺序约定如下。

- `account` 绑定 A 的 UID、boot、规范 HOME、设备、权限位、系统 Python 版本和解释器路径组成的数组。
- `created` 依次为 B 目录、B 脚本、C 根、C 归档的四个身份摘要。每项绑定设备、inode、UID、含类型模式。
- `attempts` 按 D、E、F 排列。每项仅含准确的 Attempt UUID 和原台账中 submission 与完整 events 组成对象的摘要。实值及输入摘要只在控制端。连接前须重查所有私有绑定、操作者、协调窗口、本站许可、路由和工作区字节，逐字节对照已保存输入。任何差异即停。

### 查看范围与失败处理

1. 仅核对 HOME 自身、当前 UID、boot、解释器标识及下表中的对象。禁止列 HOME。目录下逐项核对固定名称白名单。遇首个额外项仅记名称摘要并停止，不打开或遍历它。预期项缺失、类型或权限不符、换盘、链接、文件多硬链接、对象变动等均停止。目录 0700、文件 0600，同原设备与 UID。只读、不跟随链接、禁用 atime 更新，持有描述符并在结束前复核文件和路径身份。
2. 限脚本 134 字节、原包 34612 字节、每份 receipt.json 65536 字节、每流 4096 字节、F 的空 cancel 标记。按上限加一读取。核对 B、C 的内容摘要和三份完整提交及事件绑定，原终态退出值依次为 0、0、-15。claim 仅检查摘要格式，未独立获知其原值。报告每项设备、inode、UID、模式、链接数、大小、ctime_ns、mtime_ns 及各文件的完整 SHA-256。双流按原例次和末尾 LF 逐字节核对。
3. 仅在回执绑定匹配后，按其中六个准确的监督者及直接子进程 PID 核对原 boot、UID 和启动计数。每项仅查对应 procfs 目录属主和 stat，最多 4096 字节加 1。只返回 absent、different 或 present，不导出进程参数，不查其他 PID。原身份仍存在即停止，PID 被复用或状态不明须单独复核，禁止发信号。
4. 结果只证明本次观察。任一异常、未核实归属、额外文件或残缺报告均保留现场。未授权追加连接。真实核查后须离线对照三组台账、原对象身份和下表完整清单，再决定能否申请清理。

### G1 前的清理候选清单（历史）

已在原控制端保存逐个精确相对路径和期望绑定。下表用例次代替私有 UUID。每个例次都指向原 Runner 根下唯一已登记目录。不得用通配符、递归删除、名称猜测或同 UID 代替归属核验。

| 位置 | 唯一允许纳入复核的候选 | 数量 |
|---|---|---:|
| B | `labmoor-qualification` 及其中的 `smoke.py` | 2 |
| C | `.labmoor-runner-v1` 及其中以原包 SHA-256 命名的唯一 .pyz | 2 |
| D · disconnect | 本次目录、receipt.json、stdout、stderr | 4 |
| E · lost-ack | 本次目录、receipt.json、stdout、stderr | 4 |
| F · cancel | 本次目录、receipt.json、stdout、stderr、空 cancel 标记 | 5 |

共 **5 个目录、12 个文件**。G1 前仅有 B、C 原设备与 inode。维护者接受 [G1 的完整实测](p10-residual.md)，G2 批准绑定其实际报告、精确名称及内容摘要。

## G2 最终清理及同连接核验

**通过。** 操作者本轮独立确认有权删除这 17 项，全部属于本次试验，其他使用者及控制端均未接用。原节点本地存储、原控制端唯一写入和协作窗口仍有效。操作者接受共享 UID 和非交互登录初始化未核实的风险，明确批准[原私有清单及命令](p10-residual.md#清理申请)。维护者限定一次尝试，禁止追加连接。

- 分派前在原 Windows 控制端核对私有 review.json 的 SHA-256（`9f3e34c19d80b3527e8edf3b111c8e91330094ada3be0afff22b0406c7b8490c`）。[检查器](residual.py) 7913 B 和[清理工具](cleanup.py) 7698 B 与 Git 和批准副本逐字节相同。从原 A–F、台账、G1 请求和实收响应复核 17 条相对名称及身份。3789 B 的 inventory.json、4745 B 的 stdin.json 均与批准摘要及重算字节一致。按原输入摘要重建命令，与批准的 16033 B 命令逐字节一致，SHA-256 为 `b047aa71c394b034622cfcb85c73cb9e4ddde4acef0c0015fc9765e93409b546`。
- 静态重导入唯一 p10 库存，复核原普通账户、端点、凭据引用和文件身份、三条端点公钥、完整信任绑定、隔离状态和本机操作者。GetBestInterfaceEx 与活动路由表均指向现有 external-overlay 非默认直达路径。系统 OpenSSH 严格验钥，禁用代理、转发、信任更新和复用。ConnectTimeout=5，ConnectionAttempts=1，零重试。原控制端排他记录分派，仅本次调用使用 `transport.bounded(argv, payload, timeout=20, request_limit=4745)`。
- 2026-12-17 **18:36:57.530–18:36:58.217 UTC**，单调时长 **686.469 ms**。审计记录 1 次启动，退出 0，stderr 0 B。stdout 为一行规范 ASCII JSON，含 LF 共 **703 B**，上限 8192 B，SHA-256 为 `7cb70a3492c22e229c347b06bf0e439325a62629fe7d0de22b99cc174f5e2636`。原始响应、分派、传输和核验记录均在控制端排他保存、同步和回读。
- 固定命令在同一连接内用系统 Python 3.12.3 复查 G1 全报告，匹配原账户、boot、设备、目录成员、17 份元数据和 12 个文件摘要。持有不跟随链接的描述符，从三份回执复查六个原进程均为 absent。每步变更前核对剩余对象和成员，逐文件 unlink、逐空目录 rmdir，同步父目录。没有进程控制操作。协作约定仍是最后一次身份检查与删除之间的保护条件，同 UID 下存在名称替换竞态。

| 实际先后 | 已完成的逐项删除 | 记录数 | 同连接最终观察 |
|---|---|---:|---|
| F | 空 cancel 标记、stderr、stdout、receipt.json、空 Attempt 目录 | 5 | 5 absent |
| E | stderr、stdout、receipt.json、空 Attempt 目录 | 4 | 4 absent |
| D | stderr、stdout、receipt.json、空 Attempt 目录 | 4 | 4 absent |
| C | p02.1 归档、空 Runner 根 | 2 | 2 absent |
| B | smoke.py、空试验目录 | 2 | 2 absent |

本机逐字节验证规范响应及精确字段，`ok=true`、`stage=complete`。17 条删除记录顺序完全匹配，无重复、遗漏或额外项。17 个相对路径最终均为 absent，父目录缺失时下级路径随之缺失。远端试验材料已移除，原控制端保留历史证据。此工具仅用于本次限定清理。
