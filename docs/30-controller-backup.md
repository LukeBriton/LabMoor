# 本机 CPU 控制器的停机备份和异地恢复

适用 dev33 的[离线维护](adr/0059-offline-maintenance.md)、
[排程历史](adr/0062-controller-scheduling.md)、
[单计划授权](adr/0064-approved-plan-grant.md)、[单份报告授权](adr/0067-frozen-report-access.md)和
[送审记录](34-plan-review.md)、[参数模板](35-grid-templates.md)、[计划观察](38-plan-watch.md)、[分轮搜索](41-bounded-racing.md)及[搜索观察](43-race-observation.md)。仅处理
`controller/1`、`local-cpu` 根。SSH 研究台账、远端 Runner、原工作台和其他
项目仍按[共存指南](26-version-coexistence.md)管理。备份是含项目名称、合成训练
源码、指标、检查点和历史标识的私有明文文件。不要上传、提交或放进共享目录。

| 原根 | 直接启动 | dev33 停机导出 | dev33 恢复 |
|---|---|---|---|
| dev7，8001 | 仅 dev7 | 支持 | 新建 8011，保留历史，旧检查点缺少运行环境凭证 |
| dev8，8002 | 兼容的 dev8 | 支持 | 新建 8011，保留续算来源、检查点和报告 |
| dev9，8003 | 兼容的 dev9 | 支持 | 新建 8011，另保留逐项排程的历史 |
| dev10，8004 | 兼容的 dev10 | 支持 | 新建 8011，另保留单计划授权记录，旧授权全部失效 |
| dev11 和 dev12，8005 | 两个兼容版本 | 支持 | 新建 8011，保留导入资料及原始片段，未完成的接收暂停 |
| dev13 和 dev14，8006 | 两个兼容版本 | 支持 | 新建 8011，保留报告绑定和历史签发证据，授权关闭 |
| dev15，8007 | 仅 dev15 | 支持 | 新建 8011，保留送审与关闭决定，未消费批准须重审 |
| dev16 和 dev17，8008 | 两个兼容版本 | 支持 | 新建 8011，保留模板名称、版本和计划引用，重新核对审批 |
| dev18 至 dev20，8009 | 三个兼容版本 | 支持 | 新建 8011，保留观察授权历史，撤销原授权 |
| dev21 和 dev22，8010 | 两个兼容版本 | 支持 | 新建 8011，保留逐轮记录，未结束的搜索转为 RETIRED |
| dev23 至 dev33，8011 | 同结构，先停机 | 支持 | 新建 8011，保留单搜索授权的绑定历史，撤销原授权 |
| 其他模式或未知 schema | 本流程拒绝 | 拒绝 | 拒绝 |

**同一根切换仅适用于有明确兼容证据的构建**，例如 dev11 与 dev12 同为 8005，
dev13 与 dev14 同为 8006，dev16 与 dev17 同为 8008，dev18 至 dev20 同为 8009，dev21 与 dev22 同为 8010，dev23 至 dev33 同为 8011。由 8001 至 8010 升级到 8011 请走新根恢复。
以下同根绑定方法仅用于兼容版本之间切换。先用原应用确认停机，保存备份，
再在新目录安装应用，传 `--local-cpu --home $Root --expect-controller $Tag`，
其中 `$Tag` 是原根已独立核对的 16 位标识。不要传 `--initialize`。
同一根保留原队列、未消费审批、授权及原有期限。若要重建身份并关闭旧授权，
请用下文的**新根恢复**。无论哪种方式，先停原服务，避免两边同时派发。

## 一次维护窗口

1. 确认原应用和控制器身份，安排好运行中的工作。暂停派发后仍可能有正在运行的任务。
   用原版本核对终态、停机并确认 `STOPPED`。仅关闭浏览器或处于 `PAUSED` 仍不能导出。
2. 准备操作者独享的本地目录。Windows 须按继承的 ACL 核对访问权，Unix 父目录须由
   当前用户拥有且不向组或其他用户开放。不要使用符号链接、联接点、硬链接、UNC
   或其他控制器和应用内部的路径。归档文件和恢复目标必须原先不存在。
3. 使用已核对的 dev33 运行维护命令。可先按[隔离安装步骤](27-local-controller.md)
   将 dev33 安装到全新应用并初始化空的练习根。维护命令逐次指定真实操作目标，
   不会改写应用绑定。以下 PowerShell 示例中的相对路径须替换为本次批准的隔离路径。

