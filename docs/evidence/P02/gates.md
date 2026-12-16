# P02-Q 后续授权申请

**暂停在账户与政策确认。** 维护者反馈原账户可能共用，确认可用 2 MiB 空间。后台进程许可、是否强制调度器、登出清理政策均未核实。共享服务器可以有各自独立的 UID，共用同一 UID 则无法仅凭文件权限和进程属主区分操作者。需负责人明确原非 root UID 仅本人使用、允许脱离登录的短时 CPU 作业、无需调度器且登出政策允许存活。若共用或条件不明，原账户不能进入本门槛。不得换路、换账户、改政策或启用 linger。

以下均为条件满足后的草案。本次没有请求立即连接或授予任何研究主机操作权限。不启动受管 EasyTier，不沿用巡检批准。

## 托管矩阵

维护者已推送 96709ba，唯一一次调度已用。[四项作业](hosted-96709ba.md)均因本文原脚本围栏触发格式错误。修订版仍需独立授权推送及新 SHA 的单次验证。现有 [ci.yml](../../../.github/workflows/ci.yml) 未变。托管未通过及现场条件不明期间，部署申请不生效。

## 实机目标与只读门槛

申请目标仅限 [P01 已登记的 p10](../P01/integration-qualification.md)，账户严格取该私有 inventory 中 id=p10 的原 user。仅限操作者已建立的 external-overlay 直达原 SSH 端点。本轮仅离线核对原地址、端口、账户、身份文件引用、已知主机公钥及完整信任文件摘要。连接前在私下重核。不得改用回环转发、其他账户或 p9。真实账户名、IP、UID 与密钥引用不入库。

1. 先请管理员或有权操作者书面确认该非 root 账户获准运行脱离登录的普通 CPU 单进程、当地资源与退出清理政策、个人 UID 和额度。共享 UID、必须走调度器或策略不明即停。没有系统改动。
2. 单独申请 **1 次** 严格验钥只读 SSH，预先审核固定探针，不运行项目代码。确认 Linux、可信 shell、系统 Python ≥3.11 和真实路径、UID 与 HOME、procfs 的 boot、启动计数与父子关系、会话和选择器支持、时间、私有本地盘、目录归属、原子替换与 fsync 条件、配额及现有测试文件摘要。预检不能创建目录或试写。未知项先由管理员核实。把路径变量展开为无链接的规范绝对路径，核对工具、入口摘要和权限后出具私有明细再批下一步。
3. 固定根为该账户的 `$HOME/.labmoor-runner-v1`，私有 0700，文件 0600，预留上限 2 MiB，至多三个 Attempt。根已存在、文件系统语义不明、无法隔离或配额不足均暂停。请求另批 **1 次** 仅 Runner 安装，传 [installation()](../../../src/labmoor/execution/bundle.py) 生成的固定命令及同一份 stdin，仍须复用隔离 SSH 和独立审批。p02.1 共 34612 字节，SHA-256 为 `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad`。包含固定启动入口、包初始化、private、codec、evidence、runtime 和 supervisor。随后单独批准 **1 次** runner inspect，核对响应版本、摘要、boot 和 UID。禁止自动重装。

## A · 一次只读预检草案，尚不具备申请条件

本机只读复核使用 P01 A-G 原私有库存，唯一 p10 为 external-overlay。按原别名静态导入与库存全字段相同，用户名、地址、端口、身份文件与信任库引用匹配。仅检查身份文件是否存在及文件标识，未读私钥。精确端点有 3 条匹配的主机公钥记录。含整个信任文件摘要和原 profile 的历史 A-G binding 与当前重算一致。两类身份隔离未阻止生成 P02 binding。用本机审计钩子禁止建进程、连接和文件写入。未核实当前网络可达性、服务端密钥、真实 UID 或其独占性。

