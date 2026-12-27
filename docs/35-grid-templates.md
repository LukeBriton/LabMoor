# 用参数模板复现实验设置

适用 dev16 至 dev27 本机 CPU 控制器，SQLite 结构 8008 至 8011。模板属于一个已登记的合成项目，
可以保留多组实验参数、查阅每次改动，也可以从较早的版本起草变体。
原有 SSH 工作台的研究模板与本功能各自独立。

## 在工作台比较两组设置

1. 按[启动指南](27-local-controller.md)打开独立工作台，登记项目。在「新建实验」
   输入种子 7 和 19、学习率 0.05、轮数 10、优先级 3，保存草稿。
2. 在「草稿与审批」中找到这份普通计划，点「保存为模板」，选择「新建命名模板」。
   名称填「学习率基线」，核对计划和参数，确认后得到 v1。保存不会送审、批准或运行。
3. 打开「参数模板」选择 v1，将学习率改为 0.075，轮数改为 20。核对两项改动和
   两个组合，确认「保存新草稿」。新草稿使用当前运行环境，沿用原来的种子和优先级。
4. 在新草稿上点「保存为模板」，选择「学习率基线」并核对差异，点「追加版本」。
   此时 v2 为最新版。仍然可以选择 v1 来重新建立原始条件，或仅改变种子。
5. 在「草稿与审批」核对来源、选中的版本和当时的最新版。只有在确实需要运行时，
   才逐份[审阅、批准并入队](34-plan-review.md)。任务完成后，使用[历史报告](31-controller-reports.md)
   按种子核对结果。对比学习率影响时请保持其他条件一致，上例同时更改了轮数。

四项参数为种子、学习率、轮数和优先级。数组顺序会保留。最多 8 个种子、4 个学习率，
组合数不超过 16。每份模板最多 32 版，每个本机控制根最多 128 份模板、共 1,024 版。
名称在同一登记内唯一，最长 48 个字符，建议使用简短中文、英文或数字。可查历史和追加版本，
不提供覆盖、改名、删除或跨项目导入。请避免在名称中填写敏感资料。

同一模板可从已关闭或带前置条件的普通计划保存参数。新草稿没有前置任务或检查点。
续算计划须先复制成普通草稿。旧计划的送审、批准、入队和授权不会传给新草稿。
新的版本不改变已经起草的实验。模板不保存可执行代码，单靠参数无法保证结果完全一致。

## 使用 PowerShell 复核版本

按[独立 CLI](27-local-controller.md#独立-cli)配置 `Invoke-LabMoorCandidate`。
以下示例只新建登记、模板和草稿。学习率在 CLI 中按千分之一填写。
区块间先核对输出，登记名称重复时更换示例名称。

```powershell
$p = (Invoke-LabMoorCandidate register --name 'Template demo' | ConvertFrom-Json).project
$d = (Invoke-LabMoorCandidate draft --project $p.id --seeds 7 19 --rates 50 --epochs 10 --priority 3 | ConvertFrom-Json).plan
$r = (Invoke-LabMoorCandidate plans --plan $d.id | ConvertFrom-Json).items[0].review
$r | Format-List
```

核对来源后保存。每次写入应使用一个新的请求号。通信中断时先查询状态，
只有重试同一操作且参数完全相同时才复用该请求号。

```powershell
$saveId = [guid]::NewGuid().ToString('N')
$t = (Invoke-LabMoorCandidate template-save --request $saveId --plan $r.plan --digest $r.digest --revision $r.revision --name 'Baseline' | ConvertFrom-Json).template
$t | Format-List
Invoke-LabMoorCandidate templates --project $p.id
```

选中版本的 `digest` 和当前最新版的 `head` 都要传递。即使用较早的版本，仍须提供最新的 `head`。

```powershell
$applyId = [guid]::NewGuid().ToString('N')
$v = (Invoke-LabMoorCandidate template-apply --request $applyId --template $t.id --version $t.version --digest $t.digest --head $t.head --rates 75 --epochs 20 | ConvertFrom-Json).plan
$v.template | Format-List
$next = (Invoke-LabMoorCandidate plans --plan $v.id | ConvertFrom-Json).items[0].review
$next | Format-List
```

新草稿应显示 `changed` 为 `rates`、`epochs`。确认要永久保留这组参数时再执行追加操作。

```powershell
$appendId = [guid]::NewGuid().ToString('N')
Invoke-LabMoorCandidate template-save --request $appendId --plan $next.plan --digest $next.digest --revision $next.revision --template $t.id --head $t.head
$history = (Invoke-LabMoorCandidate templates --template $t.id | ConvertFrom-Json).items
$history | Format-Table version, epochs, priority, head_version
```

`templates` 默认按最近保存时间列出各模板的最新版。传入 `--template` 后列出该模板的版本。
若有下一页，将 `next` 值作为 `--before`。默认 20 项，`--limit` 允许 1 至 50。
存在并发写入时可刷新首页。选择历史版本后用该行的 `version`、`digest` 和 `head` 起草。

## 异常和数据范围

| 提示 | 操作 |
|---|---|
| TEMPLATE_CHANGED | 重新读取模板，核对选择的版本和最新变化，再决定是否提交 |
| REVIEW_CHANGED | 重新查看原计划的审阅状态，避免误用旧决定 |
| TEMPLATE_EXISTS 或 TEMPLATE_UNCHANGED | 选择不同名称，或确认要添加的参数确有变化 |
| TEMPLATE_SOURCE 或 INPUT_CHANGED | 核对项目、内置源码和计划类型，不要跳过来源检查 |
| TEMPLATE_LIMIT | 在「服务与诊断」查看当前数量，已保存版本仍可读取和使用 |
| TEMPLATE_DAMAGED | 停止写入并保留现场，检查已有的可信备份，避免自行修改数据库 |

仅操作员可以读写模板。项目角色可按原权限访问新草稿的参数，不能看到模板名、版本或引用。
[明文备份](30-controller-backup.md)包含名称、来源和版本历史，请保存在私有目录。
首次安装无需安装 dev15。已有 dev15 历史时，保留原应用和原根，停机导出后恢复到新目录。
需回到旧版时，请先读[回退步骤](26-version-coexistence.md#回退到旧版本)。