```powershell
$Old = ".\PreviousApp\Scripts\python.exe"
$New = ".\CandidateApp\Scripts\python.exe"
$Root = ".\PreviousController"
$File = ".\Private\study.lmb"
$Target = ".\Private\RecoveredController"
& $Old -I -B -m labmoor controller --home $Root status
# 仅在原服务在线且确认可停机时执行下一行。
& $Old -I -B -m labmoor controller --home $Root stop
& $Old -I -B -m labmoor controller --home $Root status
& $New -I -B -m labmoor controller --home $Root doctor
& $New -I -B -m labmoor controller --home $Root backup --output $File
```

旧根的 `doctor` 输出中，`status.service` 为 `OFFLINE_ONLY` 表示只能离线检查和导出。
核对 `ledger.schema` 与 `ledger.service`，后者须为 `STOPPED`。dev33 不能启动
8001 至 8010 的根，dev7 至 dev22 也不能启动已恢复的 8011 根。此流程不在原目录升级。

单独保管成功结果中的 `sha256`、`schema`、`controller_tag` 和 `counts`。
核对约定来源后再输入完整的 64 位小写摘要。仅根据待恢复文件重新计算的摘要
不能证明它来自可信的原控制器。任一步返回非零均应停止并核对原因。

```powershell
$Pin = Read-Host "Reviewed archive SHA-256"
& $New -I -B -m labmoor controller verify-backup --file $File --sha256 $Pin
& $New -I -B -m labmoor controller --home $Target restore --file $File --sha256 $Pin --dry-run
```

`verify-backup` 不需要原控制器。预演会在临时目录创建新身份、执行所需的 schema
升级、撤销与审计，再清理临时目录。核对 `source_controller_tag`、`source_schema`、
`counts`、`blocked`、`reset_approvals` 和 `revoked`。预演不会留下目标。
确认后单独运行恢复，再核对新根。受信 Linux 环境用相应应用的 `bin/python` 执行
相同的 `-I -B -m labmoor` 参数。

```powershell
& $New -I -B -m labmoor controller --home $Target restore --file $File --sha256 $Pin
& $New -I -B -m labmoor controller --home $Target doctor
& $New -I -B -m labmoor controller --home $Target start
& $New -I -B -m labmoor controller --home $Target health
& $New -I -B -m labmoor controller --home $Target tasks
& $New -I -B -m labmoor controller --home $Target tasks --state BLOCKED
& $New -I -B -m labmoor controller --home $Target plans
& $New -I -B -m labmoor controller --home $Target grants
& $New -I -B -m labmoor controller --home $Target reports
& $New -I -B -m labmoor controller --home $Target stop
```

要把启动器绑定到恢复结果，使用已独立核对的 dev33 wheel 和全新应用目录，
传入恢复成功结果的 **新** 16 位 `controller_tag`。沿用[安装检查](27-local-controller.md)
的 `--local-cpu --expect-controller`，不要使用 `--initialize` 或编辑原绑定。
恢复、启动和恢复派发分别需要显式操作。先复核研究内容和权限再决定是否 `resume`。

## 恢复后的含义

- 服务停止，新根模式为 `PAUSED`。生成当前操作者的新身份和密钥。所有旧共享撤销，
  需要重新签发。配对、启动参数、锁、原始目录绑定、凭据及其指纹均不在包内。
  本机客户端的幂等请求缓存按控制器身份隔离。新根不继承旧响应，不得盲目重放旧请求。
- 保留原计划、Run、Attempt、已消费审批、任务进度、事件和已保存报告。
  记录 `RESTORED` 事件及原控制器 ID、完整备份摘要。已核验的报告可重新导出
  JSON 和 CSV。此前的导出目录不会随包复制。
- 8011 的 `race` 授权保留 `search` 中的搜索标识和方案摘要。原访问已撤销，可对恢复后的历史逐项重新授权。
- 8010 和 8011 保留每项搜索对应的计划、预算、晋级依据和结束原因。导出前核对 `races`、
  `active_races`、`race_rounds`。预演和恢复时 `retired_races` 应与原备份的
  `active_races` 相同。旧版备份没有这些搜索，退役数为 0。新根不会继续自动晋级。