待上方行政条件全部明确后，才可请维护者单独授权在指定时窗从原控制端对该绑定发起恰好 1 次只读 SSH。复核授权人、原路径就绪、库存、信任与隔离无变化。使用 [transport.client_args](../../../src/labmoor/transport.py) 原端点模式，无 loopback、通用 SSH 配置、转发、代理、复用或自动接受密钥。仅追加下列唯一固定命令，shell=False，stdin 为空后关闭，连接 5 秒、进程 20 秒，失败不重试。禁用启动脚本副作用须由站点确认。没有获批前不调用传输。runner inspect 要求已安装包，不能用于此步。

- [preflight.py](preflight.py) 为 4249 字节 ASCII，SHA-256 为 `9b570557b9a7efcbb9d8ce265f62f3197cda939f0e0a439ef24017cbb2fc16b0`。命令由常量 `exec /usr/bin/python3 -I -S -B -c ` 加该文件完整原文的 shlex.quote 生成，保留末行 LF，4285 字节，SHA-256 为 `d6a0fa027777dd7a3990c61e551d2ed52cd8779035189f731eb30d7a09f621e1`。不拼接库存或用户参数。不创建文件、目录、锁或测试子进程，不执行目标脚本。仅检查当前探针的进程身份。输出限一条 8192 字节内的 JSON，错误流不作协议，原始结果留在私下。
- 验证 Linux、非零实际和有效 UID、HOME 归属和模式、UTC 时钟、系统 Python 路径及版本、目标解释器可执行标志、ELF 和摘要、boot、进程启动计数及父进程、选择器和系统接口、文件系统设备、只读标志和普通用户可用字节。只查两个固定目录和一个脚本，不枚举 HOME。脚本限读 1 MiB，解释器 128 MiB，符号链接、异常属主或多硬链接停止。缺字段、异常输出、已有 Runner 根、权限或身份不符均暂停。
- 当前没有预检结果。容量不等于可用配额，接口存在不证明进程分离、目录同步、掉电持久性或登出存活。原子创建、同盘替换、文件和目录 fsync 语义、文件系统与账户配额需管理员另确认。共享 UID 问题不能由这条探针消除。

## B · 已有 CPU 测试程序和资源

申请限定解释器为 /usr/bin/python3.12 的真实 ELF 文件，其散列需从只读门槛取得。程序须已由操作者提供并核准，位置为该账户 `$HOME/labmoor-qualification/smoke.py`，cwd 为其父目录。以下 UTF-8、LF、末行有换行，SHA-256 为 `fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062`。

```text
import sys, time
print("started", sys.argv[1], flush=True)
time.sleep(45)
print("finished", sys.argv[1], file=sys.stderr, flush=True)
```

若文件或解释器不符，先停下另行确认，不在本申请中上传或创建脚本。每次 argv 为 `["/usr/bin/python3.12","-I","-S","-B","-u","<已核准的绝对入口>",例次]`，例次依次为字符串 disconnect、lost-ack、cancel。声明 env 仅 OMP_NUM_THREADS="1"，固定环境见[操作契约](../../16-existing-run.md)。每次 90 秒上限，TERM 后 3 秒允许升级 KILL，stdout、stderr 各 4096 字节。无 GPU、环境激活、依赖下载、数据集、模型、sudo 或其他写入。每次批准单独的五分钟计划，串行执行。

脚本是否存在未知。只有 A 明确为 absent 才另提写入申请。目标只限原 HOME 下 labmoor-qualification/smoke.py。父目录须原 UID、无链接、0700，缺失时另列独占 mkdir 0700。文件以 0600、无跟随、排他新建写入上述 134 字节，文件及目录同步，重新只读核对身份、长度和摘要。任何已存在的对象、摘要差异或部分写入均停下，不覆盖、不自动删除。只列入本次新建对象的独立清理清单。不能挪用安装、执行或原 37 次 SSH 预算，未另批调整前不增加连接。

## C · 部署材料，待托管通过和 A 成功后再提出正式申请

