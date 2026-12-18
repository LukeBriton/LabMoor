# P03 独立资格计划

[候选与本地结果](q1.md) · [Q2 失败及 Q3 修正](q3.md) · [Q4 托管复验](q4.md) · [生产命令契约](../../17-snapshot-run.md) · [P02 已关闭](../P02/acceptance.md)

**现场资格验证与收尾已完成，等待[维护者限定验收](acceptance.md)。** [第 32 次 SSH](closeout.md)同次确认 33 项均缺位，32/32 次许可已用完。下文保留各阶段批准范围和原始判据，不得据此重复操作。

维护者已接受 [Q5 只读预检](q5.md)和 [Q6 排他安装](q6.md)，进入 Q7+ 时累计 2/32 次 SSH，当时已安装的 p03.1 后随试验对象移除。P02 的 38 次独立记账，原试验对象已清理。

**[两批现场验证](field-matrix.md)已完成。** 批次 I 使用 9 次 SSH，批次 II 使用 19 次，累计 30/32。最后的只读清点与限定清理分别单独获批，各用 1 次。

## Q7+ 合并授权与停止条件

基线为已推送的 `6ccbe2e054c2d97450918c1f55bcfd097470cd2c`。维护者将下列两批操作合并为一次有条件授权。原操作者已确认本次站点和共享账户允许执行 Runner、上传所列三份文件、脱离会话运行两个单进程 CPU 试验及取回限定结果。协作窗口覆盖两批，其他使用者不干预，原控制端是唯一写者，节点本地存储、配额、文件系统和非交互登录初始化符合方案。操作者接受同 UID 风险，亲自完成各次生产 CLI 确认及正常关机。

| 批次 | 内部通行条件 | 本批上限 | 正常累计 |
|---|---|---:|---:|
| I | Q7 检查通过后才预览 A。逐项核准后一次提交，运行中校对取得 RUNNING 与输入证明，再同步非空 stdout 前缀并交接 | 1 + 3 + 2 + 3 = 9 | 11/32 |
| II | 实际关机后在原机复核授权、身份、路由与私有交接。离线找回 A，校对、增量同步、取产物均通过后才可恢复项目并审批 B。B 自然结束后校对、同步和取产物 | 2 + 3 + 3 + 3 + 2 + 3 + 3 = 19 | 30/32 |

表中为上限与预期。实际按 SSH 进程启动逐次记账，任何一步未通过即停。保留每个操作的真实终端审批，不代输、模拟或修改确认。通过后在本批内继续，无需逐项会话授权。身份、回执、完整性、时间、限额或权限发生变化，提交有歧义，或有其他实质偏差，均保留证据并停止。不得重试、补投、改路、换节点、重装、取消、探查 GPU 或清理。最终只读清点与按实测清单清理各预留一次，均不在本批授权内。

Q7、A 启动与首批日志、关机恢复、B 与隔离、需求矩阵分别留证。原始双流、身份、审批和操作记录保存在私有盘。A 就绪后优先完成关机交接，详细报告与提交留到恢复后。ADR-0013 仍为资格候选，协议 v2 未冻结。

## 托管 CI