- 8009 至 8011 的 `watch` 保留原目标、计划和撤销记录。原凭据不可用，必要时重新核对并单独签发。
- 8008 至 8011 的模板和版本数应与备份相同。变体引用创建时选中的版本和当时的最新版，恢复后仍须单独批准。
- 8007 至 8011 的 `REQUESTED` 保持已送审，`DECLINED` 与 `WITHDRAWN` 保持关闭。送审目的和
  关闭原因保留在事件与决定记录中。请求重试缓存和受托方访问权不转移。
- 未消费的批准退回 `DRAFT`，待领取任务变为 `BLOCKED / RESTORED_REVIEW_REQUIRED`。
  已消费的计划不能再次消费。需要运行的工作须用当前受信程序和环境重新审查、批准。
- [按步比较](33-measurement-comparison.md)导出的 JSON、CSV 不随备份转移。
  需要时在新根选择恢复的两份原件，核对后重新导出。
- 从 8005 至 8011 恢复时，[指标文件](32-local-measurements.md)的所有已接收字节、
  标签、分段记录及 READY 摘要均在明文备份内，含取消时已经接收的前缀。
  清单 counts 中 series 为项数，series_bytes 与 series_reserved 分别是已收和
  尚需接收的字节数。series_paused 在恢复后包括原先正在接收的记录，
  需要人工重选完整文件。series_queued 等待全局恢复调度后核验。
  series_ready 可直接核对。前四代原根的清单没有这些字段。
- 从 8004 至 8011 恢复时，`grants` 中原 `submit` 角色的 `revoked` 须有时间戳。
  `permit` 保留原计划 ID、摘要、审批到期时间和审批事件号，供核对授权范围。
  新批准不会激活旧授权。如需委托入队，核对新审批和项目内其他共享后再单独授权。
  从 8001 至 8003 恢复不会为历史计划补发 `submit`。
- 从 8006 至 8011 恢复时，`report` 角色的 `snapshot` 保留报告 ID 和摘要。原凭据不转移。
  新根用 `grants --limit 20` 分页核对撤销记录。重新核对原报告范围后才能另行签发。
- 旧排队项包括逐项暂缓和等待依赖的任务。恢复后 `health.queue.pending` 为零。
  对原暂缓任务查看 `task --task TASK_ID`，原始 `priority` 仍来自审批，
  `dispatch.priority`、`dispatch.revision`、`dispatch.changed` 显示最后一次排程。当前状态为终态，
  `dispatch.held` 为假。用 `events --milestones` 分页核对原来的 `SCHEDULE` 事件。
  再次备份并恢复不会重新派发这些任务，也不会重用原请求的回执。
- dev7 缺少运行环境证据，旧结果可核对，另存报告会标记 `LEGACY_EVIDENCE`，
  旧检查点不能直接续算。dev8 及以后的终态任务，只有原程序、运行环境和检查点
  通过核对才可[另批续算](29-local-experiment.md)。续算沿用历史轮次，产生新的
  计划、Run 和 Attempt。程序或环境不匹配时保留历史，另建当前版本的实验。
  恢复过程不执行包内源码，也不会把旧记录改写成新版子进程的执行结果。
- 原根仍保留原有权限、待办和历史。恢复后不要同时在两侧推进同一项研究。
  切回前先停新服务并单独保留新根的记录，再用原应用确认旧根状态。
  两侧历史不会自动合并。禁止手改版本号、覆盖还原或把新库交回旧写者。

## 文件与故障边界

`local-backup-1` 包含至多 16 KiB 的规范 JSON 清单和至多 128 MiB 的独立 SQLite
快照，不压缩。原数据库也受 128 MiB 限制。清单包含范围、完成标志、导出构建摘要、
UTC、来源身份、排除项、各类计数以及快照字节数和摘要。只按已知表结构复制逻辑行，
不复制空闲页。导出、独立核验、预演和恢复都需要私有临时空间，建议预留数倍库大小。

| 情形 | 应对 |
|---|---|
| `CONTROLLER_BUSY` | 核对原服务、运行记录和正常停机结果。残留实例、未结束任务或 SQLite 辅助文件需要原版本先处理。不要手动删锁或辅助文件 |
| `BACKUP_DIGEST`、`BACKUP_FORMAT`、`BACKUP_INVALID` 或审计错误 | 保留原件，从已核对的来源重新取得完整包和独立摘要 |
| `INCOMPATIBLE` | 核对应用和 schema，使用兼容的旧版停机，再用 dev33 离线导出 |
| `BACKUP_OVERLAP`、`ROOT_EXISTS`、`BACKUP_EXISTS` | 选择不重叠的新路径，保留已有内容 |
| `BACKUP_LIMIT`、`BACKUP_IO` | 核对大小、权限及空间，保留原库，确认后用新路径重试 |

