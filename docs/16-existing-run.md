# P02 单节点已有程序操作手册

[限定验收](evidence/P02/acceptance.md) · [协议 v1](03-protocol.md) · [已完成的现场步骤](evidence/P02/gates.md)

p10 的实测范围是原 Windows 控制端、既有 external-overlay、节点本地存储、协作共享普通 UID 和单个 Python CPU 子进程。个人 UID、原生网络和直接 ELF 入口未在本次实机验收。G2 已移除该次试验的 Runner 和全部远端文件。原台账保留终态、回执和事件，双流原始字节另存于私有试验记录。后续部署与联网操作需重新授权。

## 先准备本地材料

只使用已有的 native 或 external-overlay 直达单端点。按 [P01 登记](14-host-inspection.md)核对私有库存中的账户、地址、凭据引用和已有信任记录，另行核准 P02。禁止启动受管网络。不要把真实主机或作业参数写进 Git。以下 PowerShell 示例的 `$store` 指向已有私有库存，`$job` 是同一操作者在仓库外保存的执行声明。

按[合成 TOML](../examples/existing-run.toml)完整填写。核实远端 UID、系统解释器真实绝对路径、入口和实际 SHA-256，替换所有示例值。计划可离线生成，不保证现场条件就绪。证据、目录权限和时钟由操作者先核实。用已批准的普通单进程，可选两种已有入口。

- Python 脚本使用 /usr/bin/python3.X 的真实文件，固定 -I -S -B -u 后附绝对 .py 路径和独立参数。版本后缀限两位数字。无自动环境激活、site 导入或项目目录注入。
- 直接 ELF 将 entry 与 entry_sha256 同时设为空串，只接受位置参数。两种模式均需要 executable 和 executable_sha256。文件至多 128 MiB，禁止链接路径、setuid/setgid 和组或其他用户可写文件。cwd 及路径分量须可信。Runner 接受前和监督进程启动前分别复验。防止已知漂移，不能阻止恶意同 UID 在复验后替换内容。库、模块、数据、环境和代码树均未冻结。

argv 至多 64 个可打印字符串，单个上限 512 字符。禁止传秘密，常见标记检查无法识别全部秘密。env 仅允许 OMP_NUM_THREADS 为字符串 1–4、PYTHONUNBUFFERED 为字符串 1。另设固定 PATH、LC_ALL 和空 CUDA_VISIBLE_DEVICES。该环境无法强制隔离 GPU。只使用经核准无额外写入和无后代的程序。操作系统权限、文件及网络仍可被程序使用。

### 离线命令

```powershell
labmoor runner bundle --json
$preview = labmoor --home $store plan $job --json | ConvertFrom-Json
$preview.plan | ConvertTo-Json -Depth 8
labmoor --home $store runs list --json
labmoor --home $store status $run --json
labmoor --home $store receipt $run --json
labmoor --home $store events $run --json
```

plan 落盘预览，五分钟有效，spec 包含所有限制。核对 endpoint、profile 和 binding 对应的原账户与独立信任文件。私有本机操作者标识来自 Windows 进程令牌或 Linux UID。确认时重读文件，进入写事务后再核对摘要、时限、操作者与代次。交互确认要求本机可信 stdin 和 stderr 终端，逐字输入动作和目标。知晓摘要不构成授权。并发应用时只有首个事务能派发，后续返回原 Run，包括未决记录。无后台调度。

### 另获现场许可后才能使用的命令

```powershell
labmoor --home $store runner inspect --host demo --json
$result = labmoor --home $store apply $preview.plan.plan_id --confirm $preview.plan_digest --json | ConvertFrom-Json
$run = $result.run.run_id
labmoor --home $store status $run --refresh --json
labmoor --home $store reconcile $run --json
labmoor --home $store events $run --refresh --json
labmoor --home $store receipt $run --refresh --json
labmoor --home $store logs $run --stream stdout --offset 0 --limit 4096 --json
labmoor --home $store cancel $run --json
```

demo 换成获准 ID。inspect 只握手一次，其他网络动作各确认一次，最多两次 SSH 调用。仅经隔离的系统客户端，配置、代理、转发、密码及自动接受主机密钥均关闭。SSH 退出 255 置入已有身份隔离，需带外核查并按原提供方流程单独获批解除。每次连接都检查两类隔离、原清单、客户端参数、信任库摘要及凭据文件标识。私钥不读入控制器。权限无法继承到其他操作。没有自动部署、清理或换机入口。

