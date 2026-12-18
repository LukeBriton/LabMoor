# P03 单节点 Git 项目操作手册

[ADR-0013 限定通过](adr/0013-snapshot-workflow.md) · [本地证据](evidence/P03/q1.md) · [现场验收](evidence/P03/acceptance.md) · [协议 v2 限定冻结](evidence/P03/protocol-v2.md)

适用于 Windows 开发机上的小型 Git 项目、普通 Linux 账户和单个标准库 Python 进程。计划和本地结果可以离线读取。P03 现场额度已用完。既有入口仍用[原命令和 p02.1](16-existing-run.md)。

## 从项目到 Run

1. 在可信的本地盘准备私有目录 `$store`，按[主机接入](14-host-inspection.md)登记单一 native 或 external-overlay 端点、已验证的 known_hosts 和凭据引用。核对 Windows ACL，禁用同步和共享写入。项目根和库存须彼此独立，私有 TOML、密钥、库存、结果和现场证据都留在源码仓库外。确保 PATH 中的 Git 和项目的本地 Git 配置可信。
2. 按[声明示例](../examples/snapshot.toml)填写 `$job`。`project` 是已有普通 Git 工作树的绝对根路径，`remote_home` 是另行带外核实的目标 HOME 真实绝对路径。按现场替换主机、UID、系统 Python 真实路径和 SHA-256。示例的全零值不能执行。示例假定 [main.py](../examples/snapshot-project/main.py) 和 [helper.py](../examples/snapshot-project/helper.py) 已在该项目索引中，[message.txt](../examples/snapshot-project/message.txt) 未跟踪。可在编辑器中保留未提交修改，先保存到磁盘。
3. 离线预览，逐项核对实际路径、文件数、字节、摘要、排除项、入口与参数、环境、账户、时限、信号升级、工作目录、产物和连接上限。另获许可后按摘要部署对应 Runner。预览有效期五分钟，超时应重新预览。

```powershell
labmoor runner bundle --snapshot --json
$p = labmoor --home $store plan --snapshot $job --json | ConvertFrom-Json
$p.plan | ConvertTo-Json -Depth 12
```

以下网络命令仅供将来获批的操作者使用。部署和 inspect 独立于 apply。控制端只接受真实交互终端的逐字确认。apply 显示本次冻结、上传和启动的合并范围，确认词为 `UPLOAD AND SUBMIT <host> <plan_id>`。批准消费后，重复 apply 仅返回原 Run。不要因超时、缺回执或响应丢失补交另一份计划。

```powershell
labmoor --home $store runner inspect --snapshot --host demo --json
$a = labmoor --home $store apply $p.plan.plan_id --confirm $p.plan_digest --json | ConvertFrom-Json
$run = $a.run.run_id
```

回到同一台控制机、同一操作者和原库存后，用 `runs list` 取回 run_id。下面前三条完全离线。`reconcile` 单独授权，按原 Attempt 更新观测及远端事件前缀。`sync` 单独授权，可运行中读取。退出后再次校对及同步，检查两流是否齐全。`artifacts` 仅在已取得 exited 事件后可用。`summary` 重读本地结果，无需在线。想终止作业须在新鲜 RUNNING 状态另行确认 `cancel $run`，随后校对退出证据。

```powershell
labmoor --home $store runs list --json
labmoor --home $store status $run --json
labmoor --home $store events $run --json
labmoor --home $store reconcile $run --json
labmoor --home $store sync $run --blocks 1 --json
labmoor --home $store artifacts $run --json
labmoor --home $store summary $run --json
```

## 文件选择与冻结