[Q2 运行 50242443669](https://github.com/LukeBriton/LabMoor/actions/runs/50242443669)失败。维护者接受 Q3 测试修正后，另批一次现有[手动四格矩阵](../../../.github/workflows/ci.yml)。[Q4 运行 50248774394](https://github.com/LukeBriton/LabMoor/actions/runs/50248774394)在已推送的 `851b08eae546a8da73e5df45053b2e14453847f2` 全部通过。两次授权均已用完。保留[逐格 checkout、环境、用例和工具证据](q4.md)。托管复验不覆盖现场身份、节点政策或关机恢复。

## Q5 只读预检 · 已完成

以下为[已执行的预检](q5.md)范围。操作者当次确认了站点、共享账户协作、单写者、节点本地存储和非交互登录初始化条件。原 Windows 控制端经已建立的 external-overlay 对原 p10 共享普通账户完成一次只读 SSH。许可已用完，不得重复。

1. 原操作者私下确认站点许可、协作时段、单一控制端和非交互 shell 初始化行为。重新比对原登记的唯一 p10 主机、地址、端口、账户、原 profile、系统客户端、凭据引用及文件标识、完整信任文件摘要和原端点主机密钥。不得读取私钥内容。复核原库存和隔离的 P03 库存中的两类身份隔离。当前状态未知、信任变化、路径需启动或账户未协调均停止。原 P02 台账不用于试验或迁移。
2. 只使用 [transport.client_args(host)](../../../src/labmoor/transport.py) 的直接端点形式，系统 OpenSSH `-F none -T`、StrictHostKeyChecking=yes、UpdateHostKeys=no、BatchMode、IdentitiesOnly=yes，禁止转发、复用、代理、自动换路和交互认证。argv 末尾单独追加下面唯一命令，shell=False，stdin **0 B** 后关闭。ConnectionAttempts=1，连接 5 秒、单次进程 20 秒，无重试。255 按原规则隔离。
3. [preflight.py](preflight.py) 固定 ASCII 含末尾 LF，5570 B，SHA-256 `6f3543ac486ecf87567b298c3bb7abb62e3043a5feda534a0035a1527af88dcf`。命令取固定前缀 `exec /usr/bin/python3 -I -S -B -c ` 加完整原文的 shlex.quote，不代入现场变量。命令 5606 B，SHA-256 `1d412e5d2abec82e9bd63036c3921923be446cf1a821ae8fd16b5f3288ccaa2f`。执行前用[命令向量](../../../tests/test_snapshot_install.py)逐字节验证。唯一结果为退出 0、单行规范 ASCII JSON 含 LF 不超过 8192 B。传输层 stdout/stderr 硬上限为 65536/8192 B。错误、噪声、解析失败或任何歧义即停。输出仅存私有盘，不回显主机身份。
4. 核对同一非 root UID、规范 HOME 及属主权限、空间和读写标志、架构、UTC 与控制端时间偏差、boot、探针自身 procfs 启动计数及父进程、选择器、setsid、pipe、waitpid、fsync、replace、link、O_NOFOLLOW。只核对系统 Python ≥3.11 的规范路径、版本、/proc/self/exe 一致性及系统 ELF 的摘要、权限和大小，限 128 MiB。只 lstat 固定 `$HOME/.labmoor-runner-v1` 判断缺位，存在即停，不枚举目录或检查旧试验文件。禁止查 GPU、其他进程或凭据。无文件创建、锁、Runner 或项目执行。
5. 只取本进程 fdinfo 前 4096 B 的 mnt_id，按设备号及 ID 在自身 mountinfo 中查 HOME 文件系统类型，限 1 MiB 加越界检测。ext4、xfs、btrfs 仅为候选。网络盘、overlay、FUSE、未知或共享情况不明均暂停。须由操作者独立确认节点本地盘、其他节点不可写、配额、排他 mkdir、同盘硬链接及替换、文件和目录 fsync、可信父目录和脱离会话的站点政策。只读 API 检查不能证明持久性。预检后停止，提交脱敏结果供单独部署决策。

## Q6 首次排他安装 · 已完成

原操作者单独确认了本次站点写入许可、共享账户协作窗口、单写者、非交互登录初始化、节点本地存储和配额，接受同 UID 无隔离及中断留残风险。原控制端经原 external-overlay 对原 p10 账户发起一次 SSH，发送下表固定安装命令及 57525 B 输入。已排他创建缺位根与归档，同次同步并读回。按启动计次，许可已用完。未重试、握手、执行归档或清理。以下保留[已核验的材料与判据](q6.md)，不得重复安装。

本次授权绑定 [Q5 私有复核清单](q5.md) `review.json` 的 SHA-256 `b2abdfa8e9e9b085515d8333346884e8921689cefc2ea2706a48034f6db6e099`。仅使用原控制端保存的 Q5 预检原始响应。发起前已独立复算清单、双流、预检绑定和完整输入摘要，核对原操作者、库存、凭据文件标识、信任绑定、隔离状态和活动路由。沿用上节严格客户端策略、超时和双流上限，核实 stderr 为空。原始身份与输入摘要仅保存在私有目录。

[首次安装工具](first_install.py)从 [P02 排他安装](../P02/first_install.py)收窄而来。只创建 0700 的缺位根和该根下按摘要命名的 0600 单链接归档。安装禁止复用已有根、覆盖、自动删除、启动归档或追加部署。

| 材料 | 字节 | SHA-256 |
|---|---:|---|
| first_install.py 原始 ASCII 含末行 LF | 6408 | `f0f6133667ddb7c692f17d8d857d0d848238b06ce22f0c38b531008b29fc3ace` |
| 按预检相同前缀与 shlex.quote 组成的安装命令 | 6444 | `e21e901b1bc6970f8b25a82c35be1d8577b9c55617d551456fccab218a22354e` |
| 新 p03.1 归档 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |
| 后续独立 RPC 固定命令 | 781 | `d8ab0502b87a916ac9ee572223529a7a6de035b3cd995e63e05c2e6314a12538` |

stdin 恰为 57525 B。先按[绑定函数](../../../tests/test_snapshot_install.py)对预检的 uid、boot、home、HOME 设备号、inode、权限、系统 Python 版本和路径、解释器摘要、设备号、inode、大小、权限组成的有序数组做规范 JSON 编码，取 SHA-256 的 64 个小写 ASCII 十六进制字符。之后直接接归档原始字节，不加 LF。先验全长、包摘要及现场身份，再通过目录描述符、O_NOFOLLOW 和排他创建写入。文件、根和 HOME 均同步，独立重开读回，复核设备、inode、权限、链接数、内容与解释器。只接受退出 0、stderr 为空且一行至多 8192 B 的规范成功报告，ok=true、stage=complete、创建两项、同步三项、input_bytes=57525、written=read_bytes=57461、links=1，逐项匹配身份及摘要。部分写入或确认丢失均留痕，禁止盲重试。握手、试验 A 和 B 均另批。

## 批次 I · Q7 一次 Runner 检查与协议 v2 握手

当次条件有效且离线准备完成后，按以下顺序进入现场。Q7 单独记录，成功后继续同批 A 计划。

1. 先在原 Windows 控制端建立独立的 P03 私有库存和空试验台账，仅使用原 p10 登记与凭据引用，不复制私钥、不迁移或写入 P02 台账。复算 [Q6 私有清单](q6.md) `review.json` 的 SHA-256 `e2b60b21cd17216ac4c049ec975e11a47b84c9c3e1976d9cbaf6d78369d3d67c` 及所绑定的 Q5 和 Q6 记录。对照两份库存核实操作者、端点、账户、profile、系统客户端、凭据文件标识、完整信任文件与固定主机密钥、两类隔离标志、p03.1 绑定及原有直达覆盖网路由。条件不明或发生变化则不连接。
2. 在私有终端仅运行 `labmoor --home $store runner inspect --snapshot --host p10 --json`。由操作者核实提示并键入 `INSPECT p10`，允许在新台账记录 hello 审计。沿用严格 SSH 策略和 5/20 秒限制。只允许一次 SSH 启动，使用上表 781 B 的 [RPC 命令](../../../src/labmoor/execution/bundle.py)校验并首次启动 p03.1。stdin 仅一帧 [v2 hello](../../../src/labmoor/snapshot/wire.py)，schema 1、新 UUIDv4、空对象载荷、规范 JSON 含 LF 共 127 B，随即关闭。
3. 独立留存 SSH 双流及退出状态，区分本地交互提示。上限 stdout 65536 B、stderr 8192 B。要求退出 0、SSH stderr 为空、唯一规范响应帧、对应请求 ID 与操作、协议 2、schema 1、error=null。核对 CLI 成功、版本 p03.1、归档摘要及与 Q5、Q6 一致的 UID 和 boot。握手不返回 HOME、解释器或对象 inode，不能据此证明这些标识未变。异常、超限、身份变化或不确定即停，255 按原规则隔离。任何结果均不重试、不追加探测、不部署、不上传项目、不提交、不清理。

## 项目、命令与关机交接

在 Q7 前离线准备独立库存、空试验台账及独立普通 Git 项目，保持原 P02 记录和备份不变。main.py 和 helper.py 已在索引，令 helper.py 有实际未提交编辑，message.txt 显式未跟踪。磁盘内容逐字节匹配[三文件样例](../../../examples/snapshot-project/main.py)。合计 532 B，LF 版本 snapshot 为 `e51e41326cfa9c0500aba9f4979f6a12a0558ca7196dde63a448b81ca1bab4be`。按[样例声明](../../../examples/snapshot.toml)把项目绝对路径、实际 p10、UID、HOME 和系统 Python 真实路径与摘要填入仓库外两份 TOML。A 为 argv=["420"]、seconds=540，B 为 argv=["10"]、seconds=30。两者均为单个 CPU 直接子进程，OMP_NUM_THREADS=1，output_bytes=16384 每流，grace_seconds=2，escalate=false。只允许 `out/report.txt`，count=1，单项与总量各 4096 B。无 GPU 和环境构建。

下面使用私有路径变量 `$store`、`$jobA` 和 `$jobB`。前述 inspect 仅一次，不在此重复。逐项审批，每步检查退出值和 ok。示例逐行使用，遇到错误即停。预览应显示 3 次连接和上述快照，核对解释器、入口、参数、环境、排除项与五分钟有效期。取预览顶层 `plan_digest`，重算计划摘要并与 SQLite 原文核对，按计划 ID 唯一查找 Run。避免重现 [P02 Gate D](../P02/p10-disconnect.md) 的解析失败。提交时仅有 accepted 的完整回执可证明已受理，须靠运行中校对确认启动，禁止补投。

```powershell
$p = labmoor --home $store plan --snapshot $jobA --json | ConvertFrom-Json
$p.plan | ConvertTo-Json -Depth 12
$a = labmoor --home $store apply $p.plan.plan_id --confirm $p.plan_digest --json | ConvertFrom-Json
$run = $a.run.run_id
labmoor --home $store reconcile $run --json
labmoor --home $store sync $run --blocks 1 --json
```

- A 启动后留足初始化时间，再做一次运行中校对。必须确认 RUNNING、verified 的快照及解释器身份和非空 stdout 前缀，预期 logs_synced=false。首批长度取决于时机。然后只改试验项目的 helper.py 与 message.txt，保留原字节供 B 恢复。
- 在仓库外的私有交接记录中保留控制器安装位置、原操作者、库存绝对路径、Run、Attempt、计划及提交摘要、boot、UTC、已消费许可和首批游标。不要存钥匙、令牌或可执行恢复脚本。关闭 IDE 和 CLI 的结果单独记录。
- **批次 I 到实际关机边界停止**。交接记录同步、回读并核实后，由操作者保存无关工作、检查其他会话和长任务，在 A 自然运行窗口内通过正常系统界面关机，约八分钟后再开机。不自动或强制关机。保留关机前状态和操作系统关机、启动事件。仅重启 IDE 或 CLI 不满足要求。关机条件不成立时记录限制，禁止重做 A。
- 重新登录同一机器、同一操作者，恢复原安装和 `$store`，先离线列出 Run，根据交接记录核对唯一 A。下例第一次重连时该独立库存只有 A，若不唯一则暂停按记录核验。确认原有网络路径由操作者准备好。不得重做 apply。

```powershell
$list = labmoor --home $store runs list --json | ConvertFrom-Json
$list.runs | ConvertTo-Json -Depth 8
$run = $list.runs[0].run_id
labmoor --home $store status $run --json
labmoor --home $store reconcile $run --json
labmoor --home $store sync $run --blocks 1 --json
labmoor --home $store artifacts $run --json
labmoor --home $store summary $run --json
```

B 开始前由操作者在独立试验项目恢复 A 预览时的文件，改用 `$jobB` 重新 plan，确认同一 snapshot、不同 Run 和 Attempt 后单独审批 apply。等自然退出后，对 B 的 run_id 各做一次 reconcile、sync --blocks 1、artifacts 和离线 summary。核对两份 work、out、源码和结果路径独立，A 仍完好。对照 P02 历史记录。两次均须正好各一次 accepted、supervisor、started、exited，SUCCEEDED、退出 0、无输出错误或截断、logs_synced=true 和产物 VERIFIED。预期输出由原始 message.txt 的“实验一”及 LF 计算，stdout 每行以前导十进制序号和单个空格开始。

| 原始字节 | 长度 | SHA-256 |
|---|---:|---|
| A stdout，序号 0–419 | 5770 | `458b11289b174240f3900e7eb62993b563fbbd77d477b54bf74e141476948bac` |
| B stdout，序号 0–9 | 120 | `f74d789af728f4dfa314ce5b24590dba53ac218a6f2dc60227fe5acb8e4ed68a` |
| 各自 stderr，finished 加 LF | 9 | `161069badc0cc23058b13d7c068e45205f4333aa15fd78db9d68f5c9f1ae8983` |
| 各自 report.txt | 10 | `9939bd0daf58fb08f1b34196aaa3e6d1a35f24d6264756276c1e48189d4563a6` |

## 重新计算的拟议上限

| 每步独立复核 | SSH 次数上限 |
|---|---:|
| 只读预检、首次部署、inspect | 1 + 1 + 1 |
| A apply、运行中 reconcile、首次 sync | 3 + 2 + 3 |
| A 重启后 reconcile、sync、artifacts | 2 + 3 + 3 |
| B apply、终态 reconcile、sync、artifacts | 3 + 2 + 3 + 3 |
| 最终只读清点、另批精确清理及同次复核 | 1 + 1 |
| 总计 | 32 |

共 28 次协议 2 调用和 4 次独立操作。每次 apply 为握手、一个 put 和 submit。每次 sync 为握手和两流各一块，连 A 全长也小于 16384 B。每次 artifacts 为握手、内容和末尾独立复核。两次源码原始字节共 1064 B，双流正常合计 5908 B，三次拉取上限 98304 B。产物共 20 B，双份限额合计 8192 B。归档仅一次。32 次各方向传输层上限分别为 2097152 B，stderr 合计 262144 B，不含 SSH 协议和命令行。预检空输入、安装 57525 B、其余按帧保守计算，stdin 至多 2023605 B。后两步具体请求仍须另审，不得超出单次 65536 B。

两次程序期限合计 570 秒，TERM 不保证终止。预留 45 分钟窗口、远端对象 4 MiB、另核实至少 16 MiB 可用容量与站点配额，本地至少 32 MiB。按尝试记账，无备用重试。需要追加查询、取消、超出窗口或遇到歧义时暂停，核查原 Attempt 并另批。

## 最终只读清点 · 已完成

[第 31 次 SSH](inspection.md)已核对全部 33 项，未删除。清点授权已用完。下文保留清点前的范围。

[一次只读清点申请](residual.md)已绑定本次 A/B 台账和 33 项预期对象，私有复核清单 SHA-256 为 `cb15c8c153cd6f585161f66ed2344e4e189d6c310f4296bc0d0372448b0e70b3`。预期数仅供比对。取得新的操作者许可后方可核对实际类型、归属、设备、inode、链接数、尺寸、摘要、引用和四个历史进程身份。额外残件或差异必须停下。按实际清单另批精确删除，绑定清单摘要、命令和不干预窗口，逐项复验、目录仅删空目录并同次核对缺位。不得自动删除或清理历史台账。

## 最后一次 · 限定清理已完成

操作者单独核准[绑定实测清单的命令与材料](cleanup.md)。[第 32 次执行记录](closeout.md)确认先移除 24 个文件，再移除 9 个空目录，33 次父目录同步成功，同次确认全部缺位。无追加额度。
