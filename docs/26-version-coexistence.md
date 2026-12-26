# 版本共存、核对与切换

**dev15 使用新根，不能直接接管 dev14。** [安装器](27-local-controller.md) 的
`--local-cpu` 建立 controller/1 根。SQLite user_version 为 8007。仅由同根服务
消费内置 CPU 任务。旧式研究根仍为 v1，不能用旧版或 `research` 直接写合成根。
合成服务不导入 v1、不扫描生产配置、不经 SSH 领取工作。
完整身份见 `controller capabilities` 的 build、安装器 `--check` 的 wheel_sha256
及包内 build.json 的提交。无需更换现有研究 Runner。原环境切换须另批。

| 版本与证据 | 读取和写入 | 离线迁移与限制 |
|---|---|---|
| [dev7 55f5638](evidence/P09/dev7.md) | 原应用只启动 8001 服务 | 由 dev8 至 dev15 离线检查和导出，旧审批与共享不转移 |
| [dev8 cbab8b8](evidence/P09/dev8.md) | 只启动 8002 服务，支持另批续算、存历史报告 | dev9 至 dev15 可离线导出，保留报告与原始指标 |
| [dev9 6e17dc9](evidence/P09/dev9.md) | 只启动 8003 服务，内置合成程序以独立进程执行，允许逐项暂缓和调整优先级 | dev10 至 dev15 可离线导出，保留原排程证据 |
| [dev10 5865865](evidence/P09/dev10.md) | 只启动 8004 服务，增加[按计划委托](28-controller-mcp.md)和[同种子配对](31-controller-reports.md) | 8001 至 8004 的[预演和恢复](30-controller-backup.md)限原先不存在的新目录，保留原库 |
| [dev11 fe8d803](evidence/P09/dev11.md) | 只启动 8005 服务，新增[数值资料](32-local-measurements.md)，保留原始字节及逐段核验历史 | 从 8001 至 8005 在新目录恢复。私有备份含已接收的原文件字节，传输中项目恢复为暂停 |
| [dev12 6ce856d](evidence/P09/dev12.md) | 继续使用 8005。新增[本机维护窗口](27-local-controller.md)，不变更既有应用 | 可在原根停机后另装应用，也能预演并恢复到新根 |
| [dev13 2d16e67](evidence/P09/dev13.md) | 只启动 8006。支持[单报告授权](28-controller-mcp.md)与授权分页 | 停机导出 8001 至 8006，仅恢复到新目录，重新签发权限 |
| [dev14 0d90a27](evidence/P09/dev14.md) | 继续使用 8006。新增操作员[按步比较](33-measurement-comparison.md)，不扩大 MCP 数据范围 | 停机后可绑定已核对的 dev13 根，或在新目录预演恢复。导出目录不随备份转移 |
| dev15 | 只启动 8007。支持[计划送审、拒绝与撤回批准](34-plan-review.md) | 可停机导出 8001 至 8007，恢复到新根。已关闭计划不能重开，未消费批准须重审 |
| research v1 研究模式 | 原工作台和既有 3.1 至 3.4 合同 | 不经此流程导入。新多实验比较报告使用 v3，旧应用可能无法读回。v1/v2 保留历史口径 |

**dev11 与 dev12 共用 8005，dev13 与 dev14 共用 8006。切换须先停机。** 先用原应用核对状态、暂停、等待在途工作并确认
`STOPPED`，再单独备份。新应用使用 `--expect-controller` 绑定已核验的同一根。
这种[切换](evidence/P08/same-schema.md)保留原队列、审批、请求回执和未撤销授权，
不会重新计时。只保留一个管理入口在用。自 dev12 起绑定启动器不能管理另一构建的
在线服务，原协议 CLI 仍可能操作该实例。不要混用。回退也需要同样的停机复核。
若使用备份恢复到新根，权限、身份和后续调度按[恢复流程](30-controller-backup.md)
重新处理。不要同时派发两份历史。8005、8006、8007 互不共用根。

研究模式按区间取回指标后，dev10 可另批[补齐分析文本](23-research-workbench.md)，
不会重复计算同一份本机字节。处理超过 JavaScript 安全整数的存储字段时，
客户端须理解[两处十进制表示](evidence/P06/coexistence-numbers.md)。旧 Runner 不变。