持有协作写锁时只读原台账与配置。首次维护从未启动过的根时，锁机制可能创建
`research` 目录及空的 `writer.lock`。导出前检查原操作凭据与未撤销共享的指纹。
原库损伤、凭据不符或活动实例均应阻止导出。发布时独占新建目标，最后写入控制器
配置。若断电或写满导致路径已占用，保留现场并换新目录。协作锁无法抵御同账号
进程或管理员干预，离线摘要也不能证明备份之后没有发生新决策。

## 本地回归

### dev29 候选

dev28 构建提交 `373a4ee`，wheel SHA-256 为
`0a944fc6d35bc5ce1984f9b8b22ee6d03ee30d4c10e9ffc544aad03b9fb591a0`。用带 pip 的本机隔离解释器，
将 `$PreviousWheel` 指向该文件，`$Wheel` 和 `$Sha` 指向独立核对的 dev29 文件及其摘要。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev28-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

保留旧应用，分别复核旧根停机状态和恢复后的新根。研究应用新增的前台回访入口不参与 CPU 状态迁移。

### dev28 候选

dev27 构建提交 `8d45e0e`，wheel SHA-256 为
`7cbebd201169a338f445696e346dbd865885d63f24d89ef4109a506a995bb169`。用带 pip 的本机隔离解释器，
将 `$PreviousWheel` 指向该文件，`$Wheel` 和 `$Sha` 指向独立核对的 dev28 文件及其摘要。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev27-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

保留 dev27 的选步证据、原搜索状态和报告。研究 v1 的历史报告只读回查不改动旧根。核对独立恢复和同结构回退。

### dev27 候选

dev26 构建提交 `ad2568e`，wheel SHA-256 为
`c7a1ede42408897215044aa29630dab327106e0c5b1db6dc2265c01d61443cc3`。用带 pip 的本机隔离解释器，
将 `$PreviousWheel` 指向该文件，`$Wheel` 和 `$Sha` 指向独立核对的 dev27 文件及其摘要。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev26-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

同结构 8011 先停机备份，在新目录恢复。来源文件和测量沿用原有格式，验证选步仅使用明确的共同步数。

### dev26 候选

dev25 构建提交 `4a7d254`，wheel SHA-256 为
`a4d1604978e69a85d2c0039dda04e61effb8cde67fb42742d7c726ec89af24eb`。用带 pip 的本机隔离解释器，
将 `$PreviousWheel` 指向该文件，`$Wheel` 和 `$Sha` 指向独立核对的 dev26 文件及其摘要。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev25-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

dev25 和 dev26 的本机合成根均为 8011。先停机备份。dev25 可读已接收的标准 JSONL 和普通历史，回退前请另存 [TensorBoard 转换](46-tensorboard-scalars.md)的原事件文件、映射与索引，保留原研究根。

### dev25 候选

dev24 构建提交 `3a639d8`，wheel SHA-256 为
`cf592dbcf045003c39b2d7df1d0fe1cba3fbdc816e47e010d0945cf15205c65a`。用带 pip 的本机隔离解释器，
将 `$PreviousWheel` 指向该文件，`$Wheel` 和 `$Sha` 指向独立核对的 dev25 文件及其摘要。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev24-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

dev24 与 dev25 的本机合成根均为 8011。先停机备份，确认恢复结果后再切换。此命令验证合成控制器。研究 v1 的[参数矩阵](45-research-matrix.md)由原单项草稿组成，回退后需逐份核对。

### dev24 候选

dev23 构建提交 `c483e27`，wheel SHA-256 为
`449b90899fed321afe5dc7fd7e48b4acbbd04c07cee408d245bf7a9d708b5998`。用带 pip 的本机隔离解释器，
将 `$PreviousWheel` 指向该文件，`$Wheel` 和 `$Sha` 指向独立核对的 dev24 文件及其摘要。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev23-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

