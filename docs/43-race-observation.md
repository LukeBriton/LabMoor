# 让助手只观察一次分轮搜索

想让助手解释「为什么第二轮只剩两档学习率」，可以为这次搜索单独签发 `race` 只读授权。助手能跟踪已入队轮次和随后获准的轮次，按种子检查一项验证指标。若只需查看一个固定计划，选[单计划观察](38-plan-watch.md)。若只需一份已封存的对照结果，选[单份报告只读](28-controller-mcp.md#仅共享一份封存报告)。

本章适用于 dev23 至 dev30 的本机合成 CPU 控制器，结构版本 `8011`，能力名 `race-observer-1`。dev23 至 dev30 的 stdio 客户端可以按原授权连接 8006–8010 的旧服务，旧服务不提供 `race` 角色。操作员自己查看搜索详情无需签发。使用助手前先确认受托客户端、模型提供方和记录保存位置允许接收这些数据。同一系统账号下没有强隔离。MCP 授权仅约束此通道，另有项目权限的客户端仍可能从其他通道读到更多信息。

## 在工作台签发

1. 按[本机启动指南](27-local-controller.md)打开独立安装的工作台。进入「分轮搜索」，选择登记项目，从「最近搜索」选一条进行中或已结束的记录，点「查看详情」。若还没有搜索，可以先完成[分轮搜索示例](41-bounded-racing.md#在工作台运行)。
2. 在「搜索详情」找到「限时观察这次搜索」。比对搜索 ID、完整方案 SHA-256 和批准时间。同一方案重复批准时摘要相同，搜索 ID 各不相同。
3. 在「期限（分钟）」填 `15`，点「核对观察授权」。核对项目、限定搜索、唯一指标、目标、最多公开的轮次和任务数。确认允许共享已有及后续获准的轮次，勾选确认后点「签发观察授权」。可填 1–1440 个整分钟。
4. 到「Agent 授权」的「已签发的授权」找到「单次搜索观察」。核对有效期，点「查看原搜索」可回到原记录。点击「授权引用」旁的短编号可复制完整引用，留给本机客户端配置。需要分别撤销的客户端应分别签发。

项目授权表单不能签发 `race`。原有 `watch`、`report` 和项目授权不会自动变成单次搜索授权。不要为了看进度额外签发项目只读或执行权限。

| 要核对的时间 | 含义 |
|---|---|
| 搜索详情的晋级截止 | 批准搜索后 300 秒内允许追加轮次。观察不会延长这个窗口 |
| 授权条目的有效至 | 从签发起计算，本例为 900 秒。搜索已结束时仍可读到授权失效为止 |
| 工具返回的 `as_of` | 本次读取时的服务时间。重开页面和重新连接都不续期 |

## 在已安装的终端复核

Windows 下在解压目录打开 PowerShell，逐段执行。示例假定已安装到 `App`，同目录的 `Controller` 已启动。路径不同请先替换为自己的独立安装和对应根。Linux 使用该安装的 `App/bin/python` 和本机控制根绝对路径。以下只读步骤也适用于已在工作台签发的操作者。

```powershell
$Python = (Resolve-Path .\App\Scripts\python.exe).Path
$Root = (Resolve-Path .\Controller).Path
& $Python -I -B .\App\workbench.py --check
if ($LASTEXITCODE -ne 0) { throw "请先核对本机安装" }
function Invoke-LabMoorObserver {
    & $Python -I -B -X utf8 -m labmoor controller --home $Root @args --json
    if ($LASTEXITCODE -ne 0) { throw "操作未确认，请核对原控制器上的记录" }
}
Invoke-LabMoorObserver health
Invoke-LabMoorObserver projects
```

比对安装信息和控制器身份。确认 `target` 为 `local-cpu`，`schema` 为 `8011`，`features` 含 `race-observer-1`。从 `projects` 取登记项目的完整 ID，再在该项目搜索列表中选择一条记录。

```powershell
$ProjectId = Read-Host "输入登记项目 ID"
Invoke-LabMoorObserver races --project $ProjectId --limit 10
$RaceId = Read-Host "输入具体搜索 ID"
$RawSearch = Invoke-LabMoorObserver race --race $RaceId
$Search = ($RawSearch | ConvertFrom-Json).race
if ($Search.project -cne $ProjectId -or $Search.id -cne $RaceId) { throw "项目或搜索不符" }
$Search | Format-List id, project, created, state, metric, target, max_trials, max_work, digest
$Search.preview.stages | Format-Table index, epochs, trials, work, keep
$Digest = Read-Host "输入已核对的完整方案 SHA-256"
if ($Digest -cne $Search.digest -or $Digest -cne $Search.preview.digest) { throw "摘要不符" }
```

使用整份方案的 `race.digest`。每轮普通计划另有摘要，不能代填。搜索列表按创建时间倒序，`next` 有值时可在同一条 `races` 查询末尾加 `--before` 和该整数。核对时可输入 `$RawSearch` 查看原始 JSON。请将这些操作员记录保存在本机。

## 核对搜索引用

| 字段 | 谁使用 | 用在哪里 |
|---|---|---|
| `race.id` 和 `race.digest` | 操作员 | 确定要分享的那一次搜索及其原方案 |
| `grant.id` | 受信的本机客户端 | 给 `mcp --grant` 定位一份授权，操作员也用它撤销 |
| `search_ref` | 操作员与助手 | 核对健康信息、搜索进度和曲线是否对应同一次搜索 |
| `search.evidence` | 助手 | 标记这一份状态快照。任务推进时可能改变 |

操作员可以在本机先算出预期的 `search_ref`。用 UTF-8 编码紧凑 JSON 数组，依次放入格式名、搜索 ID、方案摘要，计算 SHA-256 并转为小写十六进制。原始 ID 和方案摘要留在本机。

```powershell
$ScopeJson = ConvertTo-Json -Compress -InputObject @("race-observer-1", $RaceId, $Digest)
$Hasher = [System.Security.Cryptography.SHA256]::Create()
try {
    $Bytes = [System.Text.Encoding]::UTF8.GetBytes($ScopeJson)
    $ExpectedRef = [BitConverter]::ToString($Hasher.ComputeHash($Bytes)).Replace("-", "").ToLowerInvariant()
} finally {
    $Hasher.Dispose()
}
$ExpectedRef
```

同一次搜索的两份授权有不同的 `grant.id`，看到的 `search_ref` 相同。即使方案摘要相同，改选另一次搜索也会改变 `search_ref`。仅有 `search_ref` 无法取得访问权限。

## 可选的命令行签发

已在工作台签发时请跳过本节。若要从 CLI 新签一份，先记录本次决定的请求 ID、选定的项目、搜索、摘要和时长。CLI 单位为秒，允许 60–86400 秒。

```powershell
$IssueRequest = [guid]::NewGuid().ToString("N")
$IssueRequest
```

确认允许披露本次搜索已有和后续获准的轮次后，单独执行一次。唯一指标和目标由搜索决定，签发时不能另选。

```powershell
$RawGrant = Invoke-LabMoorObserver grant --role race --project $ProjectId --race $RaceId --digest $Digest --seconds 900 --request $IssueRequest
$Grant = ($RawGrant | ConvertFrom-Json).grant
$Grant | Format-List id, project, role, expires, revoked
$Grant.search | Format-List race, digest
```

核对 `grant.role` 为 `race`，`grant.project`、`grant.search.race`、`grant.search.digest` 分别匹配前面的三个值。确定尚未过期且 `revoked` 为空后，再使用 `grant.id`。签发回执记录当时的决定，当前有效性还要查授权列表。

## 配置 Codex 和其他 MCP 客户端

将下例放在受信的独立 Codex 配置目录的 `config.toml` 中。替换两处路径和 `GRANT_ID`，使用同一台电脑上已核对的安装解释器、控制根与完整授权引用。已有同名配置时请先核对用途，避免覆盖其他授权。具体启动方式可参照[本机 MCP 配置](28-controller-mcp.md#操作员配置)。

```toml
[mcp_servers.labmoor_controller]
command = "D:/LabMoorDemo/App/Scripts/python.exe"
args = ["-I", "-B", "-m", "labmoor", "controller", "--home", "D:/LabMoorDemo/Controller", "mcp", "--grant", "GRANT_ID", "--legacy"]
startup_timeout_sec = 25
tool_timeout_sec = 15
```

这里用 `--legacy` 选择先初始化的 stdio 握手。支持逐请求协商的客户端可省略它。每个进程只用一份授权。不要复制控制根、凭据文件或浏览器配对资料，不要将配置或原始回执粘贴到模型对话中。

启动或重新连接客户端后，核对 `labmoor_controller` 服务器的 `tools/list`。有效授权只列出以下三个只读工具。若出现项目查询、写入或其他工具，先停用这项配置并复核客户端选择。

| 工具名 | 参数与用途 |
|---|---|
| `labmoor_controller_health` | `{}`。检查 `role=race`、`schema=8011`、`search_ref`、`metric`、`goal` 和 `expires` |
| `labmoor_controller_race_status` | `{}`。返回 `search`，含状态、预算、每轮任务和晋级依据 |
| `labmoor_controller_race_curve` | 指定 `index`、`seed`、`rate`，可选 `after`、`limit`。返回 `curve`，只含选定指标的这一条曲线及对应范围 |

健康信息中的 `search_ref`、状态中的 `search.search_ref` 和曲线中的 `curve.search_ref` 应相同。每次读取都要核对 `as_of` 和 `expires`。统一信封标记 `source=LOCAL_RECORDS` 和 `untrusted=true`。支持结构化结果的客户端可查看 `structuredContent`，只返回文本的客户端读取 JSON 正文。工具不会返回项目名、授权引用、搜索或任务 ID、原方案摘要、文件路径、日志、检查点或其他指标。它们也不能启动或关闭搜索、批准入队、修改参数或取消任务。

## 跟踪一轮晋级并取两页曲线

可以向已核对的助手提出下面的请求。

> 仅使用这三个观察工具。先列出搜索引用、唯一指标和授权到期时间，等我核对。再按轮次汇总已入队预算、实际进度、晋级依据与未结束任务。若第二轮有种子 11、学习率 0.350，请取这条曲线，每页两个点。缺记录时说明缺口，不做插值。

沿用第 41 章的示例，种子为 11、23，初始学习率为 0.025、0.080、0.180、0.350，各轮训练 1、3、5 个 epoch，指标为验证损失，目标留空。以下是各次 `tools/call` 的 `params`，按顺序单独调用。先核对首个响应中的 `search_ref` 等于本机的 `$ExpectedRef`，`metric` 为 `val_loss`，`goal` 为 `null`。空目标和数值 0 的含义不同。

```json
{"name":"labmoor_controller_health","arguments":{}}
```

```json
{"name":"labmoor_controller_race_status","arguments":{}}
```

本例累计最多 14 项、30 个 epoch。仅首轮入队时 `used_trials` 和 `used_work` 都是 8，已完成的计算量另看每轮 `completed_epochs`。`finished` 包括不成功的终态。`trials` 的 `value` 仅在成功时提供，尚未完成的任务可按已有进度读取部分曲线。

每轮全员成功后才有组均值、样本标准差和名次。`decision.outcome` 为 `PROMOTE` 只表明符合晋级条件。先确认 `rounds` 中实际出现第 2 轮，并且该轮 `trials` 含所选组合。学习率和目标使用整数千分数，`350` 对应 `0.350`。验证损失 `val_loss` 以 nat 计，越低越好。准确率 `accuracy`、宏平均 F1 `f1` 和各类召回率的等权平均 `uar` 均为 0–1 的比例，越高越好。曲线中的指标值保留原单位。

```json
{"name":"labmoor_controller_race_curve","arguments":{"index":2,"seed":11,"rate":350,"after":0,"limit":2}}
```

只有 `curve.next` 返回 2 时，才用它作为下一页的 `after`，原样保留选择条件。

```json
{"name":"labmoor_controller_race_curve","arguments":{"index":2,"seed":11,"rate":350,"after":2,"limit":2}}
```

若这项任务已成功，第一页应有 epoch 1、2，第二页应有 epoch 3，末页 `next=null`。同一内置程序下三点的验证损失约为 0.451389、0.397650、0.373314。第二轮从头训练，切换轮次后游标也从 0 开始。

- `index` 为已入队的搜索轮次，范围 1–3。`seed` 为 0–999999，`rate` 为 1–1000。只选择该轮实际列出的组合。
- `after` 为已经读取的 epoch，范围 0–200，默认 0。`limit` 默认 20，允许 1–50。`next=null` 只说明当前页已读到现有记录末尾。在途任务可稍后检查进度，从最后读过的 epoch 继续，避免空转轮询。
- `WAIT` 表示仍有任务待结束，`INCOMPLETE` 表示该轮已有失败、阻塞、取消或中断。这两种情况都不能从部分结果自行排名。其余判断见[逐轮复算](41-bounded-racing.md#逐轮复算)。

## 撤销与恢复

**结束观察**时，在「Agent 授权」找到对应引用，点「撤销」，核对限定搜索、完整方案 SHA-256 和到期时间，再点「确认撤销」。若使用命令行，可先查列表，`next` 有值时用 `--before` 翻页。

```powershell
Invoke-LabMoorObserver grants --limit 20
```

只在决定撤销后执行以下两段。保留独立的撤销请求 ID。用列表中的 `grant.id`，不要误填搜索 ID。

```powershell
$GrantId = Read-Host "输入已核对的授权引用"
$RevokeRequest = [guid]::NewGuid().ToString("N")
$RevokeRequest
```

```powershell
Invoke-LabMoorObserver revoke --grant $GrantId --request $RevokeRequest
```

确认返回的 `grant.revoked` 有时间戳，并重查原列表。撤销只阻止这份授权继续读取，其他授权、搜索和任务不受影响。反过来，操作员选择「停止后续分轮」也不会撤销观察。已披露的信息无法收回。

- **回执不明时**，记下请求 ID，回原根查授权列表及事件。工作台的「已核对授权」只清除提示。切勿用新请求 ID 重签。需要复核同一决定时保留原参数和请求 ID，历史回执不能证明现在仍可用。
- **连接断开时**，先核对原服务状态、原搜索和授权期限。重启原服务后，在仍有效的范围内重新连接，先查健康信息和进度再续读。连接中断不能证明任务失败。到期或撤销后，若仍需访问，由操作员重新核对后另行签发。
- **选择被拒时**，先核对参数和授权范围。`INVALID_ARGUMENTS` 表示工具参数不合约定，`INVALID_REQUEST` 可能是所选轮次、组合或游标尚无记录。遇到 `GRANT_DENIED`、`RACE_DAMAGED` 或引用不符时，暂停读取，保留原记录供操作员复核。
- **升级或从备份恢复时**，旧版 8001–8010 的根需按[停机备份和新根恢复](30-controller-backup.md)迁入新的 8011 目录。新根保持停机和暂停，原凭据失效，未结束搜索标为 `RETIRED`。历史授权不自动恢复。恢复后即使历史搜索的 `search_ref` 相同，也要重新核对新控制器和原记录。如需只读历史，可另签新授权。继续计算需重新预览并独立批准。