本机从受测代码复算版本、长度与包摘要均与上方第 3 项一致。installation() 返回的 POSIX 命令 SHA-256 为 `422de0d76174f90c3f88ea27a709aa0c5e7aaa440e8cae3689fff4e10c67d623`。stdin 精确为该 zipapp 的 34612 个原始字节，直到 EOF，无 JSON、Base64、额外换行或项目文件。P01 默认请求上限 4096 不够，将来只准为该次固定调用显式设置 request_limit=34612。检查安装器先验大小和散列，再验 HOME、根目录归属和权限，独占写 `<包摘要>.pyz`，同步文件、根和 HOME，返回摘要。安装器可复用私有根，本门槛仍要求首次安装前根不存在。

正式申请须绑定 A 获得的精确私有绝对路径、个人账号、解释器和端点。一次安装和一次独立握手分批授权。未获可靠答复时禁重装，记录可能残留的根或部分包，单独申请只读核查。无可用证据时停止。不得替换活动版本或从状态、提交隐式安装。

## D–F · CPU 作业与收尾

| 另批步骤 | 动作、最大 SSH 尝试数和验证 |
|---|---|
| 断开与重启 | 1 次 submit。apply 完成后关闭发起进程及其 SSH，核对本机无复用连接。用新终端离线 status 后 reconcile 一次，确认原 Attempt 仍 RUNNING。关闭控制器至 45 秒后，再开进程 reconcile，读取两流并比对 started disconnect 和 finished disconnect、单次启动、退出 0。5 个网络动作至多 10 次 SSH |
| 确认丢失 | 另批 1 次 submit。仅在本机一次性测试适配器中丢弃已收到的 submit 答复，抛出 SSH_TIMEOUT，记录注入事实，不杀远端、不重投。新控制器对同一计划重复 apply 应只读旧 Run。两次 reconcile 和读取两流，核对单套回执和序号、例次及退出。至多 10 次 SSH。此法只模拟确认丢失 |
| 独立取消 | 另批 1 次 submit。reconcile 验证正在运行后再独立批准 cancel。再次 reconcile 并检查事件与两流。只允许该 Attempt 监督者核验直接子进程，核对已发送信号和 wait 结果。自然退出或身份不明不算取消通过。6 个网络动作至多 12 次 SSH |
| 收尾 | 先审批只读残留和终态核验 1 次，再凭精确清单另批清理与核对 1 次。仅限本次独占创建、身份未变且已确认终止的运行记录、输出、包及空根。已有测试文件、其他版本、账户配置和外部路径保持不变。没有通用清理 CLI |

合计最多 3 次提交、1 次取消、37 次 SSH 尝试，单次连接限 5 秒、客户端总等待 20 秒，不加试。每项批准可以拒绝或缩减。授权超时、身份变化、路径或网络变化、磁盘异常、额外进程、输出异常和退出证据缺失时立即停止变更。仅在批准预算内校对原 Attempt，否则保留现场并申请单独只读核查。禁止重启共享主机和清理不明对象。保存脱敏 UTC 时间线、版本、提交与包摘要、审批范围、回执事件摘要、输出核对、失败及残留。没有这些证据不得冻结协议。

### 计时和人工操作

45 秒从程序实际开始计。F 需要收到提交结果、确认 reconcile、发起两次 SSH、审阅 RUNNING、另行确认取消并再发两次 SSH。单次等待上限 20 秒，四次上限合计已超过 45 秒，无法保证赶上。先在本地演练阅读和确认耗时，不预填确认语。若不能稳定留出余量，暂缓 F。可另批仅 F 改用同目录独立的 smoke-cancel.py，唯一改动为 time.sleep(70)，134 字节，摘要 `7be3ac3e3685bac85db7fab9012991436eb0ca1044cfe4b5e96a10339c0c009b`。仍须单独确认文件来源、计划和时间预算，不延长 90 秒期限，70 秒仍不能保证成功。原文件、连接额度和其他例次均不变。若时间不足或已退出，如实记录，禁止追加提交。