- 状态读取成功不代表作业成功。JSON 退出 0 表示操作返回证据或原有记录，2 参数，3 权限或绑定，4 传输不可用，5 数据、运行或本地故障。始终检查 run.execution、reason、failure、control 和 observed_at。初始本地意图处于 UNKNOWN，接受有 accepted_at，启动另有 started_at。只有监督者报告运行中且身份仍匹配才显示 RUNNING。无法确认时主动 reconcile。现场未知状态禁止另建计划替代原尝试。
- 观测轴 NEVER_OBSERVED、FRESH、STALE、UNREACHABLE。成功观测 60 秒后离线显示 STALE。断网保留最后状态和时间。终态依据退出回执或明确的 boot 变化，包含 SUCCEEDED、FAILED、CANCELLED、INTERRUPTED。负退出值为信号编号的相反数。缺失监督者或损坏回执不能证明执行已结束。
- cancel 需最近的 RUNNING，单独授权，本地先写 CANCEL_REQUESTED。远端核验后只写独占标记。监督者核对落盘提交、随机凭据摘要、boot、UID、双方 PID 和启动时钟计数、父子关系和未回收子进程。仅单线程监督者有等待权，SIGCHLD 设为默认，等待前 PID 不可复用。只向该直接子进程发送 TERM，批准 escalate=true 才能在 grace_seconds（1–30）后复验并发 KILL。仅等待结果与已发送信号匹配且由取消触发时记录 CANCELLED。自然退出照实报告。无信号因果的独立内核证明。不可验证或丢失确认时保留意图，先核对现场，不循环重发。
- seconds 范围 1–86400，到期使用同一信号策略。程序拒绝 TERM 且未批准升级、监督者消失或无法验证身份时，时限不能保证终止。独立进程组和会话不赋予组杀权。禁止依赖该模式控制 fork、后台任务、逃逸后代或防御恶意程序。
- stdout、stderr 分开写入，output_bytes 每流 1–8388608，超限继续排空并标记截断。写失败尽量记录 output_error。读日志返回 Base64，按不可信数据处理，禁止直接输出到终端、解释为指令或发送给模型。退出和读取一段均不会把 logs_synced 改成 true。本阶段不做完整回收与通知。

## 持久化与部署

先明确采用 [personal-uid 或 cooperative-shared-uid](adr/0012-existing-run.md)。共用账户时与其他使用者约定目录归属、唯一控制端、试验时段和清理清单。核实 HOME 是否跨节点共享。发现既有对象或无法排除其他控制端写入时，按[现场步骤](evidence/P02/gates.md)暂停。不得仅凭同 UID 复用、控制或删除。

- 本机只选非同步本地盘和可信父目录，Windows 需操作者核对 ACL、映射盘和重解析点。私有目录 execution/ledger.sqlite3 使用 schema 1、同步 FULL、BEGIN IMMEDIATE 和 10 秒锁等待。plans、runs、audit 保存计划、消费、原始提交、最新观测、完整远端事件前缀和操作结果。审批与 Run 同一事务，唯一约束覆盖计划和 Attempt。网络等待不持锁。仅支持单库存、单写者代次 1，不能把备份当作第二控制端。停写后用 SQLite backup API 保留一致私有副本，恢复前验证 integrity_check、库存及原节点所有未决尝试，禁止回滚消费或信任状态。未知 schema 拒绝，迁移需另案。
- Linux 普通用户、可信 POSIX 登录 shell、系统 /usr/bin/python3 ≥3.11、procfs、稳定 boot ID、可用的会话分离、管道选择器、原子 mkdir 和同目录替换、文件和目录 fsync。仅限管理员允许脱离会话的节点。禁止更改 logind 或启用 linger。真实可用性须另验。拒绝 root。共享 UID 无隔离。
- `labmoor runner bundle --directory $out --json` 仅向已有本地目录独占写入按 SHA-256 命名的 zipapp。固定清单见 [bundle.py](../src/labmoor/execution/bundle.py)，上限 256 KiB。installation() 只准备固定安装入口与同一包字节，没有联网能力。另批后只准通过独立部署流程传这对材料。安装端先验长度和摘要，再建私有 `$HOME/.labmoor-runner-v1`（0700），独占写入 `<sha256>.pyz`（0600）。失败残件需另批处置。新版本并存，不替换活跃版本。固定查询入口每次执行前校验属主、权限、摘要，缺失即停。
- 每个 UUID 目录按 0700 创建，普通文件 0600。receipt.json 为单个原子版本，包含提交、凭据摘要和事件。先写私有临时文件，fsync、同目录替换、目录 fsync。首次接受后只有监督者追加历史。cancel 文件独立，stdout 和 stderr 在退出前同步。预算按每 Attempt 两份输出上限加至少 256 KiB 元数据余量，另核对配额、临时残留和程序自身写入。没有总盘配额或掉电保证，不用不可信共享文件系统。清理、升级和实际远程程序各自另批。
