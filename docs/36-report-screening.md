# 按共同种子筛选学习率，复核后再做一次实验

适用于 dev17 和 dev18 本机操作员，数据来自一份[封存的内置 CPU 实验报告](31-controller-reports.md)。
想选出值得继续验证的学习率时，先固定一个目标轮次和一个主指标。用同一批种子排序，
再用没参与筛选的种子复验。要比较任意两档在各个种子上的差值和区间，见
[配对比较](31-controller-reports.md#按种子配对比较两种学习率)。

## 在工作台练习

1. 在独立的本机项目中[创建参数网格](27-local-controller.md)，种子 `11, 17, 23`，
   学习率 `0.05, 0.201, 0.203`，目标 2 轮。检查 9 个组合，单独批准并入队。
   等待全部成功后，在比较页只选这 9 项，核对并保存报告。
2. 打开该报告的「自动筛选学习率」。筛选轮数选 2，排序指标选准确率，保留档数填 1。
   先留空复验种子并选择「计算排名」。三个共同种子都应参与统计。
   在随附的内置示例中，0.201 和 0.203 并列第一，下一档排名为 3。
3. 展开逐种子明细，核对每个数值对应的任务。输入两个复验新种子 `31, 37`，
   再算一次。下载筛选 JSON，单独妥善保管，用 `evidence` 和报告摘要标识这次选择。
4. 选择「核对复验草稿」。本例保留两档，乘以两个新种子，共 4 个组合。
   确认项目、轮次、学习率、种子和优先级后才选择「确认创建草稿」。
   取消或只计算排名都不会创建任务。草稿仍需单独审批和入队。
5. 复验结束后，对这 4 项另存报告。先查看复验结果，再决定是否改动后续实验。
   两批的种子不同，分别报告结果。保留原报告、筛选 JSON、新计划编号和复验报告编号。
   新草稿不会永久绑定筛选请求。

## 命令行复核

接续[报告命令行示例](31-controller-reports.md#命令行复核)，使用其中的
`Invoke-LabMoorLocalReport` 和已核对的 `$Report`。CLI 的学习率单位为千分之一，
例如 `201` 表示 `0.201`。复验种子是可选参数。

```powershell
$Study = Invoke-LabMoorLocalReport report-screen --report $Report.id --epochs 2 --metric accuracy --top 1 --seeds 31 37
$Screen = $Study.screen
$Screen | Select-Object report_sha256, input_sha256, evidence, n, missing, ignored, warnings, blocker
$Screen.groups | Format-Table rate, rank, mean, stdev, selected
$Screen.groups | ForEach-Object { $_.values | Format-Table seed, task, value, reason }
$Screen.proposal | ConvertTo-Json -Depth 5
```

确认要创建草稿后，另行执行下列命令。记录请求号，响应不确定时先核对计划，
用同一参数和请求号查回原决定。

```powershell
if ($Screen.blocker -or -not $Screen.proposal) { throw 'Check screening evidence' }
if ($Screen.report_sha256 -ne $Report.sha256) { throw 'Check report' }
$Proposal = $Screen.proposal
$Rates = @($Proposal.rates)
$Seeds = @($Proposal.seeds)
$Decision = [guid]::NewGuid().ToString('N')
$Decision
$Draft = Invoke-LabMoorLocalReport draft --project $Proposal.project --rates @Rates --seeds @Seeds --epochs $Proposal.epochs --priority $Proposal.priority --request $Decision
$Draft.plan | ConvertTo-Json -Depth 8
```

## 怎样读排名

- `val_loss` 越小越好，`accuracy`、`f1` 和 `uar` 越大越好。比较最终轮值，
  不挑历史最优轮。使用未舍入的均值排序，截止位完全相等时全部保留。
- `used_seeds` 是所选轮数每一档都有可核验直接成功任务的种子交集。
  `n` 是交集大小，`missing` 是并集中其余种子数，`ignored` 是其他轮数的任务数。
  表中可见的单个数值仍可能因另一档缺失而未计入均值。标准差为样本标准差。
- 缺格、未成功、续算和无法核验运行时都在明细中标记。混用不同运行时则拒绝计算。
  少于两档或少于两个共同种子时不排名。不要通过补零、删掉失败项或反复更换主指标
  让某一档胜出。共同种子过少或失败集中于某档时，先检查实验设计和失败原因。
- `SCREEN_NEW_SEEDS` 表示还没有提供复验种子。`SCREEN_REUSED` 表示与报告中
  任一轮数的种子重复。只检查这一份报告的范围，项目其他实验请另行核对。
  复验可选 1–8 个互异种子，取值 0–999999。
- `SCREEN_GRID` 表示保留并列后超过 4 档或 16 个组合，无法给出单份草稿。
  可缩减新种子数或调整实验设计。`SCREEN_RUNTIME` 表示当前程序或运行时与旧报告
  不符，仍可查看排名。详见 [ADR-0071](adr/0071-report-screening.md)。

排名只供探索。新种子可考察初始化等随机因素，仍然使用同一个内置验证集，无法消除
反复筛选带来的偏差。请另行设计独立评估。导入的 CSV、JSONL 和
[Trainer 指标](37-trainer-history.md)可按步比较，不能直接作为本页的训练证据。