只试用空根无需生产停机。转移合成历史时用原应用停机，确认 STOPPED，再单独导出。
原根不能与恢复根同时继续同一批实验。恢复根另发身份、初始暂停，旧队项阻断，
缺少解释器证据的旧任务不可续算。核对新记录后才可决定是否切回原根。

**现有研究继续使用原应用、原控制器和原授权。** 更新仓库不改变已有 wheel 安装。
试用 0.1.0.dev6 请按[隔离安装说明](23-research-workbench.md#安装和启动)新建两个目录。
不要复制活动账本、凭据或研究数据。两个独立控制器之间没有资源互锁，只能用合成环境试用。

dev2（`17d3e66`）、dev3（`124c0f0`）和 dev4（`33bdb39`）分别与 dev1 做过双向安装验证。
dev4 与 dev1 的双向恢复限于 research-3.1 作业。dev5（`fcdfc51`）与 dev1 的
互测覆盖 3.1，与 dev4 的互测覆盖 3.2。dev1 和 dev4 均不能接管 3.3 记录。核对
[对应构建的摘要和验证范围](evidence/P06/coexistence.md)，勿混用同版本早期包。
独立试用不会中断原任务。关闭试用窗口即可回到原启动器。

## 给使用方的简讯

- **dev6 为本地开发候选。** 新控制端保留 3.1 至 3.3 的归档与原记录读法。
  [训练追踪](23-research-workbench.md#训练追踪)依赖现有日志和取回授权。仅查看
  已同步的指标不需更新 Runner。作者说明和数据集标签是新本机计划字段。
  建立包含这些字段的计划或使用 3.4 后，旧控制端无法完整处理新记录。
  在完成安装包互测与维护复核前保持现有安装。不得在同一根交替派发。
- **节点存储预算随控制端生效。** 用 `research capabilities --json` 核对
  `capabilities.research.storage_policy` 是否为 `storage-budget-v1`。该修订默认
  100 GiB，可[按节点调整](23-research-workbench.md#节点存储预算)。不要求升级远端
  Runner 或迁移 SQLite。切换前核对站点授权，切换后先检查各节点的生效上限与余额，
  再重新评估旧计划。历史留存测量不会自动抵扣。原版应用不识别新的本机限额或核算记录。
  早期支持此策略的包可能没有明细。在原根离线执行 `research storage-budget --host worker --json`
  （`worker` 换成登记名）。已有部署时用 `budget.breakdown` 核对费用构成，
  用 `budget.measurement` 核对当前部署范围。[字段说明](03-protocol.md)列出二者的区别。
  [早期 3.1 部署的容量组](evidence/P06/accounting-invariants.md)可从同一主机、同一绑定的其他部署核实。
  各项证据须一致。其他入口不能替代原绑定。
  缺失字段不能当作零费用或零在途。更新程序后，尚未确认的预算变更请重新预览。
- **核对核销凭据格式。** 多个开发快照共用 dev6 包号及账本结构号。用
  `research capabilities --json` 查看 `capabilities.research.reconciliation`。
  本候选的 `read` 包含 `submit-refusal-v1`、`submit-refusal-v2` 和 `handshake-absence-v1`，
  `write` 只含后两种。缺少此字段时不能推断旧包的读取能力。`check-controller`
  检查原根和表结构，另用 `research capabilities --controller --json` 核对运行记录，
  用 `research verify --json` 检查证据。写入 v2 后不要用仅支持 v1 的旧程序接管该根。
- **双卡需要 dev6 与 research-3.4。** 升级只适用于原身份未变的闲置节点。
  如有启动或存储身份变化，先读[重启后的节点复核](23-research-workbench.md#重启后的节点复核)。
  未批准前不要更换关联或重新提交。

- **需要同卡共用或取消运行时限时，使用 dev5 和 research-3.3。** 请核对
  [`fcdfc51` 的安装包和归档摘要](evidence/P06/coexistence.md#dev5-同卡显存预算与可选时限)。
  仅更新控制端无法改变已部署的 3.1、3.2 准入规则。
  按[操作员切换清单](#操作员切换清单)核对活动账本，
  在获准且无在途任务的节点另行审阅 [`--upgrade-runner`](23-research-workbench.md#多核与多项单卡实验)。
  历史作业继续由原部署恢复。为新任务重新预览，普通任务默认 `seconds = 0` 表示不限时。
  如沿用模板，请检查原来的正数时限。按峰值和余量填写 `min_free_mib`。
  无本控制器预留时利用率上限 80%，同一部署已确认运行的任务可在 100% 时共用。
  不能保证不会 OOM。尚未核实的预留仍按整卡处理。
  独立空根试用期间，原实验可以继续运行。目标节点有在途任务时请保留原部署。
  无需迁移 SQLite，仍为 v1。生成 3.3 合同后不能退回旧版管理该控制器。
  不要为绕开预留另建实际调度根。未切换前可直接使用原启动器。
  已用 Windows 和 Linux 的已安装版本验证旧记录接管，显卡数据为模拟值。

- **需要同机并发时可选 dev4。** 使用 [`33bdb39` 构建及对应摘要](evidence/P06/coexistence.md#dev4-按可用容量调度)。
  切换本机控制器后，原 research-3.1 可按不同物理卡
  并行，不再受每机一项、全局两项和累计一项长任务限制。旧计划先重新评估。原尝试
  按原部署恢复。工作台中的全局 GPU 数量为已预留作业数。SQLite 仍为 v1。
- **需要超过 2 核时另行升级。** 仅在获准的维护窗口按[多核说明](23-research-workbench.md#多核与多项单卡实验)
  为目标节点并列安装 research-3.2。旧版无法管理 3.2 或回放多核提交，不可混写或
  退回旧版处理这些记录。无自动迁移。不要复制活动台账。试用版保持独立空根。
  MCP 草稿预算的 CPU 字段上界随之提高，仍以已共享的原实验申请量为限。
  受托对照继续限制为每项至多四核、串行、逐项精确审批。无新的 GPU 执行权限。

- **多项目用户可选更新。** dev3（`124c0f0`）将项目页、实验记录和文件清单按当前及历史登记分开。
  `research files --project NAME --filter pending --json` 可离线列出当前登记的待取回文件。
  节点预算可查看跨项目预留。仅更新本机应用即可使用，不迁移账本。队列仍按项目名
  筛选。比较或复用历史实验前单独确认来源。旧版没有这些视图和工作树对照保护。

- **建议立即遵守的使用约束。** 不同源码根使用不同项目名，不把另一个项目的目录
  挂到正在共享的名称上。原版的共享准备在同名改绑后仍可能写入错误归属的草稿。
  候选版 `1e1bac2` 在登记变化时停止派生，保留原来单独选择的 Run 访问。
  启用检查需切换提供工具的 MCP 进程。不会撤销旧共享，也不会影响已发出的任务。
- **建议更新。** `17d3e66` 在日志封存冲突、跟踪状态过期或读权限撤销时更早停止。
  本机确认的字节仍保留，重新批准可接续。Windows 深层目录的事件导出修复见
  `d612cec`。二者均无需迁移，未重新验证实机 SSH 或第三方查看器的长路径支持。
- **建议更新，需安排切换。** dev2 补上日常写入前对唯一约束、结构和审计归属的检查。
  原版本会接受部分同列异约束的异常账本。如果文件意外替换、版本不明、历史消失或
  同一个计划忽然重新可提交，请停止新操作，保留原件并核对原 Attempt。勿重投。
  没有证据表明已使用的实际账本遇到这些故障。
- **可选。** 工作台「诊断与设置」增加版本和本机上限。下列查询只列出本机产品支持，
  不需要先登记或打开台账。实际 MCP 权限以每份授权和当前 `tools/list` 为准。
- **保持原状。** 无需更换 Runner、改 SSH 或处理原有结果。安装到独立目录时可保留
  原有任务及窗口。实际控制端切换和生产混写没有据此获得批准。
- **报告注意事项。** dev1 和 dev2 都可能在补读文件后拒绝从旧报告生成 TensorBoard
  事件。保留原报告，按当前指标另行预览、核对并生成新报告。分段下载的检查点以
  同步中心和 `research download-check` 的完整核验为准。dev3 此次未改动报告恢复逻辑。

```powershell
$Py = Join-Path $App 'Scripts/python.exe'
& $Py -I -B -m labmoor research capabilities --json
& $Py -I -B -m labmoor --home $Store research capabilities --controller --json
```

第二条仅在明确选择受信任的现有控制根时运行。它在一个只读事务内复核结构、审计归属、
预留和原记录，显示短标识、时间及计数，不读凭据，不领取锁，不发 SSH。工作台开着也
能用。写入期间遇到旁文件或忙状态请等当前操作结束。计数只覆盖 v3，`held` 包含
准备和未确认的预留，`uncertain_submissions` 仅指越过发送围栏后尚未确认的提交。
不能据此判断远端进程仍存活、共享机器空闲或迁移已获批准。没有选择控制器时
`ledger` 为 null。原 dev1 可用 `--version` 和关闭工作台后的 `research check-controller --json`。

## 兼容矩阵

下表保留 dev1 至 dev3 的约束，dev4 和 dev5 差异见上节和[验证记录](evidence/P06/coexistence.md)。

| 接口 | 0.1.0.dev1（原运行版）与 dev2、dev3（候选） | 边界 |
|---|---|---|
| Python、控制器、浏览器 | Python ≥3.11，包内控制器和静态页面同版 | 无独立控制服务。切换时关闭原页面，重新配对，同一根只开一个工作台 |
| SQLite 与记录 | `user_version=1`，DELETE 日志模式，沿用旧表与约束 | 无迁移。dev2 拒绝未知结构、误用的零版本库、失去唯一键或已使用表的异常库。历史早期可选表的读取与安装预检分开 |
| CLI | JSON 外层 `schema_version=1`，原命令保留 | dev2 新增 `research capabilities`、安装器可选控制根短指纹。dev3 增加 `research files`、仪表板项目归属和预留明细 |
| MCP | 静态 2、共享最多 22、受托 5，沿用原协商和工具契约 | 清单由各模式生成，`typed_contract` 覆盖完整类型化输入输出，受托上限按四项计算。实际可选项可更少，不叠加授权 |
| Runner 与引导 | p02.1、p03.1、research-3.1，原协议 1、2、3 | 包内逐字节复核，不自动升级、降级或重投。仍须验证原部署、节点与挂载 |
| 源码、计划和授权 | 原冻结文件与 v3 清单、提交摘要、单次审批、共享 v1/v2、reviewed-cpu-1 | 不改旧许可或重新发放，原消费和撤销有效。未确认状态保留预留 |
| 指标、产物与检查点 | 原 metrics 解析、封存文件身份与摘要、可选 `labmoor_checkpoints_v1` | 索引不能证明已取回，生成端摘要缺失时不能证明首次读取前的内容 |
| 传输与同步 | 原日志分段游标、object-1、同步意向 v1 | 每段 ≤32 MiB，单对象 ≤16 GiB，最多 16 段一次审批。续传要重审同一来源，不自动续训 |

## 操作员切换清单

1. 在维护窗口记录原包版本、启动器和工作台显示的控制根指纹，核对未决请求、预留、
   授权和最新回执。结束所有本机写操作，关闭原工作台，协调共享客户端。保留旧安装。
   沿用原应用登记的绝对路径及写法。Windows 长文件名与短文件名可能指向同一目录，
   历史批准仍绑定原路径。出现 `APPROVAL_RECORD` 时先核对路径、操作者和批准记录。
   参见[旧预算台账复现](evidence/P05/storage-upgrade.md)。
   先用旧环境执行 `research check-controller --json` 和 `research verify --json`，
   按[备份说明](23-research-workbench.md#升级前导出可信记录)核对可备份条件。
2. 仅在确认兼容和有权切换时，把下列变量设为已核实的值。应用目录必须尚不存在。

```powershell
python -I -B -X utf8 tools/install-local.py --wheel $Wheel --sha256 $Digest --app $NewApp --home $OriginalStore --expect-controller $OriginalTag
if ($LASTEXITCODE) { throw 'Installation stopped' }
$NewPy = Join-Path $NewApp 'Scripts/python.exe'
& $NewPy -I -B -X utf8 (Join-Path $NewApp 'workbench.py') --check
& $NewPy -I -B -m labmoor --home $OriginalStore research verify --json
```

3. 指纹不符时不会创建新绑定和启动器，可能留下未启用的新应用目录。遇到
   `LEDGER_SCHEMA`、`LEDGER_VERSION`、`LEDGER_MISSING` 或历史不一致时保留现场，
   勿手动改版本号、改表、删旁文件或重新初始化。结构检查不防同账号恶意替换或整库回滚。
4. 只有原身份与检查均通过才从新应用打开原控制根。重新核对历史、预留和同步边界。
   若需退回，关闭新工作台和相关客户端，保留最新台账，原包只处理其支持且已验证
   的记录。不要将旧备份写回以撤销新操作。未知非零版本须停止旧写者并另行审查。
