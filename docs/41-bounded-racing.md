# 在预算内分轮搜索学习率

用两个随机种子试四档学习率。先各训练 1 个 epoch，只让表现较好的两档进入第二轮，最后让一档训练到 5 个 epoch。三轮全部完成时共用 30 个 epoch。若把八个组合都直接训到 5 个 epoch，则要用 40 个。节省的代价是早期落后的配置不会再参加后面的比较。

本章适用 dev21 至 dev33 候选的本机 CPU 控制器，格式为 `local-race-1`。仅操作员可审阅、批准和关闭搜索。从 dev23 起可另行[授权观察一次搜索](43-race-observation.md)。练习用[内置分类实验](29-local-experiment.md)和固定合成数据，不接收用户脚本、模型或文件路径，也不派发到研究服务器或 GPU。

## 在工作台运行

1. 按[本机控制器指南](27-local-controller.md)启动独立安装。在「项目登记」创建或确认一个本机合成项目。检查调度是否正在运行，以及队列里是否已有较长的任务。
2. 打开「分轮搜索」，在「登记项目」选中原项目。按下表填写「新建学习率搜索」，点「预览搜索预算」。预览只读，可以反复调整。
3. 在「预算预览」核对三轮最多 8、4、2 项，累计最多 14 项、30 个 epoch。展开「核对控制器、程序与审批摘要」，比对项目和控制器 ID、内置程序、运行环境、方案 SHA-256。若有一项不符合预期，先停止操作。
4. 愿意承担全部预算时才点「核对并批准」。再看一次目标、期限和自动入队条件，勾选确认后点「批准并启动」。首轮立即入队。控制器可以在本次批准范围内自动追加后续轮次，无需再为这些计划手动入队。
5. 在搜索详情中记下搜索 ID 和授权截止时间。点「刷新」或「跟踪 2 分钟」。展开「复核原方案与预算」对照原审批，逐轮点「原计划」或展开「按种子查看」进入任务详情，核对末轮指标与曲线。
6. 关闭浏览器后，运行中的服务仍可继续推进。重开同一控制器，回到「分轮搜索」选择原项目，从「最近搜索」按创建时间和搜索 ID 找到记录，点「查看详情」。同一方案可以批准多次，单凭摘要无法辨认是哪一次。

| 工作台字段 | 本例填写 | 自行调整时的约束 |
|---|---|---|
| 随机种子 | `11, 23` | 2–8 个整数，0–999999 |
| 学习率 | `0.025, 0.080, 0.180, 0.350` | 2–4 档，0.001–1，最多三位小数 |
| 各轮训练轮数 | `1, 3, 5` | 2–3 个整数，各在 1–200 内。只有两档学习率时限两轮 |
| 验证集指标 | 验证损失 | `val_loss` 越低越好。准确率 `accuracy`、宏平均 F1 `f1`、各类召回率的等权平均 `uar` 越高越好 |
| 目标值 | 留空 | 验证损失 0–1000，其余指标 0–1，最多三位小数 |

三组列表都要严格升序、无重复。种子数乘初始学习率档数不能超过 16。各轮使用相同的种子和训练验证划分。非末轮保留一半学习率，向上取整。三档起步时可按 3、2、1 档分三轮，也可只做前两轮。

## 看懂预算和期限

每项任务都从头训练，包含前面轮次重复做过的计算。第二轮的 `3` 表示重新训练 3 个 epoch。搜索不续用检查点。

| 搜索轮次 | 学习率档数 × 种子数 | 本轮任务数 | 每项 epoch | 本轮总 epoch | 最多晋级档数 |
|---|---|---|---|---|---|
| 1 | 4 × 2 | 8 | 1 | 8 | 2 |
| 2 | 2 × 2 | 4 | 3 | 12 | 1 |
| 3 | 1 × 2 | 2 | 5 | 10 | 0 |