- `tracked` 和 `untracked` 均为精确路径列表，无默认递归或自动发现。显式声明 Git 根，不向父目录搜索。要求本地 `.git` 目录，暂不支持 linked worktree、子模块或冲突索引。限本地 rev-parse 和 ls-files，每次 10 秒、65536 B 输出，关闭可选锁、fsmonitor、惰性抓取与协议访问，隔离全局及系统 Git 配置。未跟踪按仓库忽略规则排除。未选项全部排除，不遍历列举用户其它文件。已跟踪项已删除时列入 provenance.deleted，不传占位文件。入口必须存在。仅纳入工作树中的原始 UTF-8 文本，保留 BOM、CRLF 和文件内容，不调用过滤器。
- 最多 64 个声明项，每文件 262144 B，非空集合总量 1–1048576 B，清单规范字节至多 16384 B，descriptor 至多 21504 B。相对路径使用正斜线，最多 8 层和 180 UTF-8 字节。只接受本身符合 NFC 且 NFKC 不变的可打印字母数字、空格、点、短横和下划线。禁止首尾点或空格、保留名、大小写别名及文件与父目录冲突。拒绝软链接、联接、重解析点、多链接文件和特殊文件。
- [策略](../src/labmoor/snapshot/policy.py)仅放行小写扩展名 py、txt、json、toml、md、yaml、yml、ini、cfg。拒绝隐藏目录、虚拟环境、常见数据、权重、历史输出、凭据路径、NUL 和已知秘密特征。目标凭据、信任文件及声明文件受保护。跟踪状态不授予上传权限。名称和字节扫描有漏报和误报，须人工审查每项文本、参数和日志，不得把秘密、数据集或历史结果改名传送。
- manifest 含 version=1、bytes、按 Unicode 码点排序的 files，每项为 path、bytes、sha256。snapshot 是[规范编码](03-protocol.md)的 `["labmoor",1,"source-v1",manifest]` 的 SHA-256。内容为依清单顺序拼接的原始字节。Git HEAD、索引对象、根路径、删除和排除项独立记入计划。Windows/Linux 共用[固定向量](../tests/test_snapshot.py)。读取时检查文件和句柄身份，在确认前后重算计划，确认后再比一次。禁止边编辑边审批。
- 本地 `snapshots/<snapshot>` 先在同目录同步临时文件，再无覆盖发布。Windows 使用同盘 rename，POSIX 用排他的 link 后移除临时名称。反读逐项验证后才消费批准。后续工作区变化不参与派发。已有目标必须逐字节相同。失败可能留下独立临时文件，禁止自动清理。原子可见性不保证任意断电后的持久性。

## 传输与执行身份

- `runner bundle --snapshot --directory $out --json` 仅向已有目录独占写入本地包。现场部署另批。[构包器](../src/labmoor/execution/bundle.py)的 `installation(snapshot=True)` 仅返回固定安装命令及字节。P03 首次现场资格验证只允许另批的[排他安装方案](evidence/P03/qualification.md)，通用安装器允许已有根。远端根为 `$HOME/.labmoor-runner-v1`，包按摘要并存。沿用[系统 SSH](../src/labmoor/transport.py)固定命令、严格验钥、无转发、无自动换路。每次连接重查库存、凭据文件标识、信任摘要、客户端、入口和隔离状态。不启动网络或服务。SSH 退出 255 按原规则隔离。
- [协议 2](../src/labmoor/snapshot/wire.py)沿用规范 JSON + LF、65536 B 双向上限、8192 B stderr、5 秒连接和单进程 20 秒限制。请求字段恰为 protocol_version=2、schema_version=1、request_id、operation、payload，响应另含 error。拒绝不同版本、请求或操作。hello 只认 p03.1、指定包摘要和 UID，后续每次检查同一 boot。每次 apply 至多 `2 + ceil(bytes/16384)` 次连接。逐操作预算不跨确认续用。 在消费批准前，控制端使用实际提交、描述符及等长块检查完整帧。当前规范下 put 保守上界为 56528 B。
- 使用 [schema 1 台账](../src/labmoor/execution/ledger.py)，不迁移旧行。计划预分配 Run、Attempt，plan_digest 包含来源、descriptor、部署、信任、预算和操作人。descriptor 包含 manifest、snapshot、entry 和 artifacts。启动文件嵌入 run_id、attempt_id、runner、descriptor 的 launch-v2 摘要，通过文件 SHA-256 绑定到原有既有入口 spec、input_digest 和 submission_digest。原有 input_digest 只描述内层启动文件，完整输入须结合计划、verified 和事件判断。提交完整对象及事件保持 [v1 内层契约](03-protocol.md)。批准、意图及唯一 Run 同事务。每块传前及提交前写审计，联网期间不持写锁。
- put 携带 submission、descriptor 和 block。块含 offset、length、sha256 和规范 base64，原始块最多 16384 B。私有 `job-<attempt_id>/context.json` 绑定原提交，`incoming` 按偏移追加。整体验证后同盘发布 `source-<snapshot>`，复用前重验。`work/` 为逐文件独立写入的可写副本。临时数据没有启动入口。中断保留残件，禁止自动续投。提交前检查完整文件集合，单独 submit 只允许已就绪、匹配的工作目录。若无法确定最后一步，先校对同一 Attempt，缺回执时暂停并单独审查审计和残件。
- [Runner](../src/labmoor/snapshot/worker.py)复用 P02 的接受回执、脱离会话监督、身份校验和直接子进程取消。固定 `系统 Python -I -S -B -u launch.py` 加独立 argv。cwd 为 work，entry 为相对 .py 文件。启动文件校验归档、上下文、快照和完整副本，核对实际解释器，写入 `<attempt_id>/verified.json` 后以 runpy 执行项目。在标准库路径之后加入入口目录和项目根。禁止依赖 site、第三方包和同名标准库遮蔽。环境仅有固定 PATH、LC_ALL、空 CUDA_VISIBLE_DEVICES 及获准的 OMP_NUM_THREADS 和 PYTHONUNBUFFERED。无 SDK、环境构建、GPU 资源保证或进程树控制。
- 本机批准、启动与终态证据分开。accepted 只证明接受，started 对应实际子进程。verified 包含三项提交引用、snapshot、entry、input_digest、cwd、executable_sha256、at、work、out、stdout、stderr 身份。回执和证明均保存于原 Attempt，重连核对后记入台账。证明表示开始运行项目之前的输入，不证明脚本成功或之后未自行修改文件。 子进程还核对 /proc/self/exe 与批准的系统解释器是否指向同一文件。规范证明的读写上限为 8192 B。