以下按原有 Windows 交互式 PowerShell 和已核验 wheel 准备。**现阶段不要执行网络命令。** 各段分步使用，不能整段自动执行。沿用私有库存根变量 $store，$job 指向对应例次经审批的仓库外声明。仅需声明中原 host ID 和已核实 UID，不重填 SSH 连接资料。保留本人终端的 stdin 和 stderr，不重定向确认。先逐项核对安装模块及摘要。

```powershell
$lm = (Resolve-Path '.\.venv\p02-wheel\Scripts\labmoor.exe').Path
& $lm runner bundle --json
```

C 安装核实后仅在独立握手获批时执行一次。A 的安装前预检没有对应生产 CLI 命令。

```powershell
& $lm --home $store runner inspect --host p10 --json
```

D、E、F 各自单独生成计划。只有已获批的 D 或 F 使用下方普通 apply，E 使用后述受审的本地注入步骤。输出中记下完整 Run 和 Attempt。任意不确定结果只校对原尝试。不得用新计划替代。

```powershell
$preview = & $lm --home $store plan $job --json | ConvertFrom-Json
$preview.plan | ConvertTo-Json -Depth 8
$planId = $preview.plan.plan_id
$digest = $preview.plan_digest
```

```powershell
& $lm --home $store apply $planId --confirm $digest --json
```

E 的第一次 apply 必须另审一次性本地注入。原安装版没有注入开关。限定适配器仅调用已安装 labmoor.cli.main，保留所有 TTY 确认。只在原 transport.bounded 成功返回本计划唯一一次 submit 后，丢弃该答复并向控制器抛出 SSH_TIMEOUT。hello 及其他请求不得注入，严禁断开校园网络或终止 SSH 服务。记录注入点与 UTC，不保存原始载荷。新进程再次执行上方完全相同的 apply，预期 repeated=true、相同 ID、零 SSH，若 CLI 要求再次提交立即拒绝。未审定适配器前不进行 E。

D 的提交客户端退出后关闭发起端。在新终端中重新定位 $lm 和原 $store。先离线查找并核对本次 Run，将其完整 UUID 作为 $run。只在各自批准额度内执行两次 reconcile，每次为新进程。D、E 第一次确认同一 Attempt 正在执行，第二次在预期结束后取得退出证据。F 第一次必须确认 FRESH、RUNNING、control=NONE 后才另批一次 cancel，第二次 reconcile 核对信号与实际退出。禁止轮询补试。

```powershell
& $lm --home $store runs list --json
& $lm --home $store status $run --json
& $lm --home $store reconcile $run --json
```

```powershell
& $lm --home $store cancel $run --json
```

第二次校对后离线查看前缀，再按批准各读一次双流。Base64 只在私下按字节比对。D、E 各须只有一次 started 事件，stdout 为 started 加空格和例次，stderr 为 finished 加空格和例次，均为 LF 结尾，无截断和写入故障。F 核实 cancel_requested、signal_requested、signal_sent、exited，负信号值一致且终态 CANCELLED。请求确认、进程消失或普通退出均不能替代。

```powershell
& $lm --home $store receipt $run --json
& $lm --home $store events $run --json
& $lm --home $store logs $run --stream stdout --offset 0 --limit 4096 --json
& $lm --home $store logs $run --stream stderr --offset 0 --limit 4096 --json
```

### 最终残留核查

先离线保存原始授权、三组提交绑定、回执事件前缀、输出核对结果及终态证据。再另批一次只读核查，仅限已记录的根、包、三个精确 Attempt 目录、receipt.json、stdout、stderr、cancel 和本次独占创建的对象。核对属主、模式、无链接、内容身份、终态与已记录的进程身份是否仍活跃。遇未知对象、异常临时文件、缺失终态或归属不明，保留现场。不得按名称终止、重启或删除预存文件。仅据核查得到的逐项清单单独审批至多一次清理及同连接复核，未获批不删除。