同为 8011。工作台文件预检只保留在当前进程。切换应用前保存两份转换文件和必要的核对摘要，停机后重新预检。已批准导入的记录按原台账恢复。

### dev23 候选

dev22 构建提交 `c7417c1`，wheel SHA-256 为
`e7346f1c605a338754417905bd4837f8989ab57c26466d0c5e8774bfb281c517`。用带 pip 的本机隔离解释器，
将 `$PreviousWheel` 指向该文件，`$Wheel` 和 `$Sha` 指向独立核对的 dev23 文件及其摘要。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev22-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

dev22 的 8010 只能在停机后备份，恢复到另一个 8011 根。旧应用应继续拒绝该根。
使用 dev21 原 wheel 再跑下节的 `check-race-switch.py`，将候选换为 dev23，
检查未完成搜索退役、暂缓任务阻塞、授权撤销和历史训练点不变。

### dev22 候选

dev21 的构建提交是 `4ba411c`，wheel SHA-256 为
`62415d2444381fa679697d9ebbd9378d949308a8e4ce0d8714eaa8b8d603006a`。用带 pip 的
隔离解释器 `$TestPython`，传入此文件 `$PreviousWheel` 和独立核对的 dev22
wheel 与摘要。两版可在原服务停机后复用 8010。切换不延长现存搜索期限，
若恢复到新根则未完成搜索退役，排队任务仍需重审。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev21-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
& $TestPython -I -B tools/check-race-switch.py --dev21-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

第二个命令在临时根预先运行两次相同方案，分别保留已结束和待晋级的搜索，
另留一项暂缓任务、一份未消费审批和两项授权。同结构切换须保留原来的截止时间，
仅能追加余下的轮次。另在新根恢复时，待晋级搜索转为 `RETIRED`，暂缓任务
转为 `BLOCKED`，原审批回到草稿，旧授权撤销。回退检查使用原 dev21 和隔离的副本。

### dev21 候选