## 取回与离线 JSON

| 命令 | 成功结果及判断 |
|---|---|
| runner bundle | version、runner、bytes、saved |
| plan --snapshot | plan_digest、plan。重点检查 descriptor、provenance、exclusions、spec、binding、connections、expires_at |
| apply、status、reconcile | run 中的 run_id、attempt_id、submission_digest、host、execution、observation、control、failure、verified。reconcile 附 events。重复 apply 附 repeated=true |
| runs list | runs 数组，含原有 Run 和快照 Run，按创建倒序 |
| sync、artifacts | run.streams、logs_synced、artifacts、retrieval_error。每个本地结果列出 path。操作返回成功仍可能只完成一个批次 |
| summary | run 含执行及回收状态，将完整 workflow 精简为 entry、snapshot、files、source_bytes、expected_artifacts，并按摘要验证本地文件 |

CLI JSON 外层沿用 schema_version=1 和 ok。错误提供 error.code，失败时如有 run 同时保留原执行事实。退出码 0、2、3、4、5 含义沿用[已有入口手册](16-existing-run.md)。外层版本与 Runner 版本独立。机器读取应以字段名和状态判断，不能只看进程退出码。

- pull 请求包含 reference（三项提交引用）、kind、name、offset，产物另有 ceiling。答复回显请求，再附 boot、generation、size、prefix、sha256 和 block。prefix 覆盖截至本块末尾的全部字节。日志以 Attempt、流名和启动时记录的设备及 inode 摘要界定世代。原始字节在 `results/<run>/<attempt>/stdout` 和 stderr。每次最多 `1 + 2 × blocks` 个连接，blocks 取 1–16，默认 4。保留 UTF-8 拆分字节，查看时按不可信数据处理，勿向终端回放控制序列或发送给模型。
- [同步器](../src/labmoor/snapshot/results.py)核对旧前缀和本块，匹配的未提交尾巴只补缺失部分。fsync、反读后才提交 SQLite 游标。磁盘满先恢复可用容量，再主动同步。每流记录 offset、size、sha256、generation、synced_at、end 和 saved_complete。终态保存长度来自 exited。仅双流已达已知末尾且无截断及写入错误时 logs_synced 为 true。PARTIAL 需继续，GAP、CONFLICT、TRUNCATED、UNAVAILABLE 要核对来源和本地状态。输出上限导致的截断可以同时有 saved_complete=true。summary 复查失败显示 LOCAL_UNVERIFIED。禁止手调游标或拼接不同世代。
- 每次 artifacts 确认整个精确名单，最多 8 个 `work/out/` 下的 txt、json、csv 或 md 文件。空名单默认拒绝。全部须存在且为私有普通文件。逐个核对身份、单文件和总量，上限分别为 262144 B 和 1048576 B。最多 `1 + 路径数 × (ceil(file_bytes/16384) + 1)` 个连接。每块重查文件属性与完整摘要，末尾再独立复查一次。逐文件原子发布至 `results/<run>/<attempt>/artifacts/`，同名冲突拒绝。先前已验证文件可保留，整批没有跨文件原子性。故障不改写执行状态。
- 只支持合作方遵守约定的单控制端。沿用[私有台账备份规则](16-existing-run.md)，保留旧安装和整套私有记录，不交替使用旧控制器写入。留足日志、工作副本、暂存、SQLite 日志和程序输出空间。没有自动清理、总配额和无条件掉电耐久保证。协作 UID、管理员、受损主机、名称复用和校验后的竞态均限制可证明范围。

## 当前适用范围

这套流程面向可逐项审查的小型文本项目。外部 Conda 环境不会自动激活，GPU 未验证。只支持单控制端和一个直接子进程，共享 UID 要求各方合作。中断的上传不会自动恢复，也不会自动重投。每个块都需要独立 SSH，远端每次拉取都重新读取并散列保存的日志。只能取回监督者在每流限额内实际保存的字节。没有后台同步服务。后续可评估改进排除原因提示、聚合小块和大日志校验成本，仍需保留逐项审查及中断一致性。