- **已入队**按整轮上限扣预算。仅首轮入队时，`used_trials` 和 `used_work` 都是 8，即使一项也没跑完。`remaining_trials` 为 6，`remaining_work` 为 22。已结束项数和实际完成的 epoch 另看每轮的 `finished`、`completed_epochs`。
- **单项运行时限**为 120 秒。一次搜索累计上限为 28 项、5600 个 epoch。任务以优先级 5 加入普通队列，和其他项目共享执行位置以及 128 项待处理上限。每个控制根最多同时有 4 份未结束搜索。预览不会预留队列位置。
- **入队期限**为批准后 300 秒，按 `created` 和 `expires` 的 UTC 时间核对，界面另标时区。每一轮都须在截止前入队。排队、暂停和停机期间仍计时，不能续期。到期后已入队的工作仍可运行。提前结束时未入队的预算作废。
- **页面跟踪**只影响自动刷新。跟踪结束、关闭页面或重新配对均不延长授权，也不会关闭搜索。

## 逐轮复算

先看搜索状态 `race.state`，再看每轮的 `decision.outcome`。只有同轮全部任务成功并有完整记录，才按每项最后一个 epoch 的验证指标计算排名。每个种子等权，样本标准差的分母为 `n - 1`。比较使用记录中浮点数的精确均值，排名和目标判断都在四舍五入前进行。

下表是本例在内置程序上逐项计算的参考值，显示到小数点后六位。以实际程序和运行环境摘要对应的原记录为准。三轮都赶在期限内入队、全员成功且未设目标时，预期结果如下。

| 搜索轮次 | 学习率 | 验证损失均值 | 样本标准差 | 名次 |
|---|---|---|---|---|
| 1 | 0.025 | 0.647394 | 0.021422 | 4 |
| 1 | 0.080 | 0.574371 | 0.010002 | 3 |
| 1 | 0.180 | 0.511341 | 0.005968 | 2 |
| 1 | 0.350 | 0.453980 | 0.003665 | 1 |
| 2 | 0.180 | 0.417994 | 0.002000 | 2 |
| 2 | 0.350 | 0.374175 | 0.001217 | 1 |
| 3 | 0.350 | 0.350256 | 0.000426 | 1 |

例如，首轮 0.350 档两个种子的损失约为 0.451389 和 0.456572。请从原任务取全精度数值复算，使用上表或这里的近似值可能造成末位差异。第一轮选中 0.180 和 0.350，第二轮选中 0.350。晋级列表按学习率升序展示，第一项未必排第一。

| 轮次判断 | 解读与下一步 |
|---|---|
| `WAIT` | 还有任务未结束，先看排队、运行或取消请求状态。 |
| `INCOMPLETE` | 已有失败、阻塞、确认取消或中断。整轮不排名、不晋级。其他任务可能仍在运行。 |
| `TARGET_MET` | 最佳组均值已达到或越过目标，含相等。优先检查目标。若另设损失目标 0.440，本例应在第二轮达标，累计入队 12 项、20 个 epoch。 |
| `COMPLETE` | 最后一轮完整结束，未触发目标停止条件。即使设了目标，也可能未达到。 |
| `TIED` | 非末轮晋级线两侧同分，停止追加。并列同名次，后续名次跳过，例如 1、1、3。 |
| `PROMOTE` | 本轮符合晋级条件。检查是否出现下一轮计划，队满、暂停或到期都可能使下一轮未入队。 |

最后一轮只有一档，不能据此断言它在 5 个 epoch 时胜过被淘汰的三档。重复使用同一批种子也不能扩大独立样本量。若要验证选择，可用[历史报告](31-controller-reports.md)保存同轮的可比任务，按[共同种子筛选与复验](36-report-screening.md)另选新种子、重新批准。这里的验证集排名不能证明统计显著性、测试集效果或真实模型的最佳学习率。

## 命令行复核