dev20 的构建提交是 `19f3335`，wheel SHA-256 为
`98839dc45ea43165154732cf1d326c4674d17bfd9b02bd8983e34c5c6d33ee41`。
用带 pip 的隔离解释器 `$TestPython` 和已核对的 dev20 文件 `$PreviousWheel`，
配合 dev21 wheel 和独立核对的摘要，检查停机备份、异地恢复和原应用回退。
在单独的临时根上验证新搜索及带未结束搜索的恢复，使用已安装候选的 `$Python`。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev20-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
& $Python -I -B tools/check-racing.py --require-wheel
```

### dev20 候选

dev19 的构建提交是 `2adfc31`，wheel SHA-256 为
`a0dbde5c60fd5cfb6076dcc95c3a498be81e186735d83398652eddcf502c59c3`。
用带 pip 的隔离解释器 `$TestPython` 和已核对的 dev19 文件 `$PreviousWheel`，
配合 dev20 wheel 和独立核对的摘要。在临时合成根中验证停机切换与新根恢复。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev19-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

恢复后[比较方案与证据](40-measurement-cohorts.md)需从另存的文件重新载入，原始指标随备份保留。
可用 `series-cohort --verify` 核对这些资料与原结果是否一致。

### dev19 候选

使用由 `69ad44d` 构建的 dev18 wheel，SHA-256 为
`3e2241f88e37e72b4c2365bb39b0ff3fcd0bda07179928a43b89efec534e40ef`。
`$TestPython` 为带 pip 的隔离解释器，`$PreviousWheel` 指该 dev18 文件。
用独立核对的 dev19 文件与摘要运行下列命令。它在临时合成根内验证双向停机切换、
观察角色绑定、未消费审批、备份恢复和旧应用读取。命令不接收实际控制根。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev18-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

### dev18 候选

原 dev17 安装使用 8008。核对 wheel 来自 `0083213`，摘要为
`f9a871362585dc9dbfcfa6f248639a023d9cab47a48233240555a24e5e08272e`。
`$TestPython` 指带 pip 的隔离解释器，`$PreviousWheel` 指此 dev17 文件。
用已独立核对的 dev18 wheel 和发布摘要验证升级、隔离恢复和旧应用回退。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev17-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

再次备份恢复时，对照 `watch` 的目标、撤销记录和阻塞任务，原授权不再可用。
下方各节为对应历史提交的脚本与行为。复跑同根切换需取对应旧版工具。

### dev17 候选

在支持 pip 的隔离 Python 下，使用下列命令检查同根双向切换与新根恢复。
先独立核对 dev16 的 wheel 摘要
`5d62c329a1a9346471815c4837ba08c3616aec93d7d89ac229a3d2aac5e4fcc8`。
将路径和 dev17 的独立发布摘要赋给对应变量。

```powershell
& $TestPython -I -B tools/check-controller-upgrade.py --dev16-wheel $PreviousWheel --candidate-wheel $Wheel --candidate-sha256 $Sha
```

两次切换都先停原服务。旧服务不支持筛选，切回后仍能查原始报告、暂缓任务和历史版本。
恢复到新根时，检查原模板及其引用、暂停状态、授权关闭和审批重审。
[筛选 JSON](36-report-screening.md) 和 [Trainer 原件与转换索引](37-trainer-history.md)
由操作员单独保管。它们不随控制根备份。

### dev16 候选

参见[回退到旧版本](26-version-coexistence.md#回退到旧版本)。核对前向恢复后，
脚本还会验证旧版拒绝较新控制根、旧应用重启和新实验，随后停机再切回 dev16。
dev8 起另测拒绝 8008 备份，dev15 另测原结构备份回退。所有写入限本次合成夹具。

使用含 pip 的 Python，变量指向已独立核对的旧版 wheel。可选一个或多个原版本。
工具核对下表的固定摘要，只在私有临时目录安装、初始化并运行合成实验。
默认后继是当前源码的一次性副本。验证已安装的后继时指定其 wheel 和独立摘要，
工具会另建应用并核对与恢复后新根的绑定。全程无需连接包索引或研究服务器。

| 构建 | SHA-256 |
|---|---|
| dev7，`55f5638` | `f5d839dac04642d8e3d8eedc145e8ba685d51ec59c277578327b683ae4851d9c` |
| dev8，`cbab8b8` | `b4d57648ed6f7cb33a7e55cfa1c3bb66d86a9b9969018d2f37415345d993bddd` |
| dev9，`6e17dc9` | `e1129cdeae9fc5e79522d0d968eff377d86e2ce673be2bdf725e8ab9fa39d9c5` |
| dev10，`5865865` | `de3693638bfa6e9d352ad1b130c327c0752ed99e6107de9ea1ddd2e2e7b02a2b` |
| dev11，`fe8d803` | `950c99dc76302f79d0849072b82094a8b7022d516b445598ae5d8e1282ce20d4` |
| dev12，`6ce856d` | `8b34dbfe17c89590910bf90604988a527ac457ba8d0c77bd7e28005746d65983` |
| dev13，`2d16e67` | `7b2398603c508daebdc4bf6ada2772b9b832a167a218fed457aeefdcaaf6f8f0` |
| dev14，`0d90a27` | `3752d006446a3331b9222d558770b6de6ff7a44d927393aeb8f25c79a01a0b03` |
| dev15，`2ba4617` | `c9ea660577efdbc8ae76c0f47cb9c78c5971641db6d7bfb4737ea51b409f2cbb` |

```powershell
python -I -B -m pytest -q -p no:cacheprovider tests/test_controller_backup.py tests/test_controller_upgrade_history.py
$Sources = @("--dev7-wheel", $Dev7Wheel, "--dev8-wheel", $Dev8Wheel, "--dev9-wheel", $Dev9Wheel, "--dev10-wheel", $Dev10Wheel, "--dev11-wheel", $Dev11Wheel, "--dev12-wheel", $Dev12Wheel, "--dev13-wheel", $Dev13Wheel, "--dev14-wheel", $Dev14Wheel, "--dev15-wheel", $Dev15Wheel)
python -I -B tools/check-controller-upgrade.py @Sources
python -I -B tools/check-controller-upgrade.py @Sources --candidate-wheel $Dev16Wheel --candidate-sha256 $Dev16Sha256
```

dev7 至 dev15 转到 dev16 均需新根恢复。完成一次恢复后，在已升级的新根另存送审、
拒绝和撤回三个决定，另存两版模板并用第一版生成变体，再停机导出、预演并恢复至第三个目录。原权限须失效。
[dev14 的互测](evidence/P09/dev14.md)另含 dev13 和 dev14 同根停机双向切换。
从有指标资料的版本转入新根时，用恢复的两个数据片段核对 512 行按步比较，
另核对 49,152 字节原始片段经二次恢复、显式续传和导出。单份报告绑定保留历史，
旧凭据和访问权均不迁移。dev11 与 dev12 的同结构测试仍可使用固定摘要两端重跑。
再次恢复须核对所有上传状态、
已收和预留字节、暂停修订号、重选续传和原文件导出。

### dev10 既有记录

备份和历史测试在 Windows 通过 38 项，跳过 1 项 Unix 专用检查，在非 root WSL 通过 39 项。
Windows 和非 root WSL 分别用实际 dev7、dev8、dev9 安装升级到 dev10 源码版，
共六次通过。验证 dev10 wheel 时只传 dev7、dev8 和 dev9 三个旧包。

- 每条路径都恢复两次，分别逐行核对原计划内容、任务身份、检查点、指标、封存报告、
  排程和原事件。报告 JSON、CSV 再次导出逐字节相同。dev7 的报告是在恢复后
  首次保存，保留 `LEGACY_EVIDENCE`。dev8 和 dev9 的报告在升级前封存，
  三轮实验在原版续到五轮，恢复后另批续到七轮，先前轮次的指标保持相同。
- dev9 中已暂缓的任务恢复后被阻断，排程优先级、修订号和时间保留。
  升级前一次和升级后三次排程决定均可查。dev7 和 dev8 仅有升级后的三次排程。
- 再次恢复时，另行签发的 `submit` 已撤销，`grant_plans` 绑定逐行相同，
  未消费审批退回草稿，直接入队被拒绝，请求缓存为空。

### dev9 既有记录

```powershell
python -B -m pytest -q tests/test_controller_backup.py tests/test_controller_upgrade_history.py
python -I -B tools/check-controller-upgrade.py --dev7-wheel $Dev7Wheel --dev8-wheel $Dev8Wheel --candidate-wheel $Dev9Wheel --candidate-sha256 $Dev9Sha256
```

第一项在 Windows 38 项通过，1 项 Unix 专用检查跳过，非 root WSL 39 项通过。
新增的[历史测试](../tests/test_controller_upgrade_history.py)在临时目录重建旧表结构，
核对 8002 的报告、已完成和排队中的续算，以及 8003 的暂缓、释放、依赖与再次恢复。
两次恢复都逐行核对排程、已消费计划、逐轮数据、报告和原事件，旧任务无自动派发。

当时在 Windows 以实际 dev7 和 dev8 安装分别迁移到 dev9 源码版，均已通过。
用上表固定的 dev9 wheel 和摘要按第二条命令在非 root WSL 复测，两条安装包路径均通过。
工具再次核对文件摘要，验证新旧服务双向拒绝启动不兼容的根。两次恢复都核对原根
文件摘要、空白预演目标、已有目标拒绝覆盖及恢复后暂停。相同训练程序和运行环境下，
dev8 的 3 轮任务先在原版续到 5 轮，恢复后经新批准续到 7 轮。原有各轮指标
保持一致。第二次恢复逐字节核对 JSON 与 CSV 报告，逐项核对三次排程决定。

### dev8 既有记录

- `python -B -m pytest -q tests/test_controller_backup.py` 在 Windows 36 项通过、
  1 项 Unix 专用检查跳过，非 root WSL 37 项通过。覆盖审批消费、旧共享撤销、
  续算血缘、报告重导出、活动写者、未结束领取、异常清单、损坏台账、权限和路径冲突。
- `python -I -B tools/check-controller-upgrade.py --dev7-wheel <已核对的旧版wheel>`
  在 Windows 以实际 dev7 安装和 dev8 开发树通过。工具固定核对该 dev7 wheel 的
  SHA-256 `f5d839dac04642d8e3d8eedc145e8ba685d51ec59c277578327b683ae4851d9c`。
  旧库文件摘要保持一致，新旧版本双向拒绝直接启动，恢复后三轮指标和检查点相同，
  另行批准的新任务可完成。该检查使用真实临时本机服务，无生产根或研究服务器。
- 保留 dev7 至 dev8 的安装包回归。只指定 `--dev7-wheel`，把上表 dev8 的
  wheel 和摘要分别传入 `--candidate-wheel` 和 `--candidate-sha256`。
  此路径在 Windows 和非 root WSL 实测通过，恢复为 8002，不包含 8003 的排程。
