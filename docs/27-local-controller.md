# LabMoor · 本机后台候选

在本机维护窗口打开[资源上限](54-resource-directories.md#调整资源上限)，停机后可调整并发、分轮搜索和 MCP 额度。

**0.1.0.dev34，controller/1，schema 8011。** 用内置分类实验验证审批、后台执行、
断线重连和结果比较。可另行申请[检查点续算](29-local-experiment.md)，
[保存与核验历史报告](31-controller-reports.md)，也能[离线恢复旧版](30-controller-backup.md)。
还可以[筛选共同种子上的学习率并起草复验](36-report-screening.md)，
[离线转换 Trainer 历史](37-trainer-history.md)，或[按计划核对目标和进度](38-plan-watch.md)。
还可[在总预算内逐轮筛选学习率](41-bounded-racing.md)，或[授权观察一次搜索](43-race-observation.md)。dev22 及更早合成根需要先
停机并[从备份恢复到新根](30-controller-backup.md)。训练限内置合成数据和本机 CPU。可以另行[导入已有数值文件](32-local-measurements.md)，
[比较两次训练并逐行核对来源](33-measurement-comparison.md)，
或[按共同种子或折号比较多组训练](40-measurement-cohorts.md)。也可以[先预检再导入](44-file-preview.md)，包括 Lightning 稀疏宽表和 Trainer 日志。
与已有 SSH 研究模式独立。
生产研究继续使用原安装、原控制根和原许可。[离线预留核对](39-research-recovery.md)与[同步核对](42-transfer-review.md)、[参数矩阵](45-research-matrix.md)仅适用已有的研究工作台。

## 快速试用

离线包内打开 `START-HERE.html` 可以进入 `Manual.html`。手册支持离线阅读、页内跳转、浏览器查找和打印，不加载脚本。

选择只有自己可访问、空间充足的本地目录。Windows 需要 Python 3.11 或更新版本、
venv 和带 `--python` 支持的 pip。离线包不含解释器。根据独立交付的 SHA-256 核对
压缩包，解压到**新的空目录**。双击 `Install-LabMoor.cmd`，会在同一目录下建立独立的
`App` 和 `Controller`。安装成功后双击 `App\Open-LabMoor.cmd`。
若浏览器没有自动打开，已记住的浏览器可打开原网址。需要新配对时用下方的 `--no-open` 命令。
不要在原安装上解压，不要分享安装后的目录、启动文件或控制根。

命令行安装可自选路径。以下命令在已解压的目录运行，使用与交付清单独立核对过的摘要。
`$App`、`$Root` 都必须不存在，父目录必须存在。

```powershell
$App = Join-Path $PWD 'App'
$Root = Join-Path $PWD 'Controller'
$Wheel = (Get-Item .\labmoor-0.1.0.dev34-py3-none-any.whl).FullName
$Sha = (Get-FileHash -LiteralPath $Wheel -Algorithm SHA256).Hash.ToLowerInvariant()
py -3 -I -B .\install-local.py --wheel $Wheel --sha256 $Sha --app $App --home $Root --local-cpu --initialize
```

安装一次后可从解压目录执行下列操作。

```powershell
$Python = (Resolve-Path .\App\Scripts\python.exe).Path
$Root = (Resolve-Path .\Controller).Path
& $Python -I -B .\App\workbench.py --check
& $Python -I -B .\App\workbench.py --no-open
& $Python -I -B .\App\workbench.py --status
```

`--no-open` 会启动或重用本机构建，在控制根下返回相对路径。
三分钟内打开该一次性文件。重新配对撤销旧页访问，不影响 MCP。
关闭浏览器不会停机，重新打开双击启动器即可。服务没有系统启动项。
停止时等待已运行的任务完成，保留待执行队列。用以下命令确认 `STOPPED`。

```powershell
& $Python -I -B .\App\workbench.py --stop
```

Linux 和 WSL 请用非 root 账号、Linux 本地文件系统，私有权限目录及带 pip 的
Python 3.11+。在解压目录中核对摘要后安装。不要使用网络共享或将凭据放入包内。

```sh
python3 -I -B install-local.py --wheel labmoor-0.1.0.dev34-py3-none-any.whl \
  --sha256 "$REVIEWED_SHA256" --app "$PWD/App" --home "$PWD/Controller" --local-cpu --initialize
App/bin/python -I -B App/workbench.py --check
App/bin/python -I -B App/workbench.py --no-open
```

## 关闭浏览器后直接返回

已有研究根的用户请看[两类工作台的返回方式](49-workbench-return.md)。

首次配对页只可用一次，3 分钟内打开。默认只在当前标签保留短会话，最长 8 小时。
在受信的个人电脑上，可从工作台首页或侧栏下方选「记住此浏览器」，核对风险并确认。
此浏览器配置的使用者都可以你的身份查看数据和批准操作，**共享设备请保持默认**。

- 原服务运行期间，双击启动器或在维护窗口选择「打开工作台」，也可以用同一浏览器
  配置直接打开收藏的工作台网址。收藏配对后的网址，不要收藏一次性文件。关掉所有窗口
  再开也可返回，短会话到期后会在下次访问时自动更新。操作审批、MCP 期限和队列照常。
- dev22 起，忘记收藏地址时也可在原安装里执行 `labmoor controller --home ROOT revisit`。
  加 `--no-browser` 只显示回访网址，适合复制到原浏览器配置文件。地址不含凭据。
  服务未运行时不会启动，返回 `BROWSER_NOT_REMEMBERED` 时也不影响任何已打开的页面。
  先回原标签选择记住，若已关掉所有标签，可在维护窗口打开工作台再配对。
- 点「已记住浏览器」可查看剩余时间。选「取消记住」后其他页面立即失效，当前页保留
  本段短会话。清除站点数据或关闭无痕窗口可能丢失设置。本机服务重启后需首次配对。
- 换了浏览器或需要撤销旧授权时，在维护窗口点击「重新配对」。也可用 `--no-open`
  或 `labmoor controller --home ROOT open`。这三种方式会使先前的访问失效。
  重新打开后先核对任务记录。服务不会因为页面重新连接而重放未确认的操作。
- 已有研究工作台需保持原前台终端运行。输入 `O` 回车返回，`R` 回车主动重新配对。
  本机合成控制器和已有研究根不能互换。

## 从桌面维护服务

Windows 双击 `App\Manage-LabMoor.cmd`。Linux 可运行 `App/Manage-LabMoor`，
或用安装内的 Python 执行 `-I -B App/workbench.py --manage`。需要 Python 自带的
可选 Tk 和本地图形显示。若提示 `MAINTENANCE_UI_UNAVAILABLE`，请使用上述命令和
[备份 CLI](30-controller-backup.md)。关闭维护窗口不停止服务。

1. 「服务与安装」先核对控制器标识、包摘要和调度模式。启动后再选择打开工作台。
   仅控制这份安装绑定的根。切换兼容版本先用原应用停机，看到 `DIFFERENT_BUILD` 时
   返回运行中的那份应用。服务或调度模式变化会使旧确认失效，请刷新再决定。
   未证实停机时，普通启动器不会自动恢复。核对原服务确已退出后才可选「核对并恢复服务」。
2. 「离线备份」选择已停机的合成控制根，先核对身份和计数，再导出到新文件。
   可选旧根，不会更改应用绑定。私下保留成功时给出的完整 SHA-256。
3. 「校验与恢复」选择备份，输入独立记录的摘要，先校验再预演。恢复目标须不存在。
   确认恢复后，新根保持停机并暂停派发。将新应用绑定到已核对的新标识，复核历史和
   权限后再启动。详见[同根切换与新根恢复的区别](30-controller-backup.md)。

## 第一次实验

1. 在「项目登记」输入一个合成项目名。登记冻结内置程序字节与摘要，不读取用户代码。
2. 在「新建实验」选择项目，输入种子 `17,23,41`、学习率 `0.05,0.1`、40 轮。
   保存草稿后检查全部 6 个组合、优先级和依赖。需要先观察队列时，在总览暂停调度。
3. 在「草稿与审批」单独批准这个摘要，再入队。批准 300 秒内可消费一次。
   工作台、CLI 与该项目的 execute 授权可能竞争消费同一批准。
   需要复用参数时，可以[保存版本化模板，另起变体草稿](35-grid-templates.md)。
   多人协作可先[送审、按状态筛选、拒绝或撤回未消费的批准](34-plan-review.md)。
4. 恢复调度。任务中心显示独立 Run 与 Attempt。点击详情，核对逐轮记录和检查点摘要。
   在结果对比中按种子与学习率核对样本数、缺失、均值和样本标准差。可导出私有文件。
   详见同目录 `29-local-experiment.md`。
5. 「Agent 授权」只勾选需要的项目、角色和期限。按同目录 `28-controller-mcp.md`
   配置独立的本机 stdio 客户端。Codex 0.177.4 需要显式 `--legacy`。
   受托方不能批准、取消或操作服务。项目授权期间可以看到所选项目里的新旧合成任务。
   只让助手分析某份封存结果时，先在「历史报告」打开该报告，在「仅共享这份报告」
   核对摘要和可读字段，再签发。报告授权无法读取实时项目或入队。
   授权过期或撤销不撤回已经消费的决定。

## 核对已有指标

可在「指标文件」单独使用离线包内的 `metrics.synthetic.csv`，无须先登记项目。
核对大小 808 B 和 `SHA256SUMS`，用 CSV 格式和自选的非敏感标签确认导入。
片段 0 的 val 在第 30 步缺 F1，另一片段从零计数。按点查看原行，
也可以导出后核对字节。离线包还附 `metrics.candidate.synthetic.csv`。
分别导入两份示例，在第一份的曲线区域选「按步比较」，选片段 0、val、F1，
核对同一步的候选减基线。共 7 个步号，可算出 3 个差值。原内容会进入私有备份。请先阅读[保留范围](32-local-measurements.md)。
无论是否有 Agent 在读项目，这些资料始终只供操作员通过本机接口访问。

## 独立 CLI

使用已安装的解释器。下面的函数名仅供本次 PowerShell 会话，指定实际控制根。

```powershell
function Invoke-LabMoorCandidate {
    & $Python -I -B -m labmoor controller --home $Root @args
}
Invoke-LabMoorCandidate start
Invoke-LabMoorCandidate status
Invoke-LabMoorCandidate projects
Invoke-LabMoorCandidate tasks --limit 10
Invoke-LabMoorCandidate events --latest --milestones --limit 20
Invoke-LabMoorCandidate doctor
```

从独立 CLI 也能完成一次训练。先执行到打印草稿为止。选择唯一的新项目名。
CLI 的学习率单位为千分之一，50 表示 0.05。

```powershell
$p = (Invoke-LabMoorCandidate register --name 'CPU comparison' | ConvertFrom-Json).project
$d = (Invoke-LabMoorCandidate draft --project $p.id --seeds 17 23 41 --rates 50 100 --epochs 40 | ConvertFrom-Json).plan
$d | Format-List
```

逐项核对范围、来源、摘要和任务量后，按需分别执行。若入队应交由受托方，仅执行批准。

```powershell
$row = (Invoke-LabMoorCandidate plans --plan $d.id | ConvertFrom-Json).items[0]
$row.review | Format-List
Invoke-LabMoorCandidate approve --plan $d.id --digest $d.digest --revision $row.review.revision
$approved = (Invoke-LabMoorCandidate plans --plan $d.id --review-state APPROVED | ConvertFrom-Json).items[0]
$approved.review | Format-List
Invoke-LabMoorCandidate enqueue --plan $d.id --digest $d.digest --revision $approved.review.revision
```

- `pause` 仅暂停领取。`resume` 恢复领取。`drain` 拒绝新入队，完成所有仍可执行的任务后暂停。
  暂缓项和等待其完成的任务留在队列。
  `stop` 停机，`restart` 重开。暂停状态持久化。`serve` 在前台持锁，Ctrl+C 优雅停止。
  每个已领取的任务在独立的本机 Python 进程运行，只有父服务写账本。
  每根默认同时执行一项。新根可用 `init --capacity 2` 选择 1–4 个位置。
  使用 `init` 的空根与安装器 `--initialize` 二选一。
- `tasks --before N` 向前翻页。`task --task ID --after N` 查看该轮后的指标。
  `events --after N` 补读。`compare --tasks ID1 ID2` 比较。
  `cancel --task ID` 取消排队或请求中止当前计算。只有 CANCELLED 表示确认。
- 需要幂等重放时，写入前用 `[guid]::NewGuid().ToString('N')` 创建并保留
  `--request`。同一操作者对完全相同的决定重用该值。重放返回原始回执。
  超时后先核对计划、任务和事件。不能把网络不可达、失联或关闭页面解释为失败。
- 服务异常中断后先查看 `status` 和 `doctor`。`UNCONFIRMED` 不证明服务死亡。
  核实原服务已经退出后用原应用和原根 `start`，锁冲突时不强制解除。已领取的未完成任务保留原记录并
  标记 INTERRUPTED。未领取的已批准任务按原调度状态处理。不要按发现文件中的 PID 杀进程。
- 此版不支持真实服务器派发、用户脚本、自动重启、跨根资源仲裁或外部通知。
  同一登录账号下的其他进程具有同等文件访问能力。本地授权仅约束应用通道。

## 委托给 Agent

如需让 Agent 只提交某一份计划，操作员批准普通网格后先留在「草稿与审批」，
选择「委托入队」。核对项目、变体、摘要和期限，确认后在「Agent 授权」查看引用。
此操作同时允许读取整个项目。入队权限限本次审批，到期和撤销后失效。
不需要委托时可自行入队。请按[协作说明](28-controller-mcp.md)选择合适的角色。

## 暂缓单项和调整顺序

在「任务中心」筛选排队项，打开调度调整。可改优先级、单独暂缓，或取消暂缓。
暂缓仍计入队列上限 128 项，依赖它的后续任务需要等待。取消前置任务会阻断后续任务。
任务详情分开显示审批优先级和当前调度选择，原始参数和审批摘要不变。
已领取的任务无法抢占。优先级越高越早领取，同级按入队顺序。每第 8 次领取优先
选择最早入队且已满足条件的任务。任务最多调整 128 次，最后一次须解除或保持不暂缓。

以下命令只读取队列。选择任务时核对项目、种子、学习率和当前调度版本。

```powershell
Invoke-LabMoorCandidate tasks --state QUEUED --limit 20
Invoke-LabMoorCandidate tasks --held
```

将 `ID` 和 `N` 分别替换为任务 ID 和最新的 `dispatch.revision`。下例暂缓一项，
并将调度优先级设为 7。命令需要操作员身份。每个新决定都创建自己的请求键。

```powershell
$Request = [guid]::NewGuid().ToString('N')
Invoke-LabMoorCandidate schedule --task ID --revision N --priority 7 --hold --request $Request
```

解除时重新读取版本，将 `--hold` 改为 `--release` 并使用**新的**请求键。
服务已经暂停时还需另行恢复。服务运行时，解除后任务可能立即被领取。
遇到 `SCHEDULE_CONFLICT` 先刷新核对，旧请求回执只表示当时的结果。

服务在子进程退出后确认取消。未取得退出证据时服务会停止派发。恢复原服务后按
INTERRUPTED 处理，核对已有检查点再决定是否另批续算。单项最多运行 120 秒。
`EXECUTOR_TIMEOUT` 表示超时，`EXECUTOR_EXIT` 表示无法启动或异常退出，
`EXECUTOR_INVALID` 表示数据校验未通过。不要向历史 PID 发送信号。
这些限制只适用于随包合成程序。没有操作系统级的内存、网络或 CPU 配额。

## 诊断和交接

在「服务与诊断」显式生成诊断记录，也可运行以下命令。先检查内容再决定是否分享。

```powershell
& $Python -I -B -m labmoor controller --home $Root diagnostics
& $Python -I -B -m labmoor controller --home $Root doctor
```

`diagnostics` 需要运行中的服务和操作员身份，返回 `local-diagnostics-1` 文档及其
规范 JSON 的 SHA-256。汇总当前的版本、UTC 时间、任务、审批、授权角色计数和存储。
不收集名称、原始路径、主机名、操作者 ID、逐任务 ID 或凭据。
`ledger_bytes` 是数据库页数乘以页大小，含空闲页，未含外部导出或临时文件。
`reports_bytes` 只统计库内保存的 JSON。上限不是剩余磁盘空间。
报告是当前只读快照，不能代替完整性校验。
`doctor` 另做全库核验，含控制器标识，结果仅留在本机。发现不一致时保留原根，
勿改数据库或自动重试。dev7 至 dev17 根会显示 OFFLINE_ONLY，服务状态由原版本确认。

## 并存与移除

应用、账本和历史 Runner 不原位升级。旧版本 `research` 账本仍用 v1。
合成根和旧根互不接管。检查 `--check` 的 wheel、构建摘要与控制器短标识。
若未来在同一合成根切换应用，先核对当前任务与备份、排空并停机。仅在新版本明确
兼容时才可另建应用，使用 `--local-cpu --expect-controller` 指定已核验的 16 位标识。
不要手改 SQLite 版本或复制活动库。生产版切换仍需单独维护窗口与授权。

结束试用时先停机，确认本根无活动服务。保留 `Controller` 和安装包便于追溯。
如需移除应用，仅处理新建的 `App` 目录。不要删除实际控制根、研究数据或已有程序。