以下 PowerShell 示例沿用[独立 CLI](27-local-controller.md#独立-cli)的安装布局。在解压目录运行，服务应已启动。若在工作台批准过，只执行只读查询，跳过命令行批准。每段单独核对后执行。若解压目录与默认布局不同，请先将前两行改为已核对的解释器和控制根路径。

```powershell
$Python = (Resolve-Path .\App\Scripts\python.exe).Path
$Root = (Resolve-Path .\Controller).Path
function Invoke-LabMoorRace {
    & $Python -I -B -X utf8 -m labmoor controller --home $Root @args --json
    if ($LASTEXITCODE -ne 0) { throw "LabMoor 请求未确认，请核对原记录" }
}
Invoke-LabMoorRace health
Invoke-LabMoorRace projects
```

在 `health` 输出中核对 `controller` 和 `mode`。确认 `target` 为 `local-cpu`，`schema` 为 `8010` 或 `8011`，`features` 含 `local-race-1`。从 `projects` 取目标项目的完整 `id`。命令行的学习率和目标均为整数千分数，`350` 对应界面 `0.350`。训练轮数和种子按原整数输入。

```powershell
$ProjectId = Read-Host "输入已核对的项目 ID"
Invoke-LabMoorRace races --project $ProjectId --limit 10
Invoke-LabMoorRace race-preview --project $ProjectId --seeds 11 23 --rates 25 80 180 350 --epochs 1 3 5 --metric val_loss
```

`races` 按创建倒序返回 `items`。若 `next` 有值，下一页追加 `--before` 和该整数，每页最多 25 项。核对 `preview.input`、`direction`、`stages`、`max_trials`、`max_work`、`seconds` 和来源摘要。若要改成损失目标 0.440，在预览和启动命令中都加 `--target 440`，重新审阅整份预览。省略目标表示不设阈值。

### 只在决定新建搜索时批准

输入已人工核对的 `preview.digest`，保留本次参数、摘要及请求 ID。请勿把预览直接串接到批准。

```powershell
$Digest = Read-Host "输入已核对的 64 位方案 SHA-256"
$StartRequest = [guid]::NewGuid().ToString("N")
$StartRequest
```

确认允许首轮立即入队和后续自动推进后，单独执行一次。

```powershell
Invoke-LabMoorRace race-start --project $ProjectId --seeds 11 23 --rates 25 80 180 350 --epochs 1 3 5 --metric val_loss --reviewed $Digest --request $StartRequest
```

### 查询当前状态

从启动回执的 `race.id` 或原项目列表的 `items` 选取搜索 ID。搜索、项目、计划、任务和请求各有各的 ID。

```powershell
$RaceId = Read-Host "输入要复核的搜索 ID"
$Snapshot = Invoke-LabMoorRace race --race $RaceId
$Search = ($Snapshot | ConvertFrom-Json).race
if ($Search.project -ne $ProjectId) { throw "搜索不属于刚核对的项目" }
$Search | Format-List id, project, digest, state, revision, expires, used_trials, used_work
foreach ($Round in $Search.rounds) {
    $Round | Format-List index, plan, finished, total, completed_epochs
    $Round.decision | Format-List outcome, selected
    $Round.decision.groups | Format-Table rate, n, mean, stdev, rank
    $Round.trials | Format-Table id, seed, rate, state, epoch, value
}
$After = [long]$Search.revision - 1
Invoke-LabMoorRace events --project $ProjectId --after $After --milestones --limit 1
```

核对 `$Search.preview.digest`、`$Search.plans` 和 `$Search.rounds`。每轮的 `trials` 列出任务、种子、学习率、进度及成功时的末轮指标。用 `decision.groups` 对照表中均值、标准差和名次。表格可能截短数值，输入 `$Snapshot` 可查看原始 JSON。

最后一条命令从当前版本序号的前一项往后读一条。核对 `items[0].seq` 等于这次查询的 `revision`，`kind` 为 `RACE_ROUND`（整轮入队）或 `RACE_ENDED`（结束）。在项目事件中还能看到批准事件 `RACE_STARTED`。事件列表不显示搜索 ID，项目内多份搜索可能交错，始终用详情确认计划归属。

### 可选的手动关闭

仅当确实要阻止后续轮次时，重新查询搜索详情，确认 `state` 仍为 `ACTIVE`，核对已入队的轮次和最新 `race.revision`。该值取自事件序号，不能填搜索轮次。为关闭单独保留新的请求 ID。

```powershell
$Revision = Read-Host "输入刚核对的 race.revision"
$CloseRequest = [guid]::NewGuid().ToString("N")
$CloseRequest
```

确认同一搜索和版本后再执行。若下一轮已入队导致版本改变，请重新查看详情再作决定。

```powershell
Invoke-LabMoorRace race-close --race $RaceId --revision $Revision --request $CloseRequest
```

## 暂停、中止与找回记录

- **只停止这一份搜索**时，在详情点「停止后续分轮」，核实版本后确认。`CLOSED` 会永久停止该搜索的自动晋级。已入队任务如需中止，到任务详情逐项核对后取消。`CANCEL_REQUESTED` 仍在等待确认，只有 `CANCELLED` 表示已取消。
- **全局维护**时，「暂停调度」影响整个控制根，已运行的任务可继续。暂停时仍可批准首轮入队，恢复调度前不会领取任务或追加轮次。「排空队列」拒绝新搜索并停止晋级，处理可执行任务后暂停。遇到 `QUEUE_FULL` 时，首轮无法入队，已有搜索的后续轮次等待空间。遇到 `RACE_LIMIT` 时，先核对现有搜索。用 `Invoke-LabMoorRace diagnostics` 查看 `diagnostics.queue` 中的 `active_races`、`race_limit` 和 `pending`。
- **回执不明**时，工作台可能显示「批准结果待核对」或「关闭结果待核对」。先保存请求 ID、摘要和已有的搜索 ID，查原项目的搜索、任务和事件。只有核实后才点「已人工核对」，这只清除当前标签页的提示。断线不能证明写入失败。切勿换请求 ID 重投。
- **重放原请求**时，仅在同一原根、同一操作者、同一决定和完全相同的参数下复用原请求 ID。否则可能遇到 `REQUEST_CONFLICT`，或因换了 ID 而新建第二份搜索。启动重放返回首轮原始回执，当前状态仍须用 `race` 查询。
- **状态变化**时，`RACE_REVIEW_REQUIRED` 表示需重查预览或轮次版本，`RACE_CLOSED` 表示搜索已结束。`EXPIRED` 或 `INPUT_CHANGED` 表示授权过期或程序、运行环境发生变化，后续工作要重新预览和批准。遇到 `RACE_DAMAGED` 时保留原根和回执，停止追加操作并核对台账。
- **原根重启**前，先看 `status` 和 `doctor`。`UNCONFIRMED` 不能证明服务已退出。确认停机后用原应用启动原根，复核调度模式和原截止时间。既有中断不会自动重投，暂停状态需要明确恢复调度。即使搜索已结束，仍要单独查看在途任务的结果。

## 升级与新根恢复

dev21 和 dev22 使用 8010。同结构切换先停机，审批与搜索期限保持原值。dev23 至 dev33 使用 8011，只能离线检查和导出 8001–8010 的停机旧根。旧应用不能直接启动 8011。按[停机备份和新根恢复流程](30-controller-backup.md)先停原服务，核对备份和独立保存的摘要，使用相应候选在尚不存在的新目录预演、确认恢复。不在原目录升级，不同时启动两边派发。

8010 和 8011 的备份统计包含 `races`、`active_races`、`race_rounds`。核对预演和实际恢复的 `retired_races`，应与备份中的未结束搜索数相同。更早备份没有搜索统计，退役数为 0。

恢复后控制器身份改变，新根保持停机和暂停。历史结果保留。原来仍在进行的搜索标为 `RETIRED`，原排队任务标为 `BLOCKED`，原因是 `RESTORED_REVIEW_REQUIRED`。旧授权和请求缓存不会随恢复继续生效。逐项确认旧记录后，如需新计算，在新根重新预览、独立批准。恢复不会改变原根的搜索期限或自动切换应用绑定。
