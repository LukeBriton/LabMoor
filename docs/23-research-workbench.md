# 研究工作台 · 从本地项目到同机双卡训练

dev34 支持[调整资源上限](54-resource-directories.md#调整资源上限)。主存上限默认 64 GiB，
单作业可选 0–8 卡。超过 8 GiB、双卡以上或放宽 GPU 利用率需要 research-3.5。
既有 Runner 继续执行原有边界。

LabMoor 的 `research` 命令和工作台共用原控制端的库存、SQLite 台账和审批逻辑。
运行面向受信任的单进程 Python 程序。先在本机准备，明确选择项目文件和已有环境，
查看放置依据，再逐次核准远端操作。关闭终端不会取消已在远端启动的作业。

**已经有实验记录时，始终指定原来的 `--home`。** 不要执行 `init`、新建库存、
重装 Runner 或通过重新提交来找回旧结果。可先[离线核对预留和发送记录](39-research-recovery.md)，再看[重新连接](#重新连接)。

## 安装和启动

本机需要 Python 3.11 或更高版本。先取得经核对的本地 wheel。开发者在可信、已有
`build`、`setuptools>=68` 和 wheel 构建支持的环境中，从仓库根运行
`python -I -B -m build --no-isolation --outdir dist`，由 sdist 构建 wheel。
无运行时第三方依赖，界面随包提供。无需 Node、浏览器扩展或远端 Web 服务。

从可信源码或 sdist 根目录运行[离线安装器](../tools/install-local.py)。使用已有且支持
`pip --python` 的本机解释器。将 `REVIEWED_SHA256` 替换为独立核定的完整小写摘要。
先核对来源和构建记录，仅从同一个未知下载计算摘要无法建立信任。使用独占的本机目录，
避免同步盘、共享目录和路径链接。更换版本后务必使用新目录，保留旧版和原台账。

**以下默认在全新目录试用候选版**。试用控制器必须尚不存在，不能用它接管运行中的实验。
在已有控制端开展工作请直接用原启动器。计划切换版本时先看[兼容表和切换步骤](26-version-coexistence.md)。
安装和初始化均无需 SSH，不下载依赖。若安装中断，保留现场，排查后另选空缺目录。

### Windows

```powershell
$App = Join-Path $HOME 'LabMoor-app-dev6'
$Store = Join-Path $HOME '.labmoor-evaluation-dev6'
$Kit = Join-Path $HOME 'LabMoor-examples'
$Wheel = (Resolve-Path 'dist/labmoor-0.1.0.dev6-py3-none-any.whl').Path
$Digest = 'REVIEWED_SHA256'
python -I -B -X utf8 tools/install-local.py --wheel $Wheel --sha256 $Digest --app $App --home $Store --initialize
if ($LASTEXITCODE) { throw 'Installation stopped' }
$Py = Join-Path $App 'Scripts/python.exe'
& $Py -I -B -m labmoor --version
& $Py -I -B -X utf8 (Join-Path $App 'workbench.py') --check
```

双击 `$App` 中的 `Open-LabMoor.cmd` 即可打开。以下示例用一个仅在当前
PowerShell 窗口生效的函数缩短命令。重开窗口时重新设置 `$Store`、`$Kit`、`$Py`
并定义这个函数即可。`--home` 在子命令之前。

```powershell
function Invoke-LabMoor { & $Py -I -B -m labmoor --home $Store @args }
# 可选，在不存在的新目录中导出示例
Invoke-LabMoor research examples --directory $Kit
# 或通过命令启动，不要与双击方式并用
& $Py -I -B -X utf8 (Join-Path $App 'workbench.py')
```

### Linux

```sh
app="$HOME/LabMoor-app-dev6"
store="$HOME/.labmoor-evaluation-dev6"
kit="$HOME/LabMoor-examples"
wheel=dist/labmoor-0.1.0.dev6-py3-none-any.whl
digest=REVIEWED_SHA256
python3 -I -B -X utf8 tools/install-local.py --wheel "$wheel" --sha256 "$digest" --app "$app" --home "$store" --initialize
# 确认安装成功后再继续
"$app/bin/python" -I -B -X utf8 "$app/workbench.py" --check
labmoor_local() { "$app/bin/python" -I -B -m labmoor --home "$store" "$@"; }
# 可选，导出示例
labmoor_local research examples --directory "$kit"
"$app/Open-LabMoor"
```

安装目录保存 venv、核对过的 wheel 和私有 `controller.local.json`。不要分享该目录。
启动器只使用绑定的原台账，不能传入其他操作。可用上面的命令行函数显式传参。

### 核对并列安装

1. 独立试用不需要关闭原工作台。若要在**同一根**切换，先安排维护窗口，等操作结束后
   关闭原工作台。核对构建摘要，指定原 `--home`，将 `--initialize` 换为
   `--expect-controller` 和原控制根的 16 位指纹。不要把试用控制器拷回原处。
2. 运行 `workbench.py --check` 核对绑定、wheel 与包文件、启动文件、示例、各版
   Runner、引导命令、SQLite 结构及审计归属。成功输出只含短标识、版本、摘要、计数与
   兼容性结论。它不检查服务器。再用 `research verify --json` 单独核验历史证据。
3. 若需区分多个已知的可信根，使用 `--home PRIVATE_CONTROLLER research check-controller --json`
   逐个核对，不会枚举目录。工作台「诊断与设置」显示同一短指纹。升级沿用账本版本 1。
   首次使用新增的整理、草稿、传输等操作会按需增加表，不改写原实验或旧许可。
4. 出现 `CONTROLLER_BUSY` 先查原终端。锁由进程持有，不要删锁文件。遇到
   `LEDGER_SIDECAR` 先确认没有写入和异常退出，不手删事务文件。遇到身份、版本或
   完整性错误，保留现场并停止写操作。勿改绑定文件或初始化来绕过。文件移动和磁盘还原
   均可能改变身份，须另行核对。
5. 旧版仅适合在新版完全关闭后核对它支持的历史资料。不要用旧版处理新版待办、授权或
   未决尝试，禁止还原旧账本覆盖近期记录。CLI 的显式 `--home` 是独立的本机操作，
   不经过应用目录的绑定启动器。详见 [ADR-0031](adr/0031-local-upgrade.md)。

### 升级前导出可信记录

「诊断与设置 → 升级与备份」列出以下步骤。只在本机受信账户和文件系统上操作。
先关闭工作台，等写入完成，确认没有未撤销的研究许可和未完成的连接意图。使用已定义的
`Invoke-LabMoor` 或 Linux 的 `labmoor_local`。

```powershell
Invoke-LabMoor research check-controller --json
Invoke-LabMoor research backup --json
# 人工核对控制根指纹、实验与文件数量、字节数及敏感性，再粘贴 confirm 字段
Invoke-LabMoor research backup --confirm REVIEWED_STAMP --json
# 保存返回的完整 key，并在核验时使用这个值
Invoke-LabMoor research backup-check --key REVIEWED_SHA256 --json
```

确认有效五分钟。任何已核对的字节变化都需要新预览。归档位于原控制根下的
`research/backups/REVIEWED_SHA256.zip`。不覆盖同名文件，复用前逐项验证。
只读事务期间流式核对，最多 512 个内容文件、合计 512 MiB。确认时再次核对内容，
写出后从临时文件重读，核对整体和清单才在同一目录发布。只支持无残留事务文件的
SQLite DELETE 模式。工作台关闭期间没有远端轮询，备份不会取消已启动的实验。

- 包内有私有账本原文件，包括历史配置、授权记录、指标和日志片段。普通放置预览保留
  原计划记录，不假定已有冻结文件。已保存离线草稿与实验的冻结源码去重后保存，另有
  受管 Runner 归档、已审计的主机、项目与备选路线登记。快照按原清单
  排列字节。ZIP 未加密，不应离开受信控制根，请另存摘要于受保护的操作记录中。
- 不含独立凭据文件、会话、Agent 共享文件、原始传输、外部工作树、模型与数据集、
  大对象临时块或入库文件。`includes_transport=false` 表示核销复查所需的原始传输文件
  仍须在原控制根妥善保管。报告、训练权重与大对象应分别管理。
- 预览和确认都会复核每笔许可和调用的签发、意图、撤销与传输审计。遇到
  `AUTHORITY_UNSETTLED`，先确认没有仍在运行的本机操作和未关闭的许可，再核对原记录。
  缺失和矛盾的历史应原样保留并交维护者审查。远端状态未决时，即使备份成功，
  仍须按原尝试核对，不能以备份推断作业已结束。
- `backup-check` 不解包，不执行，不创建丢失的账本。`same_ledger_file` 只说明仍能
  识别同一台账文件，不能证明内容没变。即使核验成功，也不允许回滚审计、旧许可或
  占用。遇到损坏请停止写入、保留更新的原记录，先核对归档与原 Attempt，单独评审恢复。

### 打开工作台

服务只绑定 `127.0.0.1`，默认随机端口。浏览器从控制端私有目录中的一次性 HTML
配对，配对窗口 3 分钟，默认仅当前标签可用，最长 8 小时。禁止转发端口、分享配对文件或复制浏览器
存储。自动打开失败或使用 `workbench --no-open` 时，在**原控制端根**下打开终端
提示的相对 HTML 文件。

dev20 起可在侧栏下方选「记住此浏览器」，只在受信的个人电脑上确认。dev22 起也可从首页查看状态并复制回访网址。收藏配对后
地址栏里的工作台网址，不要收藏配对 HTML。原本机工作台仍在运行时，在同一浏览器
配置中打开收藏的网址即可返回。也可以在原交互终端输入 `O` 并回车，默认浏览器会
打开原地址。禁用自动打开时，终端会显示网址。已记住期间短会话可自动更新，关掉
全部浏览器窗口再开也可返回。回访不会恢复上次的连续读取或重复提交任务。

dev29 起，原工作台仍运行且已记住浏览器时，也可[重复双击同一绑定启动器](49-workbench-return.md)
或再执行 `labmoor --home ROOT workbench`。两次均须是默认自动打开、端口参数为 0，
同一用户、原路径拼写、同一账本与同一构建。第二次启动请求原进程打开干净网址，
没有回执先查看原浏览器。研究启动器不会因此重新配对或撤销其他页。

dev32 起也可双击研究应用中的 `Manage-LabMoor.cmd` [管理研究后台](52-research-manager.md)。
先点「启动后台」，在个人浏览器选择记住。以后点「返回工作台」即可。

dev31 起可[启动研究后台](51-workbench-service.md)，关闭启动终端后继续操作。
用 `workbench status` 核对状态，已记住时用 `workbench revisit` 返回。
明确选择 `workbench pair` 会撤销原页面，`workbench stop` 只停工作台。

点「已记住浏览器」再选「取消记住」，其他旧页面立即失效，当前页保留本段短会话。
清除站点数据、使用其他配置、退出或重启本机工作台后需要重新配对。在共享电脑、
无痕窗口或无法保存站点数据的浏览器中请使用默认短会话。

超时或关闭唯一标签后需要重新配对时，若原交互终端显示重新打开提示，
等当前操作完成，输入 `R` 并回车即可重新配对。新配对会撤销原标签、未确认的审批和
正在等待下一轮的连续读取，不延长任何远端授权，也不会取消实验。若提示忙，请先
等待当前请求结束。输入被重定向、终端已退出或没有提示时，可在原终端按 Ctrl+C
停止仍在运行的本机服务，再用原根重新打开。不要并行启动两个工作台。

空库存页面不会显示虚拟硬件。已有库存的系统观测超过 120 秒、环境观测超过 1 小时、
活动实验状态超过 60 秒会变旧。「读取台账」只更新本机视图。核准「仅刷新硬件」
或「刷新节点与环境」才会连接主机。硬件没有有效观测时，空白项不能解释为零占用。

有多台已配置节点时，总览可选「多节点刷新」。从 1–3 台中逐台勾选，选择仅硬件
或加上已关联的环境和目录元数据，再核对每台的范围与连接上限。新建实验中的
「刷新候选节点」会预选候选列表。在弹窗改动选择只改变观测范围。确认后顺序执行，
某一台未连通不会自动重试，其他已确认的节点仍可独立完成。关闭页面不能撤回已发出
的确认。完成读取仍可能存在显卡、环境或存储错误，请核对节点页后重新预览放置。

## 登记一个已有端点

下文用 `worker` 指代私有库存里的逻辑 ID。不要将实际账号、主机、密钥路径或
配置写入项目和命令示例。若已有相应库存可跳过本节。

1. 按[主机接入说明](14-host-inspection.md)在私有位置准备受支持的 OpenSSH
   片段、已独立核验的 `known_hosts` 和独立身份引用。不得把身份文件当成信任文件。
2. 操作人先确认自己有该端点的访问权、研究目录的所有权和相应资源的使用许可。
   直接连接用 `native`。已有且独立维护的覆盖网可使用 `external-overlay`。
3. 在本机预览，独立核对身份及配置摘要后，使用返回的 `profile` 保存。这一步没有
   SSH，也不授予运行权限。历史巡检许可不能代替研究工作台的具体操作批准。

```powershell
$InputFile = Join-Path $Store 'ssh.private.conf'
Invoke-LabMoor hosts import-ssh --file $InputFile --alias worker --id worker --mode native --json
Invoke-LabMoor hosts import-ssh --file $InputFile --alias worker --id worker --mode native --confirm PROFILE_DIGEST
```

## 关联已有 Python 或 Conda 环境

编辑 `$Kit/host.local.toml`，对应[节点示例](../examples/research/host.toml.example)。
替换 `root`、`training.prefix` 和解释器。只跑系统 Python 的 CPU 任务可将
`[environments.training]` 及其字段整体换成空 `[environments]` 表。保留
`[resources]`、`[aliases]`、`[catalog]` 三张表。配置保存在源码目录外。

| 字段 | 操作 |
|---|---|
| `root` | 已批准、可写、已存在的 Linux 节点本地物理根，不能用符号链接根 |
| `environments.training` | `training` 是可换的中性别名。`prefix` 指已有前缀，`python` 如 `python3.11`，默认 `cooperative=false` |
| `resources` | 数据或模型目录必须在核准根内。每个别名绑定一个既有目录，不递归下载。dev33 每台可[登记 64 个目录](54-resource-directories.md)，默认每次实验合计最多引用 8 项 |
| `aliases` | 仅在核实后，逐项填写实际需要的绝对符号链接与物理目标。路径不得逃出既定范围 |
| `catalog` | 可选的有限元数据检查。没有明确需要则留空 |

```powershell
$NodeFile = Join-Path $Kit 'host.local.toml'
Invoke-LabMoor research configure --host worker --file $NodeFile --stage --json
```

在工作台「读取台账」后，进入「节点与环境」或「项目」，核对申请的**完整 confirm
指纹**与 CLI 输出。确认后保存关联。申请一小时有效，新申请覆盖同一目标的旧申请。
也可以省去 `--stage` 仅预览，再加 `--confirm CONFIRM_DIGEST` 直接保存。更换
已绑定的部署根会被拒绝。

「刷新节点与环境」需要单独授权，检查解释器、路径身份和 Conda 元数据。
「受管根目录」显示同一时点的文件系统可用空间、账号所有权、写入权限、共享
祖先与 ACL。目录权限位只反映潜在写入能力。若其他用户可写且没有粘滞位，
目录条目可能被他人替换。同一账号下粘滞位也不能提供隔离。过期数字只供回看。
「仅刷新硬件」不更新目录观测。挂载空间、[节点存储预算](#节点存储预算)和留存占用须分开核对。
静态版本信息不能证明 CUDA 可以启动。首次使用尚未部署的节点，审核目录权限、
共享祖先、存储和远端系统 Python 后，再在本机交互终端安装一次。

```powershell
Invoke-LabMoor research refresh --host worker
Invoke-LabMoor research install --host worker
```

若已经在界面完成刷新且仍在有效期内，可跳过第一条。安装在核准根下分配独有的
目录，记录 Runner 身份、归档和握手证明。安装确认不明时保留原记录，勿重新部署。
已部署且关联正常的节点只需刷新观测。

严格检查默认开启。环境 `cooperative=true` 和安装 `--cooperative` 分别适用于经
逐项审核并获准的特定前缀、特定存储祖先。共享可写目录存在替换风险，同 UID 能够
改动文件。实际启动会复核身份和环境指纹。这些复核无法防止恶意同账户进程。
不确定所有权、权限、链接目标、挂载或使用授权时停止。不得为通过检查更改共享目录
权限、驱动或现有环境。

### 重启后的节点复核

若节点提示启动或存储身份发生变化，先在原控制根查看「计算节点」或运行只读诊断。
诊断不发起 SSH，旧部署及历史仍按原身份核对。

```powershell
Invoke-LabMoor research readmission --host worker --json
```

`changes` 列出已核实的变化类型，`mount_id_changes` 为目录链中挂载编号发生变化的层数。
`SURVEY_STALE` 表示缺少有效期内的调查。仅在原端点、账号、SSH 信任和权限均已复核，
并获准执行只读调查后，用 `research refresh --host worker` 更新硬件和原范围调查，
再读取诊断。`observe` 单独更新硬件不够。不要为了重接入删掉原环境、资源或别名登记。

只有启动标识及其派生值变化、目录链各项相同且至多发生挂载编号一一重排时才可复核。
还须核对原证据和空闲状态。本版只支持未登记环境、资源引用与路径别名的原范围。
若有在途、提交不明、未确认安装、身份隔离或存储连续性不明，保留原记录交由站点复核。

`eligible=true` 只表示本机检查通过。操作者还须通过独立渠道确认机器归属、维护原因、
原账号与权限、原存储延续、共享风险及无在途工作。在批准的维护窗口内，核对原关联、
最新调查、`expires` 和完整 `digest`。下列命令会在交互确认后发起安装或补握手，
将占位符替换为本人复核的完整摘要。协作根另加 `--cooperative`。

```powershell
Invoke-LabMoor research install --host worker --site-review REVIEWED_SHA256 --json
```

新目录握手和最终核验成功后才关联未来作业。不能同时指定升级选项。原任务仍只认
原部署。新任务使用前另行登记并复核已有环境和数据，刷新资源，重新规划与批准。
如仅握手失败须重新诊断并独立复核，安装答复不明时不得重复安装。

### 修改已有配置

已有节点可从私有控制端生成可编辑的 TOML。先把 `worker` 换成现有节点代号，
在本机编辑器中打开 `$NodeFile`。保留需要的环境、数据目录、链接和 `labmoor_base`。
不要把该文件发到聊天、仓库或媒体附件中。每次命令都会给出一份新副本。

```powershell
$Copy = Invoke-LabMoor research config-copy --host worker --json | ConvertFrom-Json
if (-not $Copy.ok) { throw 'Check the original host association' }
$NodeFile = Join-Path $Store $Copy.configuration.file
```

编辑后按上面的 `configure --stage` 操作。工作台会显示各类关联增、删、改的数量。
文件路径和具体值须在私有 TOML 中核对。如果原关联已被更新，`CONFIG_STALE` 表示
当前副本已过时，请从最新版本重新生成并合并需要的修改。更新不能更改原部署根。

`Invoke-LabMoor research config-copy --project audio --json` 生成项目登记清单，
不读取源码内容。编辑后用 `register --stage` 核准。已有实验可使用
`Invoke-LabMoor research config-copy --run RUN_ID --json` 复制原参数，供
`plan --file` 生成**新实验的预览**。默认使用当前的工作文件。如需原有冻结文件，
同时加 `--source-run RUN_ID`。副本不含执行批准。恢复旧实验请直接核对原 Run。

## 项目和输入

「项目与源码」按项目名、源码目录与文件允许清单区分登记。普通文件编辑沿用原登记。
更换目录或改变允许清单后，原实验列在「历史登记」。进入对应卡片可查看该登记的
实验、同步和结果。点击登记标识可复制完整值。名称受保护或审计无法核对时，
请从全部实验按 Run 查询。筛选只整理本机视图，不隔离同账号权限。人工队列的
项目条件仍按名称匹配，跨登记比较、复用配置或提交前须另核对来源和快照。

### 从已有项目生成待审核清单

在可信本机项目中使用 `research select`。下例将 `train.py`、`config.yaml` 和
Git 索引中 `src` 下的常规 Python 文件列为候选。清单只写入原控制端的
`research/selections/`。在本地编辑器中打开 `$ProjectFile`，逐一核对，移除无关
文件。列出某个文件不会自动登记或提交它。示例外的路径请用本机私有变量。

```powershell
$Source = (Resolve-Path 'PRIVATE_LOCAL_PROJECT').Path
$List = Invoke-LabMoor research select --project audio --directory $Source --file train.py --file config.yaml --tracked-python src --json | ConvertFrom-Json
if (-not $List.ok) { throw 'Check selection and Git index' }
$ProjectFile = Join-Path $Store $List.selection.file
```

有两种目录发现方式。Git 项目使用 `--tracked-python`。Git 根用
`--tracked-python .`。子目录用相对路径，最多 8 个，单次索引输出上限 64 KiB。
如果范围过大，缩小子目录或逐个选择文件。仅自动选择受跟踪的 `.py`，未跟踪且未被
忽略的本机文件要另行给出。`excluded_python` 是排除的候选数量，`estimated_bytes`
只按文件元数据估算。目录应为普通物理目录，Git 需要常规 `.git` 目录。

非 Git 项目可以逐项给出 `--file`，也可显式选定一个可信子树。例如

```powershell
Invoke-LabMoor research select --project audio --directory PRIVATE_LOCAL_PROJECT --scan-python src --file config.yaml --json
```

`--scan-python` 仅查找小写 `.py`，可指定 `.`。不会解析忽略规则。遇到
`.git`、`.gitignore`、其他受支持的版本库或虚拟环境标记会跳过子树，
若起点已在此边界则拒绝。Git 项目应从仓库根使用前一种方式。
排除隐藏路径、链接、缓存、模型、数据和凭据等。查看 `skipped_directories`
和 `excluded_python`，排除整目录时不枚举其中文件。每次至多 8 个互不重叠的
子树、128 个目录、4096 个目录项，超限请缩小范围。未打开候选文件的正文，
仍须人工检查私有清单和文件内容。不要把私有配置或密钥纳入项目。

### 登记审核过的文件

示例目录中的 `project.local.toml` 已指向独立的 `project` 子目录。也可以将它改成
自己的本地项目根、非敏感代号和显式文件列表。下面两步不会连接服务器。

```powershell
# 仅使用示例时取消下一行的注释。已有上一步的清单时保留注释。
# $ProjectFile = Join-Path $Kit 'project.local.toml'
Invoke-LabMoor research register --file $ProjectFile --stage --json
```

进入「项目」，点击「读取台账」，核对完整指纹并保存。项目名使用字母、数字、短横线
或下划线，首字符为字母或数字，最多 48 个字符。使用不含私有身份、凭据和绝对路径
的文件名、组名及参数。区分大小写，项目文件使用正斜线相对路径。单个快照最多
256 个明确选中的文本文件，单文件最多 2 MiB，总计最多 8 MiB。含相对路径和逐文件
摘要的清单上限 40,000 字节，包含参数及绑定的执行契约上限 49,152 字节。很多长路径
可能先达到清单上限，此时应缩小文件选择。不要选择私有配置、
数据集或权重。含 Git 元数据时记录 HEAD 与工作文件来源，实际发送以核验过的
文件字节为准。工作中的修改不会同步到正在运行的实验。

在「新建实验」展开「快照文件」。超过 4 个文件时可输入目录或文件名，批量勾选或
取消当前匹配项。筛选本身不改变选择。选择发生变化后要重新生成计划。有多个 Python
文件时明确选择入口，入口必须在当前快照内。已归档的冻结快照可筛选查看，文件集合
不可修改。要改动文件，请显式切换为当前工作文件并核对差异。

自有训练脚本应将数据与模型视为只读。可在私有节点配置的 `[resources]` 定义
`corpus`、`weights`，在实验声明或工作台里分别选为数据集、模型。对应变量名依
类别和大写别名构成。下面的程序只说明访问接口。

```python
import json
import os
from pathlib import Path

dataset = Path(os.environ["LABMOOR_DATASET_CORPUS"])
model = Path(os.environ["LABMOOR_MODEL_WEIGHTS"])
output = Path(os.environ["LABMOOR_OUTPUT_DIR"])
assert dataset.is_dir() and model.is_dir()


# Supply a real result from the reviewed, single-process training code.
def report(record: dict) -> None:
    print(json.dumps(record, allow_nan=False), flush=True)
    with (output / "metrics.json").open("x", encoding="utf-8") as stream:
        json.dump(record, stream, allow_nan=False)
```

相应的 TOML 字段为 `references = [{kind="dataset", name="corpus"}, {kind="model", name="weights"}]`。
解析后传入的是已核准的目录，目录身份一致不能证明每个文件的内容或标签语义一致。
使用之前要独立核对样本、划分、权重和入口行为。不要在进程里启动下载、子进程或
后台服务。PyTorch DataLoader 必须使用 `num_workers=0`。训练脚本自行保证不写共享
数据和已有模型。显存、CPU、内存和磁盘预算按协作模型执行。

### 多核与多项单卡实验

dev6 配合 research-3.3 或 3.4 可以在同一节点上并行运行多项实验，也可按显存预算共用
同一张物理卡。控制器没有固定的 GPU 作业总数或每主机作业数上限。每项均独立审核，
3.1–3.4 主机内存声明为 64–8192 MiB。3.4 支持[同机双卡](#同机双卡训练)，多进程 DDP 未开放。

普通新任务默认 `seconds = 0`，表示没有运行截止时间。要在到期时请求停止，填写
正整数秒数，可超过 7200 秒。例如 `seconds = 86400` 表示一天。旧模板、示例及
已有计划的正数时限继续生效。预览、提交与启动许可仍会过期。许可到期、断线或
关闭工作台都不会停止已启动的任务。需要停止时请在原 Attempt 上核对并请求取消。
受托 CPU 试验保留单独的时限和许可范围。

例如节点有 4 张空闲卡和 32 个可用逻辑核，可为各项分别填写 `gpu_count = 1`、
`cpu = 8`，满足内存、显存、时限和存储条件后依次预览与批准，让已放行的任务
并行运行。未指定 UUID 时在满足要求的卡中优先选择没有本控制器预留的卡。
预览不占卡。若两个预览选中了同一张卡，第一项预留后，另一项须重新评估并确认。
锁定 UUID 时只评估指定卡，条件不足会等待。

**显存预算** `min_free_mib` 应覆盖峰值与余量。3.3 和 3.4 不再用已占显存的绝对值
或是否存在 CUDA 进程筛掉显卡。启动前需要已知的整卡利用率和足够的空闲显存。

| 同一卡上的本控制器预留 | 启动时 GPU 利用率 | 显存条件 |
|---|---|---|
| 无 | 0–80%，含 80% | 实测空闲量满足申请 |
| 同一 3.3 或同一 3.4 部署，最近一次已确认运行，无未决取消或通信错误 | 0–100% | 实测空闲量和扣除本控制器预留后的余额都满足申请 |
| 旧版、启动待核实、发送未决、状态不明、取消待确认或身份不符 | 暂不可共用 | 保留原预留，先核对原 Attempt |

例如一张 24 GiB 卡上已有其他进程占用 4 GiB。任务 A 启动时有 20 GiB 空闲，声明
8 GiB。任务 B 最多再申请 12 GiB。即使 A 尚未用满预算，也不会分配更多。若 A
已经使用 8 GiB，当前空闲 12 GiB 时仍能申请 12 GiB，不会重复扣除。若实测只剩
10 GiB，B 最多申请 10 GiB。每项结束后只释放自己的预算。只要共用任务仍在，
预算会保留原有外部占用。工作台显示的「初筛可用」还受最新观测和身份核查约束。

利用率只在选卡和启动时检查。已运行的任务即使升到 100% 也不会因此限速或停止。
整卡采样无法区分各进程贡献。显存预算依赖协作，没有强制分区。训练峰值超出声明、
显存碎片或其他进程继续分配仍可能造成 OOM。

控制端会同时核对同一主机、地址组和启动身份，跨项目合并 CPU、内存占用，按完整
GPU UUID 核对预留。逻辑核数来自硬件观测，扣除本机预留后用于初筛。Runner 在
预检和创建进程时复核可见核数。发送前控制器还会从预检值扣除已有预留，避免
进程亲和性比硬件总量小时超配。Runner 用申请值设置 OpenMP、OpenBLAS、MKL 和 NumExpr
线程变量。不能据此推断其他用户的负载或系统配额。提交不明或取消未确认先核对原
Attempt。不能用新控制根绕过预留。

计划中有可用候选时，若另一入口出现 `SURVEY_STALE`，CLI 和工作台将其 CPU、内存
余额留空。这个入口的预留数只是计划中的记录，可能缺少同机其他入口的占用。
即使记录为零也要先核对节点身份、按许可重新观测并生成新预览。旧审批摘要不变。

在「节点与环境」查看协作预留、存储预算和另行批准核算的实际目录占用。
「预留来源」覆盖本控制器的所有项目，列出各项 CPU、内存、GPU 数量和匹配依据。
点击实验可核对原 Attempt。旧队列不显示内部标识。一个预留可能同时约束多个节点
别名，不能把各节点的计数相加来估算独立实验数。

### 节点存储预算

支持 `storage-budget-v1` 的控制端默认给每个节点 **100 GiB**。预算只用于本机判断
能否新增作业或部署，跨项目合计，**不含显存和主机内存**。站点授权、账号配额与
文件系统可用空间仍须分别核实。修改预算不会分配磁盘，也不会删除任何文件。

**为什么没有在途作业也会超额？** 试点版按 5 GiB 累计原始声明。一次实验仅工作区
64 MiB 和元数据 1 MiB 就要 65 MiB，再加源码、两路日志上限和产物合计上限。
每次部署还计入归档和 64 KiB。旧版即使作业已经结束也不调整这些声明。新版保留
原始数字供查账，按以下规则计算当前占用。

| 状态 | 存储预算处理 |
|---|---|
| 草稿、预览或已确认未发送 | 不占用。仅在准备阶段中断且确定未越过发送边界时，可用原有 `release-unsent` 流程核实 |
| 准备中、提交未决、运行、失联或仅请求取消 | 保留整笔申请。先核对原 Attempt 的回执 |
| 明确拒绝且没有启动子进程 | 保留可能已写入的源码和元数据 |
| 成功、失败或确认取消 | 核验终态后按封存日志和产物字节计入，另保留源码、元数据及至少 64 MiB 工作区。检查点合计大于工作区时按较大的值计入。启动或文件大小未核实时保守保留 |

**查看余额去了哪里。** 在节点卡片展开「存储占用明细」，或在原控制端离线查询
`research storage-budget --host worker --json`。`breakdown` 将当前计费分成六类。
各类分别列出占用字节、作业数和部署数，累计原始声明只供对照。

| 明细 | 含义 |
|---|---|
| `pending` | 仍在预留的作业，包括提交结果未明和未确认取消 |
| `reconciled` | 原控制端已核实提交未获受理，只保留源码和元数据 |
| `estimated` | 已有终态回执、尚未纳入目录核算的作业 |
| `installations` | 尚未纳入目录核算的部署 |
| `measured` | 核算成功的整批部署和作业，含已知留存下限 |
| `fallback` | 复测失败后保守计入的整批部署和作业 |

`over_limit_bytes` 是超过上限的字节数。`base_shortfall_bytes` 是再申请 **65 MiB 加
4 字节** 所差的总量，已包含超额部分。4 字节对应源码、两路日志和产物各 1 字节。
工作台一般按可读单位取整。当两个不同的数字会显示成同一个数时，节点占用与上限、
计划申请与余额会显示更细的差别。例如余额为 `65 MiB + 3 B` 时，基础申请仍差
`1 B`。命令行 JSON 保留精确字节。具体实验以计划显示的实际申请和缺口为准。
`STORAGE_BUDGET` 表示本机预算不足，`STORAGE_LOW` 表示目录观测的
可用空间不足。等待、归档队列和下载结果均不证明远端文件已释放。

**核算前先看范围。** 节点的「受管目录占用」和 `storage-budget` 的 `measurement`
只统计**当前关联的部署**。`attempts` 是可列入范围的终态尝试数，`pending` 是仍在
预留的数量。已确认未发送和本机已核实提交未获受理的尝试均不计入。其他入口或旧部署
仍计入节点总占用，不能从节点总作业数推算本次核算范围。

当 `blocked` 为 `DEPLOYMENT_BUSY` 时，先核对原尝试的状态。超过 `limit`（128 次）
时显示 `MEASURE_LIMIT`，不会擅自截取最近的 128 次进行抵扣。部署身份变化时按
[重启后的节点复核](#重启后的节点复核)处理。`measurement` 为空时没有可核实的范围。
即使 `blocked` 为空，也仍需单独批准连接并核对现场条件。

**核算留存。** 当前关联的部署空闲时，可单独批准 `research measure --host worker`。
该操作会连接原节点，检查受管目录、部署和回执，更新这批作业的占用。它只统计
文件元数据，另读 Runner、部署证明与回执。实测可收回未用的工作区余量，也可能
发现更大的缓存。按类别取逻辑字节和分配字节的较大值，再与已知留存下限比较。
重复核算不会重复抵扣。失败后保留估算与上次实测的较大值。工作台会标明最近尝试时间，
不会将失败时间当作成功核算时间。旧版观测只供参考，缺少分组时仅展示可核实的统计。
每次最多覆盖当前部署 128 次尝试、8,192 个对象和 12 层目录。超过范围仍按已有
有效证据及新增尝试的回执核算。此前的部署、未覆盖的尝试和在途作业继续计入。
数据集、已有环境和运行峰值不在实测范围内。

**调整单个节点。** 先在原控制端查看版本与当前预算。下例最后一行仅预览把
`worker` 提到 200 GiB 的影响。请根据长期实验的检查点、缓存、预计运行次数和站点授权选值。

```powershell
Invoke-LabMoor research capabilities --json
Invoke-LabMoor research storage-budget --host worker --json
Invoke-LabMoor research storage-budget --host worker --limit-gib 200 --json
```

核对 `capabilities.research.storage_policy` 为 `storage-budget-v1`。查看 `budget` 中的
`limit_bytes`、`charged_bytes`、`remaining_bytes` 以及预计的 `next_limit_bytes`、
`next_remaining_bytes`。`limit_source` 和 `next_limit_source` 分别解释当前和预期的
有效上限，`default` 为默认值，`configured` 为本入口配置，`related` 表示关联记录
设有更低的上限。即使两次查询的余额均为零，也应对照 `next_over_limit_bytes`
和 `next_base_shortfall_bytes`。如确认变更，在最后一条原命令上追加 `--confirm DIGEST`，
将 `DIGEST` 替换为本次返回的完整 `budget.confirm`。返回 `saved=true` 后重新查询。
`--limit-gib` 取 1 至 8,388,607 的整数。改用 `--reset` 同样先预览再确认，
恢复默认值并保留历史。初次部署前若尚无部署台账，查询只返回限额信息。

同名、同一容量组或同一启动身份的入口共用相关费用。控制端会沿历史部署查找关联。
例如两个地址曾同时指向一台机器，重启后只重新接入其中一个地址，另一地址的留存费用和
较低的上限仍然有效。每笔占用只计一次。没有新的启动标识时，仍按已知名称和容量组核算。
调高只对核准的端点生效，匹配到更低的显式上限时从严。调低后余额最低显示为零，
已有作业仍可核对和恢复。额度或计费结果变化后须重新评估和批准计划。
查看[版本切换清单](26-version-coexistence.md#操作员切换清单)，
不要让旧应用继续写同一控制根。

### 既有部署与升级

**已有 research-3.1 或 3.2 部署**继续按整卡预留，并要求已用显存不超过
1,024 MiB、利用率不超过 5%、没有计算进程、时限为 1–7200 秒。3.1 每项至多 2 核。
不满足旧版条件时，预览可能返回 `RUNNER_GPU_LIMIT`、`RUNNER_TIME_LIMIT` 或
`RUNNER_CPU_LIMIT`。dev6 全新安装使用 3.4。若要升级既有 3.1 至 3.3 部署，先按
[维护窗口清单](26-version-coexistence.md#操作员切换清单)切换控制端，确认旧客户端
已停用、节点没有在途预留、原部署自检通过、调查有效且有权安装。在交互终端
单独审阅下列命令。原安装使用协作存储时，须再次检查风险并加 `--cooperative`。

```powershell
Invoke-LabMoor research install --host worker --upgrade-runner --json
```

它只在原根新建独立部署，握手通过才关联未来作业。重新观测并为新任务生成计划。
旧选项 `--upgrade-cpu` 仅用于从 3.1 到 3.2，不能与新选项合用。
历史实验继续使用原目录和原 Runner 恢复，所有部署都计入存储。核算实际目录占用只针对当前关联。若安装
回执已落盘但握手失败，再次审阅同一操作只补握手。安装本身结果不明时停止，
保留原记录。身份、挂载变化或仍有预留时先核对原因。不要重置配置、删除旧目录。

### 同机双卡训练

dev6 的「新建实验」可选双卡。请先确认目标节点显示 research-3.4 和可用的 PyTorch 环境。
旧节点遇到 `RUNNER_GPU_COUNT` 时，须在独立获批的维护窗口升级。
已改变启动或存储身份的节点先看[重启后的节点复核](#重启后的节点复核)。

- 在作业配置中填写 `gpu_count = 2` 和每卡 `min_free_mib`。默认同机自动选两张卡。
  手动选择时用 `gpu_uuid` 提供两个不同的小写完整 UUID，顺序对应 `cuda:0`、`cuda:1`。
  两张卡分别满足可用显存和利用率要求。若其中一张不满足要求，整项等待。
- 一次启动只产生一个受监督的 Python 进程。LabMoor 逐卡执行同步运算并核对物理身份。
  训练代码须使用两张卡。原有的单卡数量断言、固定设备号和模型分发逻辑要由作者复核。
  禁止另起 `torchrun`、多进程启动器或数据加载子进程。
- 参考[配置](../examples/research/dual.toml.example)与[示例](../examples/research/dual_train.py)。
  导出示例后可审查 `dual.local.toml` 与 `project/dual_train.py`。示例使用
  [PyTorch DataParallel](https://docs.pytorch.org/docs/2.9/generated/torch.nn.DataParallel.html)
  并回传每个样本的设备序号，核对每批均分，再记录训练、验证和独立测试指标。
  训练批量 768，每卡 384。主卡汇总输出和梯度，请为较高的峰值留余量。
  `--device cpu` 仅用于显式本地检查。双卡模式发现设备数不符会停止。

升级时原目录和历史留存仍计入存储。若[节点存储预算](#节点存储预算)余额低于新任务
声明所需空间，即使显卡空闲也无法提交。请查看具体计划，另行核对留存策略。

### 验证现有语音项目的分类头

如果项目有可独立导入的单文件 `SuperbBaseModel`，可只验证这一层。构造参数须为
`input_size`、`output_size` 和 `hidden_size`，前向输入形状为 `[8,7,16]`，
输出为 `[8,4]`。先人工检查文件与许可。静态签名检查无法判断 Python 是否可信。
命令只读指定文件和本机登记，不会运行项目、解析训练配置或下载依赖。

```powershell
Invoke-LabMoor research prepare-head --project headcheck --directory PRIVATE_PROJECT --file subdir/head.py --copy-to NEW_PRIVATE_FOLDER --host WORKER --environment RUNTIME --json
```

确认来源、目标、模块摘要和运行范围后，在同一命令末尾添加 `--confirm REVIEW_DIGEST`。
默认声明 CPU，若另需准备单卡版本，必须在预览和确认中都提供 `--gpu`。
新目录中只有 `project_head.py` 和 `check_head.py`。返回的 `records` 是控制根内的
私有相对位置，含来源清单、`project.local.toml` 与 `run.local.toml`。
没有自动登记、确认或提交。请按上文核对待登记副本，登记后可用
`research plan --file RUN_LOCAL_TOML --json` 核对声明，仍需获得本次运行批准。

验证需要运行环境提供 NumPy 和支持 `weights_only=True` 的 PyTorch。固定随机种子，
只更新一次参数，将指标写到 `metrics.json`，保存 `head.pt` 后比对本进程刚生成的
字节并核对重载输出。不要把第三方权重当作验证输入。每次都以独立输出位置运行。
这一步不涉及真实数据、预训练特征、原实验指标或多进程训练，详见
[ADR-0027](adr/0027-research-source-preparation.md)与[实机 CPU 记录](evidence/P05/classifier-head-field.md)。

在「概况与指标」查看更新前后损失、更新张量数和重载最大误差。只把这些数值用于
验证流程，不能用合成输入比较模型质量。先补齐 `metrics.json` 再核对检查点，能直接
检查生成端报告的完整摘要。

## 先核对实验输入

「新建实验」顶部的「源码、环境、资源、输出」可跳到各组设置。「逐项编辑参数」
按实际 argv 位置调整顺序，每项一个字面值，保留空格与引号。返回或按 Esc 放弃本次
对话框的更改。最多 64 项，每项最多 512 个可打印字符。不要提供命令串或凭据。

点击「核对配置」，在本机检查选中文件、入口、参数、输出名和资源限制。点击提示旁的
字段名可返回修改。结果还会按节点列出环境和数据、模型登记的缺项。必须在同一候选
上同时具备所选输入，分散到不同节点不能合用。此时未检查 GPU 余量、实际包兼容性、
目录可读性或当前部署，也不创建计划。改动表单后结果清空，请重新核对。

核对通过后，工作台在保存草稿或生成计划时比对同一输入摘要。源码或引用发生变化时
重新检查。若使用 CLI，可以明确附上上一步返回的 `check.checked`。核对结果不是执行许可。

```powershell
Invoke-LabMoor research check-settings --file run.local.toml --json
Invoke-LabMoor research plan --file run.local.toml --checked REVIEWED_INPUT_SHA256 --json
```

若使用模板、`--source-run` 或 `--baseline-run`，两条命令应保留相同的选项。
提交前仍要在新鲜观测下生成放置预览，并批准当次具体合同。见
[ADR-0032](adr/0032-input-review.md)。

## 保存离线草稿

从 dev25 起，可用同一份冻结文件[创建参数矩阵](45-research-matrix.md)，批量准备不同参数和重复试验。每个成员保留独立计划与审阅记录。

已登记项目和节点后，即使连接中断也可以准备实验。节点页的「本机登记」只核对操作者、
本地配置及登记审计，环境名称和资源目录与原 Run 的实际启动证据分开。原实验「配置与证据」
还可核对是否仍指向同一前缀或物理目录。「新调查」须使用同一部署的后续有效调查。
身份隔离时不会展示巡检缓存，环境与目录是否可用仍然未知。

1. 在「新建实验」选项目，选择入口和快照内的文件。也可以在历史实验选「复用配置」。
   「冻结快照」沿用原文件集，「当前源码」重新读取已登记工作树。检查输入、参数、
   环境、引用、资源需求、候选与输出。离线时选择「由控制端选择」显卡。
2. 点「保存离线草稿」。控制端按白名单、大小和内容策略检查所选文件，保存清单和本机
   冻结副本，内容相同的副本复用。至少一个候选须同时登记选定的环境和所有目录。
   这一步不查询设备，不预留，不建立执行合同。再次保存会产生独立草稿。
3. 通过「查看本机草稿」重开，核对摘要，另存模板或创建参数变体。变体继续使用
   冻结文件。在「查看配置」可改选当前源码，与保存时的文件逐项比较。
4. 恢复原节点并刷新观测后，选择「重新评估」替换原草稿，或在表单生成独立计划。
   重新评估仍使用草稿冻结的原文件，必须保持项目登记范围有效。仅对真正就绪的
   新计划开放单次人工确认。撤下草稿不会删除证据，恢复连接不会触发提交。

## 预览并提交一次

「项目 → 新建实验」选择入口、实际需要的文件、环境和候选节点。参数区**每行一个
argv 元素**，参数和值各占一行。无需添加 shell 引号。物理显卡可在界面选择，
实际以完整 UUID 绑定。GPU 方式需要可信既有环境、至少 1 MiB 的最低空闲显存声明
以及能在该环境运行的程序。单个 Python 进程可用一张卡或同机两张卡。既有前缀按明确的
解释器和包目录启动，默认不执行激活脚本。仅在确有需要且已核准时勾选前缀的 `lib`。

候选卡的空闲显存显示原观测。可共用时还显示本控制器的预留和初筛可用量。
实测空闲量不足时显示 `VRAM_LOW`，仅预算不足时显示 `VRAM_RESERVED`。
驱动、利用率、容量或显存数据不完整时，初筛不放行。Runner 仍在预检、提交和启动时
复核物理身份、分区状态和实际资源。页面显示的「目标卡」仅指计划中的位置。
版本差异见[多核与多项单卡实验](#多核与多项单卡实验)。

| 选项 | [CPU 示例](../examples/research/cpu.toml.example) | [单卡示例](../examples/research/gpu.toml.example) |
|---|---|---|
| 文件及入口 | `linear_fit.py` | `spirals.py` |
| 运行时 | 系统 Python，1 核，512 MiB，60 秒 | `training`，导入 `torch`，1 核，4096 MiB，180 秒 |
| 计算 | 合成回归，30 步 | 合成螺旋分类，500 步，空闲显存至少 2048 MiB |
| 结果 | `metrics.json` | `metrics.json`，远端 `epoch.pt` |

命令行与图形界面共用预览记录。将配置里的 `worker` 和 `training` 替换为本机已登记
的标识。对于多个候选节点，`hosts` 填多个不同 ID。各候选必须具有符合要求的环境
和资源别名。预先审核项目与预算后，只选择其中一个示例生成计划。

```powershell
$Spec = Join-Path $Kit 'gpu.local.toml'
Invoke-LabMoor research plan --file $Spec --json
```

在「实验记录」的计划区检查源码快照、环境指纹、候选资源与等待或拒绝原因。确认
所选主机、设备、时限和产物。预览最多 5 分钟，观测或预留更早失效时需要重新预览。
等待的计划不会自行提交。选择界面的提交确认，或在交互终端使用**同一份计划**返回的
`id` 和 `confirm` 执行一次。按终端提示核对内容和输入确认词。不得同时走两条路径。

```powershell
Invoke-LabMoor research launch --plan PLAN_ID --confirm PLAN_DIGEST
```

提交前复核硬件、节点、部署、源文件和批准。启动后核对解释器、包版本、GPU 的
CUDA 上下文和实际设备。提交回执只是接受证据。查看「实验详情」的事件与退出状态来
确认是否成功。不要把一次 GPU 预览或静态检查当作实际运行。

环境表的「最近运行时核验」取自相同指纹的 `ready` 事件，可跳到相应实验。
「配置与证据」展示提交前预检和进程创建前复检。CPU 核数和可用内存是当时的
节点观测，显存空闲与已用分两次采样。设备运行时报告的进程可见显存可与硬件
总量不同。「概况与指标」和「结果对比」另按节点事件计算两段时间。创建进程至
退出包含环境加载等开销，入口放行至退出从 `started` 起算。两者精确到秒，
时钟倒退或缺少起止事件时不估算，也不代表 GPU 核函数耗时。

### 人工队列、整理与重试

打开「实验队列」，点状态、项目和优先级筛选，再按页查看匹配的计划（每页最多 25 项）。
计数覆盖全部未关闭计划，匹配总数单独显示。同一标签页重新读取台账会保留筛选。
「离线草稿」尚未放置，未过期合计另含待确认、等待和阻塞。需复检属于等待的一部分。
过期计划单独查看，不能直接提交。编辑中的有效计划即便翻出当前页也能继续查看。
「全部草稿与过期计划」另按最近创建顺序翻页。命令行示例为
`research dashboard --queue local --project example --priority 0 --page 1`。

活跃计划按本机高、普通、低优先级排序，同级新建的在前。点击优先级调整顺序，重评后
沿用原优先级。优先级不改变节点排名、准入、实际资源预留或提交权限。没有后台调度。

在详情选择「整理实验」，可写入最多八个标签和一条 320 字内的单行备注。不要输入私人
身份、原始数据、密码或路径。实验结束后可勾选本机归档，取消勾选即可恢复显示。
实验记录支持按项目、组、状态、环境、节点、标签、归档和创建日期筛选，起止日期包含
当天，按工具栏时区计算。检索框也匹配备注。当前页签内重新读取台账保留筛选。
这些信息不改变原提交或远端文件。两次并发修改只接受匹配当前修订的一次。

原 Run 只有一次 Attempt，自动重试为零。已接收、进程创建、入口放行、退出分别记录。
提交或取消结果不明时，保留资源并先核对原尝试。仅在失败、拒绝或取消已核实后开放
「准备重试」，先生成本机冻结草稿。核对来源并点「重新评估」后，在新计划上重新
批准。本次 Run、Attempt 和提交摘要独立。原实验的执行结果、许可消耗与记录保持不变。

### 核对快照中的改动

生成预览后使用「核对文件」。从旧实验复用配置并选择当前源码时，核对新增、修改、
移除和未变的相对文件名，点击摘要复制完整 SHA-256。改名显示为一项移除和一项新增。
「提交实验」再次显示同一清单。核对后如果需要修改，返回编辑、重新生成计划，再审阅。
旧版未就绪计划可能只保留了快照摘要，没有逐文件清单。

在「实验详情 → 配置与证据」查看已记录快照。「结果对比」可将同一项目的任意一列
与首列对照。在终端指定计划或已有 Run，可用 `--against` 覆盖原基线。

```powershell
Invoke-LabMoor research snapshot --plan PLAN_ID
Invoke-LabMoor research snapshot --run RUN_ID --against BASELINE_RUN_ID
```

以上查询只读原台账，不读取工作目录、正文或远端文件。文件相同不能证明入口、
参数、环境和数据一致。用「本机自检」另行核实保存的源码内容和执行证据。

如需重读已登记工作文件，项目页用「核对当前文件」，配置实验时用「核对已选文件」。
有历史时自动对照同一登记最近的实验。选择冻结来源时不读取当前文件。
CLI 默认核对整个登记清单。可重复指定 `--file`，并用 `--against` 选定同一登记的一次实验。

```powershell
Invoke-LabMoor research working --project audio --file train.py --file config.yaml --against RUN_ID --json
```

查看对照时，「移除」表示未纳入本次选择。Git 计数只覆盖这次选择的文件，
分别比较提交与索引中的内容标识、工作文件原始字节与索引，以及未跟踪项。
不执行 Git 筛选程序，不比较权限位。换行转换可能导致不同。此操作只返回
相对文件摘要和来源证据，不冻结源码、不更新计划、不传输。若发现登记或索引
变化，请重新读取台账并核对文件。计划与提交仍会独立核对所选来源。

### 模板、变体和比较

从详情保存本机模板。选择已有模板后点击「载入模板」才会替换当前配置。
「起始模板」标明表单来源，后续修改以这次预览和确认的参数为准。
已封存实验可固定原快照或改用当前文件。修改预览时可以只替换
某一个参数元素的 2 至 6 个字面值。每份新计划独立审批。模板不保存执行许可。
CLI 也可使用 `plan --template TEMPLATE_ID`，添加 `--file` 指定覆盖项。
`--source-run RUN_ID` 使用原封存文件，`--baseline-run RUN_ID` 以旧实验为基线读取
当前文件，两项互斥。

实验记录勾选 2 至 4 项，在「结果对比」核对登记、组、参数、源和数据差异。
曲线只来自已取回的数值记录。每列可以单独切换 JSON 或 CSV 来源。要显示分数
算术差，各项须来自同一份可核验的项目登记，汇总还要满足相同任务、划分、样本数、
数据引用和单位等条件。首项为对照，仍需独立确认真实数据和评估协议是否可比。

同名项目换了目录或文件允许清单，即使脚本相同，也可能看到
`DIFFERENT_REGISTRATION`。无法核实当时的登记时会看到 `REGISTRATION_UNKNOWN`。
两种情况都保留各列原值，隐藏整组分数差值。属于同一份历史登记的实验仍可比较。
复用旧实验或草稿时还需核实当前登记。关联变更后，可在新登记下独立准备草稿。

### 保存本机实验报告

在详情选择已核验的指标来源，点击「生成报告」。或选择 2 至 4 个有终态回执的实验，
按当前对照顺序选择各自来源，在对比页生成报告。核对实验编号、来源摘要和行数后，
点「保存到本机」。无法核验原 Runner、审批、快照或结果片段时，先做本机自检。

```powershell
Invoke-LabMoor research report --run RUN_ID --metric metrics.json --json
# 核对上述结果再使用返回的 confirm
Invoke-LabMoor research report --run RUN_ID --metric metrics.json --confirm REVIEW_DIGEST --json
```

可重复 `--run`。CLI 的 `--metric` 对全部选中项生效。没有指标或只有一种有效
来源时可省略，多个可用来源要明确指定。不同文件名可在工作台逐项指定。确认前
有变化时重新核对。返回位置是原控制根下的 `research/reports/REPORT_SHA256/`。

- `report.json` 的 SHA-256 与目录名相同。包含 Run、Attempt、时刻、申请量和来源
  摘要。`files` 按序号列出远端回执和本机核验标记。`metrics.file_index` 从 1
  开始指向实际指标文件。远端检查点不提供内容摘要，不能据此推断已经下载或核验。
  新导出 2 至 4 项且各项均有指标时，使用 `labmoor-research-report-v3`。
  每个实验列出 `runner_version` 和 `runner_sha256`，顶层 `comparison_sha256`
  按列顺序绑定原计划和登记证据。报告不列出登记标识或源码目录。旧版应用无法
  从 v3 报告生成事件文件，请用支持 v3 的版本在原控制根操作。
- 没有比较表时沿用原格式。同一 Runner 版本用 v1 的顶层 Runner 字段，多版本
  用 `labmoor-research-report-v2` 的逐项字段。已有 v1 和 v2 报告中的差值
  未核对登记。要按新规则解释结果，请重新生成比较，另存报告并保留原件。
- `measurements.csv` 按实验序号、区段和行序号列出指标。`history` 是历史样本，
  `summary` 是单独的结果汇总。只有末行的 CSV 不会重复写成独立汇总。每份来源
  保留最近 1,024 个历史样本，超出后 `limited=true`。空值表示缺失，分数使用原值。
  不用日志补齐分数。没有核验指标的实验只在 JSON 中保留证据。
- 核对 JSON 中的 CSV 摘要与行数。保留冲突提示。完整传输无法保证研究结论正确。
  报告不含原始日志、参数、真实节点和私有路径，仍须按私有研究结果保管。

进入「已保存报告」，在目录中按 Run 找到对应项，或输入完整报告摘要[复核旧报告](48-research-report-library.md#复核旧报告)。
dev30 起可将复核后的历史行[提取为 JSONL 和来源索引](50-report-series.md)，再在独立 CPU 工作台选择是否导入。
点曲线上的位置可核对 CSV 原行。要看后续变化，选择「切换到当前 Run」。

保留原控制根和报告摘要。补同步日志或指标后，旧报告仍只使用当时核验过的来源。
重开时会复核当前全部证据，并按原状态重新生成 JSON 和 CSV，要求逐字节一致。
出现 `REPORT_HISTORY_UNAVAILABLE` 时，现有记录不足以在限额内确认原状态。
请保留原件并先做本机自检。若要使用补充数据，重新预览并单独确认新报告。

### 训练追踪

在「新建实验」填写实验说明 `description`（至多 240 字符）和数据集标签
`dataset_label`（至多 96 字符）。两者均可省略。写明本次改动、实验目的或数据划分，
避免私有路径、账号和密钥。作者文字随本机计划审批留存，数据集的实际绑定仍以
登记引用为准。已启动的实验可在「整理实验」单独补充备注。

从「实验记录」点击运行中的进度，或打开「实验详情 → 训练追踪」。
页面区分从提交到上次核对的时间、脚本上报用时、已退出入口的运行时长以及日志同步时间。
没有同步过日志时先核对原 Attempt。明确批准跟踪后才会增量读取。
仅需查看本地副本时可运行前两条命令。第三条会请求远端读取授权。

```powershell
Invoke-LabMoor research progress --run RUN_ID --json
Invoke-LabMoor research progress --run RUN_ID --history --json
Invoke-LabMoor research follow --run RUN_ID --minutes 60
```

| 授权上限 | 最多轮数 | 最小间隔 |
|---|---|---|
| 默认 3 分钟 | 12 | 10 秒 |
| 15 分钟 | 45 | 20 秒 |
| 60 分钟 | 120 | 30 秒 |
| 240 分钟 | 480 | 30 秒 |

每轮按原游标仅同步 stdout、stderr，各至多 512 KiB。先到轮数或时间上限即停止。
工作台切到后台、离开实验、主动停止、失联或状态待核对也会中断续读。下一窗口需重新批准。
停止跟踪不会取消实验。终端不带 `--json` 时逐轮向 stderr 输出摘要。
只有工作台与交互终端可申请长窗口。

**作者接入**　无需 SDK。按固定间隔输出 UTF-8 JSON，每行至多 4096 B 并立即刷新。
例如在每次完成验证后，使用实际计数和测量值。测试集只在已经完成测试时上报。

```python
import json

print(
    json.dumps(
        {
            "stage": "train",
            "step": step,
            "steps": total_steps,
            "epoch": epoch,
            "epochs": epochs,
            "elapsed_seconds": elapsed,
            "train": {"loss": loss.item()},
            "lr": learning_rate,
            "validation": {"accuracy": val_acc, "uar": val_uar},
        },
        allow_nan=False,
    ),
    flush=True,
)
# After test evaluation
print(
    json.dumps(
        {"step": step, "stage": "test", "test": {"accuracy": test_acc, "wf1": test_wf1}},
        allow_nan=False,
    ),
    flush=True,
)
```

支持训练、验证、开发、测试和评估的指定标量，详见[字段与格式](../src/labmoor/research/training.py)。
`elapsed_seconds` 和 `eta_seconds` 单位为秒。准确率等比例建议填 0 到 1 的小数。
可提供含时区的 `timestamp`。只提供当前步号时不估算百分比。普通文本如
`step 8/30 loss=0.5 val_accuracy=75%` 和少量已核实的固定列格式也可识别。
未上报的指标保持未知。脚本仅在结束时写文件，运行中就无法展示其中的数值。

stdout、stderr 和每份已核验 JSON 或 CSV 结果分开查看。日志每路最多取末尾 2 MiB、
约 8192 行、1024 条采样。运行中缺换行的末行等下次读取，截断末行不画点。
结果文件至多 2 MiB，JSON 用 `history` 数组记录序列，顶层汇总不追加为训练步。
可按指标切换横轴，查看原值和指数平滑值。横轴重复或回退时分段绘制。
平滑仅影响显示。无需启动远端 Web 服务。原有离线 TensorBoard 导出仍独立使用。

### 在本机查看 TensorBoard 曲线

保存报告后，在对话框中点「预览 TensorBoard 曲线」，核对每个实验的横轴、步数、
标量数量与跳过原因，再点「保存事件文件」。已有报告可用相同的原控制器执行

```powershell
Invoke-LabMoor research tensorboard --report REPORT_SHA256 --json
Invoke-LabMoor research tensorboard --report REPORT_SHA256 --confirm REVIEW_DIGEST --json
```

`REPORT_SHA256` 是 `report.json` 的完整摘要。文件生成在该报告的 `tensorboard`
子目录。`index.json` 记录每个实验的文件路径、字节数、标签、步数和 SHA-256。
只允许已核验的历史记录，按 `step`、`epoch`、`iteration` 的顺序寻找严格递增的
非负整数横轴。没有可用横轴、没有历史或没有数值时明确跳过。不会自动补点或排序。
曲线使用单精度标量，精确比较请用原始 CSV 或 JSON。**横轴选 Step**，事件时间
统一取终态回执时刻，不能用 Wall 或 Relative 推算每步耗时。

Windows 候选版在普通本地路径可读原报告的前提下，支持更深的事件子目录。
外部查看器和上游报告仍可能受路径上限约束。新建控制器宜选短路径。
不要为缩短路径移动活动控制根，也不要传入 UNC、设备路径或用映射盘代替本地盘。

可选的本机查看器使用独立的既有 TensorBoard 环境，保持与控制端分离。先核对导出
目录内容，仅在本机可信账户中运行，使用空闲端口。以下已知文件夹只含本次导出。

```powershell
$LogDir = Join-Path $Store 'research/reports/REPORT_SHA256/tensorboard'
tensorboard --logdir "$LogDir" --host 127.0.0.1 --port 6006 --load_fast false
```

在本机访问 `http://127.0.0.1:6006`，结束时在对应终端按 Ctrl+C。
LabMoor 不启动查看器。禁止将整个控制器根作为日志目录，禁止外网绑定和端口转发。
不支持训练端的原生事件文件同步。开发者可按 [ADR-0022](adr/0022-local-tensorboard.md)
在临时环境独立安装 TensorBoard 2.22.0 后使用
`python -I -B tools/check-tensorboard.py --source` 检查合成曲线互操作性。

## 结果和同步中心

dev22 起可[分别核对原始副本、分析文本、下一批与生成端声明](42-transfer-review.md)。
「下一批」先核对指定实验的同步待办，不连接服务器。选中某项后「离线核对」只读
本机已保存的字节并与台账核对。对大文件可能需要较多本机磁盘读取，按需逐项使用。
仅有分段副本时，原文件的剩余量可以是零，分析文本仍需按原审批流程补齐。

在「结果与检查点」按类型查看每次实验声明的文件。在「同步中心」切换待取回、
本机待办、部分取回、异常与截断、已核验或全部。两页使用同一份台账，每页 24 项。
可先限定「项目登记」，再选「实验范围」，也可从实验详情选择「在同步中心查看」。
筛选在当前标签页内共用。顶部数字覆盖所选范围的所有文件，页签各自计数，
待取回也含纯索引。切换登记停止后续读取并清空勾选。点「清除筛选」恢复全局范围。

本机只读命令无需 SSH。第二条的 `SCOPE` 使用项目卡片或 `dashboard.project_groups`
中的完整 `project_scope`，第三条用实际 Run 标识替换 `RUN_ID`。

```powershell
Invoke-LabMoor research files --project audio --filter pending --page 1 --json
Invoke-LabMoor research files --project-scope SCOPE --filter checkpoint --json
Invoke-LabMoor research files --run RUN_ID --filter partial --json
```

`--project` 限当前已核对登记，与 `--project-scope` 二选一或都省略。
两者均可和 `--run` 合用。登记不明或范围冲突返回 `PROJECT_CHANGED`。
`files.totals` 和 `files.counts` 先按范围统计，`files.items` 再按类型或状态分页。
命令行页码从 1 开始，`files.page` 和 `files.last` 从 0 开始。
仅查看已记录的文件进度，不发起下载或复核磁盘内容。

选取一次实验后，在同步中心的本页勾选 1 到 3 项封存日志或小产物，点「核对补齐」。
确认同一个原 Attempt 的文件名、每轮上限和连接预算，批准后才开始。切换实验、页签或翻页
会清空勾选并停止后续轮次。检查点仍需逐件批准。参见 [ADR-0035](adr/0035-sync-selection.md)。

总览的已核验数来自上次整份读取完成时的回执。要重新检查本机分段和摘要，选择「本机自检」。
截断日志完整核验只覆盖已封存部分。历史成功不代表当前远端文件可访问。

若原文件身份变化、封存长度小于已观测长度，或等长时摘要冲突，候选版会标出
`OUTPUT_CHANGED` 并停止续读。仍能查看本机已取回的日志片段和移除待办，请核对原
Attempt 和文件身份。跟踪中观测过期时先核对原状态。撤销时已经发出的读取可能完成，
已提交的片段保留。再次读取必须重新核准。

| 信息 | 如何解读 |
|---|---|
| 本机 / 远端 | 本机已记录偏移及封存大小，未封存日志可显示上次已知长度 |
| 未取回字节 | 封存大小扣除已记录偏移，包括只有索引的检查点。未知长度另计 |
| 完整核验 | 已核验副本数只计整份文件。已核验字节还包括按区间独立核对过的部分下载。旧日志游标在验尾前单独显示 |
| 加入待办 | 按原提交、文件种类与名称记录，随时可以移出。不会建立 SSH 或保留将来执行权限 |
| 核对取回、继续取回 | 只对可恢复的原尝试开放。日志、小型结果沿用逐轮受限读取，先核对操作、对象和连接预算 |
| 远端索引 | 只具备索引时可定位。仅能通过另行批准的独立传输功能取回内容 |

开始读取后停止、切换页面或关闭页签将阻止后续轮次，已发出的读请求可能返回。
再次打开需要重新核对并批准。节点页标注观测时间和成功记录，失败后的历史数值仅供参考。
可共用的 research-3.3 和 3.4 任务按显存预算累计，旧版和未核实的任务仍保留整卡。
实际使用、观测空闲、已预留预算和可申请余额分别核对。
工作台只了解本机协作预留，不能据此排除其他用户占用。身份隔离时仅用历史提交与启动
证据说明当时选用的硬件，隐藏所有实时可调度值。

### 单文件分段取回

在同步中心、结果页或实验详情，选择一个已封存的「分段取回」或「按区间取回」。
仅当你有权限将该文件保存在当前私有控制端时，才核对源节点、原 Run 和 Attempt、
大小、文件身份、所需连接与本机位置后确认。待办不会自行执行。原节点隔离期间只能
查看历史记录和核对已有本机副本。候选协议见 [ADR-0026](adr/0026-selected-object-transfer.md)。

1. 当前只支持一个非空、至多 16 GiB 的终态产物或检查点。原回执须列明对象且无
   文件错误。操作限 180 秒，最多 16 次连接，每段至多 32 MiB，合计不超过 512 MiB。
   每次都校验原身份、部署、回执和已打开的文件。服务端仅读取所需区间。
2. 点击「暂停取回」或离开页面可阻止后续连接。中断时保留已完整核验的区间，
   未完成的一段需重读。重新打开后核对进度，再批准「续传」。原审批不能重复使用。
   每次恢复先检查既有分段。来源发生变化、证据有冲突或本机空间不足时停止。
3. 收齐后自动在本机组装并独立核验。若在发布期间意外关闭，选「本机核验发布」。
   只有上次已固定身份的文件能继续发布，不覆盖任何其他文件。「核对分段」和
   「核对副本」仅在本机重读校验。后者列出完整 SHA-256 与控制根内的相对路径。
4. 请预留两份文件的空间和额外余量，失败连接也可能留下证据。本机控制根下
   `transport/objects` 存放双流证据，`research/downloads/OBJECT_KEY/verified.bin`
   存放最终副本。不要上传、执行或自动加载内容。「按区间取回」保留原字节，
   生成图表和实验报告仍需使用「补齐」取回可解析的文本指标。
5. 旧检查点没有生成时的内容摘要。首次成功取回会固定文件身份、大小和时间属性，
   无法证明在此之前文件内容从未变化。共享账号下仍需信任其他使用者遵守约定。
   [现场一次验证](evidence/P05/classifier-head-field.md)只覆盖一个新生成的 3,037 字节
   检查点。多段续传和故障注入只在本机验证。

### 已核验原始副本，为什么还没有指标

例如，已按区间取回 `metrics.json`，同步中心显示「已核验」和「余 0 B」。
这是文件的原始副本进度。生成图表、报告或核对生成端声明还需要单独核验分析文本。
只想保留原始文件时无需操作。需要分析时，可按以下步骤处理。

1. 在「同步中心」或「结果与检查点」打开「已核验」，找到原实验的文件，选择
   「补齐文本」。也可以在实验详情勾选文件，点「补齐已选文件」。
2. 核对原 Attempt、文件名和连接预算，再批准。首次从头读取，暂停后
   从上次文本进度继续。若只需下一段，在详情选择「同步文本」，每次最多 512 KiB。
3. 「本机自检」分别核对日志和文本、分段取回的原始副本。同步汇总按同一文件
   计一次。两份内容在本机独立保留。来源不符或副本异常时，先核对原记录。

读取文本需要原节点可用。工作台不会自行发起文本读取，也不会把原始文件直接送去解析。
检查点不支持补齐文本。参见[原始副本与分析文本验证](evidence/P06/dual-copy.md)。

### 核对生成端写入的摘要

建议项目在关闭检查点后将实际字节数和 SHA-256 一并写到本次的 `metrics.json`，
在写入数据时顺便计算摘要。可直接使用 `prepare-head` 的原始格式。其他项目可加入
`labmoor_checkpoints_v1` 字段，下例仅说明格式，必须替换文件名、字节数和摘要。

```json
{
  "labmoor_checkpoints_v1": {
    "epoch.pt": {
      "bytes": 8192,
      "sha256": "0000000000000000000000000000000000000000000000000000000000000000"
    }
  }
}
```

1. 在同一实验勾选并「补齐」不超过 2 MiB 的 `metrics.json`。按区间取回的原始二进制
   不参与这一步。只有通过完整核验、能严格解析的 JSON 对象可提供声明。
2. 再取回完全同名的检查点。发布前比对大小和摘要。声明无效或冲突时保留原分段，
   请检查原始证据，不要反复发起下载。如果传输先完成，补齐指标后可点「核对副本」，
   命令行为 `research download-check --run RUN_ID --key OBJECT_KEY --json`。
3. `metrics_matched` 为真表示同一次实验的生成端摘要与本机内容一致。没有已知声明
   时只核验传输和组装。已发布后出现的冲突会在「核对副本」和本机自检中报错，
   不自动移除原件。禁止将摘要匹配当成反序列化许可。见
   [ADR-0034](adr/0034-checkpoint-source-digest.md)。

终端使用 `research detail` 返回的 `files[].key`。第一条会在交互终端申请
本次取回权限。后两条只在本机执行，最后一条仅用于已收齐且尚未发布的文件。

```powershell
Invoke-LabMoor research download --run RUN_ID --key OBJECT_KEY
Invoke-LabMoor research download-check --run RUN_ID --key OBJECT_KEY --json
Invoke-LabMoor research download-finalize --run RUN_ID --key OBJECT_KEY --json
```

## 重新连接

如有站点另行批准的直达 SSH 或机构 VPN 入口，参见[备用路线手册](25-recovery-routes.md)。
工作台在实验的「配置与证据」里提供独立审核，沿用原 Run 和 Attempt。没有获批入口时
仅使用下面的原通道手续。

1. 在原本机账号下用原来的 `$Store` 打开工作台，或离线执行以下命令。找到原 Run、
   Attempt、快照指纹、放置和最后观测时间。不要从旧计划另发一次。

   ```powershell
   Invoke-LabMoor research dashboard --json
   Invoke-LabMoor research verify --json
   Invoke-LabMoor research detail --run RUN_ID --json
   Invoke-LabMoor research verify --run RUN_ID --json
   ```

   总览「本机自检」面向所有研究实验。「配置与证据 → 核验本机记录」只检查本条和
   原部署。`verify` 不会创建账本、刷新远端或读取私钥。检查包括本机 SQLite、
   原授权与提交、启动预检、事件链、Runner 归档、冻结快照和已取回的字节。
   `verification.ok` 为真只表示检查范围内没有发现本地证据冲突。远端作业可能失败、
   状态过期、输出缺失或文件尚未取回。`remaining` 包括可补齐的封存项，可能与
   `partial` 重叠。`checkpoints` 是有元数据的远端文件数。某项校验失败时保留报告，
   检查 `issues`，不要覆盖原件。导出后的外部副本和原始传输记录不在自检范围内。

2. 如需实际更新，核对网络与信任，再在原 Run 详情中选择状态核对，或使用
   `Invoke-LabMoor research status --run RUN_ID`。每次恢复重新批准，只能访问原
   Attempt。网络不可达或回执缺失时保留记录和预留。不得因此断言失败或换机重投。
3. 选「日志」增量取回 stdout 和 stderr。运行中可批准[限时跟踪](#训练追踪)。默认 3 分钟内最多 12 轮，
   每轮间隔至少 10 秒，可在训练追踪页选择更长的期限。切换到后台或离开该实验会停止后续读取。搜索仅针对已在本机
   的脱敏内容。CLI 的 `follow` 在终端持续读取至条件结束，退出后不会形成后台任务。
4. 「结果文件」中选择 1 至 3 项，每轮每项最多 512 KiB。已封存结果可选「补齐」，
   一次批准最多 16 轮、180 秒。用尽后从原游标继续。只有完整核验通过的日志或白名单
   产物可以导出。原始文件留在私有控制端，打开时仍按不可信输入处理。

```powershell
Invoke-LabMoor research sync --run RUN_ID
Invoke-LabMoor research collect --run RUN_ID --name metrics.json
Invoke-LabMoor research export --run RUN_ID --name metrics.json
Invoke-LabMoor research locate --run RUN_ID
```

可以在「日志」切换 stdout、stderr，直接筛选当前页，按「向前查找」从上一页开始
一次查找最多 8 页。每次从同一份本机副本完整核验分片链，一页最多取 64 KiB、
500 行，命中首项高亮。搜索词不离开当前标签页。翻到历史页会停止后续跟踪。
书签绑定 Run、流和已同步位置。若更新后出现 `LOG_PAGE_CHANGED`，重新读取台账并
从最新页开始。行首形如 `[2026-01-01T00:00:00Z]` 的时间来自训练程序自报的
带时区时间或 JSON 的 `timestamp`，显示为 UTC。上次同步时间来自控制端。
截断、缺行和未完成的尾行可能影响查找。查不到不能证明程序没有输出。

```powershell
Invoke-LabMoor research log-page --run RUN_ID --stream stderr --json
# 仅在上一页的 before 和 anchor 均非空时续读
Invoke-LabMoor research log-page --run RUN_ID --stream stderr --before BYTE_OFFSET --anchor PAGE_ANCHOR --json
```

只对尚未完整核验的封存项使用 `collect`，多个文件分别提供 `--name`。导出写入
`research/results/RUN_ID/ATTEMPT_ID/`。原始 `collect` 流程不读取检查点内容。
检查点封存回执只记录文件身份及观测大小，取回操作见上方「单文件分段取回」。

在「结果文件」的检查点一行点「定位」。核对原节点、Run、Attempt 和文件身份后，
点「保存位置记录」。也可用上面的 `locate` 命令。两条路径共用同一份本机记录
`research/locations/RUN_ID.json`。若命令行曾在实验封存前保存空清单，带文件清单的
版本另存为 `RUN_ID.sealed.json`，以返回的相对位置为准。已有不同内容时停止写入。
私下查看 JSON 中的 `host`、`runner`、`output` 以及 `files` 中的文件名。
该文件含有私有路径，不要分享。页面显示的摘要用于校验这份 JSON。
定位只核对实验当时的封存证据，无法确认原位置的文件现在是否仍存在。

单路日志上限 64 MiB，文本产物预算上限 16 MiB。指标解析限定于完整核验且不超过
2 MiB 的已声明 JSON 或 CSV。查看文件的截断与错误标志。

### 总览无法加载或台账不一致

已配对但无法读取总览时，先用「本机自检」，或离线执行上面的 `research verify`。
全局核验会交叉检查实验预留、计划摘要、撤回和重新评估的对应关系。`plans.open`
包含尚未关闭的过期草稿。`plans` 为空时，可能是选定了单个 Run，或全局计划记录
无法复核。即使只看到少量实验记录，也不能据此推断其他作业已经结束。

发现 `RESERVATION_HISTORY`、`STATE_HISTORY`、`PLAN_HISTORY` 或
`CLOSURE_HISTORY` 时，保留整个原控制端，停止提交并独立核对原记录。不要初始化、
改写数据库、移除锁或从空库重投。完整的其他实验仍可通过 `verify --run RUN_ID`
单独核对。局部损坏检查无法识别同时删除所有证据或整体回滚的数据库。
若原因只是文件占用、库存或短暂的本机读取故障，恢复原有绑定后再选择「重新读取总览」。

### 排查已确认的失败

在「概况与指标」先核对终态、退出码或退出信号。进入「配置与证据」查看启动、
时限、取消请求和实际信号记录。负退出码表示由相应信号结束，单靠信号编号无法
判定显存不足或外部取消。连接中断只影响核对能力，不能推断训练已失败。

对 `FAILED` 的实验可点击「同步 stderr」。完整回执、未截断且本机字节哈希一致时，
控制端在末 64 KiB 中识别少量带完整调用栈结尾的 Python 异常。CLI 中相同信息
位于 `research detail --json` 的 `experiment.diagnosis`。提示来自程序自己的输出，
只作排查线索。没有提示时可将核验过的标准错误导出到本机私有目录。原文可能包含
用户、数据和代码内容，禁止直接公开。核对输入和来源后另行预览新实验，保留原记录。

### 找回尚未提交的计划

打开「实验记录 → 放置计划 → 全部草稿与过期计划」。选中原项目对应的行，
点「查看配置」回看文件、入口与参数。「重新评估」会产生新的确认摘要，
「移出」仅关闭这份本机计划。每次操作都有单独的说明框，返回可放弃变更。

总览的就绪、等待和阻塞数量包含全部未过期的开放计划。等待数包括应重新检查放置
依据的计划。近期列表最多显示其中最新的 25 项。核对时仍须复查候选和原始输入。
即使还在有效期内，替换过任一候选的硬件观测、环境调查或有效关联，也可能出现
「需重评」。`ready` 保留生成时的结论。读取计划列表时，`can_launch` 和
`review_error` 显示当前的时间和观测检查。出现 `OBSERVATION_REPLACED` 时，
请读取本机台账并重新评估。两次观测即使数值相同也属于不同的依据。
如遇 `IDENTITY_UNVERIFIED`，先按[原通道核对步骤](#ssh-身份待核实)处理。
从模板、计划或旧实验载入配置时，核对暂停节点的原选择。关联待核实不代表已经
删除。若要单独使用其他节点，明确取消勾选暂停节点，并核对优先节点、物理显卡、
环境和输入。已提交的实验始终只在原节点核对。

全部草稿包含已过期的等待计划，每页最多 12 项。查看更早的记录
使用上一页返回的 `before`。没有下一页时该值为空。以下操作不会连接节点或执行实验。

```powershell
Invoke-LabMoor research drafts --json
Invoke-LabMoor research drafts --before CURSOR --json
Invoke-LabMoor research replan --plan PLAN_ID --confirm ORIGINAL_DIGEST --json
Invoke-LabMoor research withdraw --plan OTHER_PLAN_ID --confirm OTHER_DIGEST --json
```

先按需单独刷新节点，再对选中的计划使用 `replan`。若源码、关联和参数仍匹配，
会按最新本机观测生成一份独立预览，原计划同时关闭。请检查新的放置、输入、预留、
时限与摘要。原确认不再有效。源码变更时先查看原配置并另行生成计划。
`withdraw` 只移出指定的未提交计划，保留台账。两种操作都不适用于已有 Run 的记录，
也不能撤回已经发出的提交。若本机响应中断，先重读草稿和实验记录，查找继承自
原计划的 `previous_plan` 及对应 Run。

### 不确定状态与取消

| 状态或现象 | 安全操作 |
|---|---|
| `PREPARING` 且原本机进程已退出 | 先独立核对。`research release-unsent --run RUN_ID` 需要额外终端确认，仅在台账能证明尚未进入发送步骤时可释放 |
| `IN_FLIGHT`、`AMBIGUOUS`、观测过期或连接中断 | 保留原记录，恢复网络后核对原 Attempt。无法验证时继续保留，切勿重新提交 |
| `RUNNING`，确认需要取消 | 核对原状态与设备后，在详情单独批准取消，或交互执行 `research cancel --run RUN_ID`。仅支持身份可验证的直属进程 |
| 已请求取消 | 再次查看原状态，等待终态证据。程序也可能先正常结束。不得使用 PID 强杀 |
| 本机身份、Runner、快照或结果校验冲突 | 停止相应操作，保全控制端和远端原件。核对安装版本、原账号、信任与指纹，不能直接覆盖或重建 |
| 过期审批、观测漂移 | 重新检查具体输入和权限，按需更新观测。还未提交的预览可以重新生成 |

### 复核实际提交时的显卡准入拒绝

此项只在含 [ADR-0048 提案](adr/0048-submit-refusal.md) 实现的控制端可用。切换时先遵守
[原控制根核对流程](26-version-coexistence.md#操作员切换清单)。旧应用无法管理附有拒绝凭据的记录。

预检通过后，实际提交仍可能因显存或负载变化被拒绝。只有对照过的 research-3.4 归档、
原计划、冻结源码、授权、发送和审计记录与完整的否定回包完全一致，才能确认
`RUNNER_VRAM_LOW` 或 `RUNNER_GPU_BUSY` 发生在创建尝试目录之前。新提交会自动做这项核验。
历史未决项仅支持原控制端的本机命令。看到同名错误、空事件、超时或远端无目录都不足以释放预留。

```powershell
Invoke-LabMoor research reconcile-refusal --run RUN_ID --json
# 核对原 run、attempt、计划、拒绝码、卡数、证据摘要和释放范围，再填入本次预览的 confirm
Invoke-LabMoor research reconcile-refusal --run RUN_ID --confirm REVIEWED_DIGEST --json
Invoke-LabMoor research verify --run RUN_ID --json
```

预览不写账。确认时再次核验，成功后原实验记作 `REJECTED`，保留历史，只释放计算预留。
源码与元数据仍计入存储预算。不会发送远端指令，也不会生成远端事件、重试或取消。
保留原始传输凭据以便随后核验，常规升级备份不能替代原控制根。证据不完整或有冲突时，
保留原预留，按原尝试核对站点。另一次实验必须重新预览与批准。

含 [ADR-0050 提案](adr/0050-reconciliation-evidence.md) 的版本还会逐次核对后续原通道的
握手、状态回包、许可和审计。即使连续查询返回同样的错误，上一次的确认摘要也会失效，
请重新预览。状态查询中断、走了其他通道或回包存疑时，控制端保留预留。此流程只处理
一条原提交及其完整记录，总计至多 64 次调用，不对超出范围的历史截断后核销。
工作台在已核销记录上显示显存不足、GPU 忙或提交未送达，保留本机核验入口。

### 确认旧版单卡提交是否在建立 SSH 连接前中断

此方法仅适用于含 [ADR-0049 提案](adr/0049-handshake-absence.md) 实现的控制端和已审阅的
research-3.1 归档。先核对原控制根、原始连接和站点维护记录。原目录若可能被清理、替换或
回滚，无法用本方法证明未受理。请保留预留，并按站点流程人工复核。此操作需要站点单独许可。
切换控制端时按[切换清单](26-version-coexistence.md#操作员切换清单)保留完整的本地证据。

1. 核对原提交的发送栅栏、批准与撤销记录。原站点只接收 `submission.expires` 之前的
   新提交。该时间取原计划和许可截止的较早值。许可原定截止可能更晚，必须有原许可的撤销证据。
   只有客户端等待 SSH 版本横幅时超时的完整诊断才可继续。传输记录的输入长度是请求长度，
   不能据此推断实际写入长度。没有回复便无法从中还原提交时生成的随机请求 ID。
2. 原 SSH 身份如待核实，先按下节操作，在原通道核对身份和原尝试状态。提交过期后须有
   一次成功的握手和原状态请求，且每次状态失败都必须对应完整的 `UNAVAILABLE` 否定回包。
   这些回包本身无法排除读错误。任何额外提交、受理、取消、读取、来源冲突或未完结的调用均停止。
3. 在本机终端逐条审阅下列命令。过期至少 60 秒后才可另行批准只读检查。核对原机器及启动、
   账户、目录链、挂载、部署标识和归档内容，仅对该次尝试查找文件项。两端时钟应相符。
   只有明确的 ENOENT 可以继续。权限错误、悬空符号链接或已存在的任何文件项都会阻止核销。

```powershell
Invoke-LabMoor research inspect-absence --run RUN_ID --json
# 检查结果应为 absent=true、released=false，且 run 与站点返回的时间相符
Invoke-LabMoor research reconcile-absence --run RUN_ID --json
# 核对原尝试、计划、三处时间、单卡范围、证据摘要和 remote=false
Invoke-LabMoor research reconcile-absence --run RUN_ID --confirm REVIEWED_DIGEST --json
Invoke-LabMoor research verify --run RUN_ID --json
```

本机核销的预览和确认均要求五分钟内的站点凭据。确认时重新查验整条证据链。结论明确但已过期的
只读凭据需要重新批准核验。结果存疑时保留预留。成功后本机标记为 `REJECTED`，原因是
`SUBMIT_NOT_DELIVERED`，保留原始错误和传输记录。此结论来自控制端核验，未收到 Runner 拒绝回执。
只释放计算预留，保留源码及元数据计费。此流程不会执行重试。另行训练需要新计划和新批准。
如许可或审计时间与实际调用顺序不符，请保留记录并核实控制端时钟。节点重新准入时，
这两类本机核销都要重新核对相关证据。请勿清除原控制根的传输记录。

### 核对连接和时间

在「工作台总览」的节点卡片下展开「研究 SSH 记录」，或在「节点与环境」查看
一台机器。所有节点都因身份待核实而暂停时自动展开。也可以在原控制根离线执行

```powershell
Invoke-LabMoor research connections --json
```

按库存次序显示登记方式、最后一次成功时间、随后首条失败请求的发起与记录时间、
最近失败和连续失败次数。CLI 使用 UTC，界面可切换 UTC+8 或 UTC。每台最多核对
最近 64 次研究传输。`limited` 表示只能看到窗口内的一段。新的研究传输成功后连续
失败计数归零。未完成、其他错误或审计冲突会中断推断。独立的 `doctor` 巡检另计。
两次观测之间可能发生过断线与恢复。记录以秒为单位，无法推断这段时间内何时断网。

节点页的「分项核对」另列最近一次匹配的系统巡检和原部署实验回执。
系统巡检只使用原控制端最近 48 份带审计的单次复核申请，需有对应结果和撤销记录。
没有匹配回执时显示未知。身份待核实时继续隐藏相关观测。硬件刷新失败后看到较晚的
成功传输，仍需另行批准刷新 GPU 与环境。近期资源以硬件观测时间为准。

如遇 `BOOT_NODE_CHANGED`，原部署已拒绝请求。系统巡检成功并不重置启动身份。
请先核对站点的重启记录、系统解释器、原账户和挂载。不要覆盖原控制端的部署、修改
旧绑定或重投。即使目录名相同，也要检查存储绑定。另行评审只读重新鉴定方案。

本机已有明确的原系统或存储身份差异时，`DEPLOYMENT_DRIFT` 会在联网前暂停
原实验核对、读取、取消、分段下载、备用路线核对和留存核算。后续超时或刷新硬件
不会清除冲突。请保留原台账，仍可离线自检和导出。核对站点后，另批原绑定下的
固定调查。只有与原部署重新一致，才能继续逐次审核。见
[ADR-0036](adr/0036-known-deployment-drift.md)。

如果所有节点都登记为外部覆盖网，逐一核对系统实际路由、受信组网实例的连接状态和
原端点的可达性。登记方式不能确定网卡、直连或中继。若另有独立可达的站点网络，
可为**新的、已核实的目标**采用 `native`。请勿更换原实验的地址或反复尝试提交。
同一部署的备选直连地址仅支持[手动核对原 Attempt 状态](25-recovery-routes.md)，
没有自动切换或跳板支持。设计和证据边界见
[ADR-0023](adr/0023-research-connectivity.md)。

### SSH 身份待核实

SSH 退出 255 可能来自网络、认证或主机身份检查。`IDENTITY_UNVERIFIED` 会暂停该节点的
远端操作。`recovery_error` 表示此刻能否针对原部署进入核对流程。即使上次运行状态
仍显示 `RUNNING`，也不能据此假定进程还在。工作台保留本地日志和已核验文件。
若节点页出现「历史启动回执」，可按原部署和环境指纹查看当时的 Python、Torch、
CUDA 与放行时间，点击「执行记录」跳回原实验。最多列出八组，缺少放行事件时单独
提示。身份隔离期间两种通道的巡检缓存继续隐藏。最近一次研究连接失败时间仅指工作台
或研究命令的连接记录，单独的 `doctor` 巡检不更新这个时间。

1. 停止发起连接。保留原私有根，执行 `research verify --run RUN_ID`。必要时在本机用
   `research locate --run RUN_ID` 找回原库存编号。独立核实原账号、主机公钥、身份
   引用和网络路径。发现变化时先查明原因，不能删除隔离文件、重写旧部署或关闭严格
   SSH 校验。受管通道有自己的隔离和恢复程序，不能靠直接巡检解除。
2. 直接通道先离线检查 `doctor --host worker --cached --json` 和原许可范围。
   已有许可时，只有在获准刷新该许可所含的全部范围后才可使用它。不要覆盖原许可。
   **仅在没有旧许可、确认原绑定且另获一次直接系统巡检批准后**，才按以下步骤
   为原节点建立最小许可。替换 `worker` 与 `PRIVATE_TRUST_FILE`，保留参数顺序。

   ```powershell
   Invoke-LabMoor hosts authorize --host worker --known-hosts PRIVATE_TRUST_FILE --system --json
   # 私下核对预览，用返回的 binding 替换 BINDING
   Invoke-LabMoor hosts authorize --host worker --known-hosts PRIVATE_TRUST_FILE --system --confirm BINDING --json
   Invoke-LabMoor doctor --host worker --refresh --record-transport --json
   # 无论本次巡检是否成功，仅撤销专为此次检查新建的许可
   Invoke-LabMoor hosts revoke --host worker
   ```

   `--record-transport` 只支持直接通道、单节点、仅系统范围。该许可写入后持续有效，
   须主动撤销。任何一步失败都需检查实际状态，不可盲目粘贴执行全部命令。
3. 只有原节点的有效巡检才能清除对应隔离。预览、授权、恢复缓存或再次超时都不行。
   工作台重读本机记录。若 `recovery_error` 仍存在，保留原件继续排查。若已解除，
   应先核对原 Run 状态，再按需要同步。旧的传输错误会保留到新的有效回执到达。
   新的操作仍需单独授权，巡检许可不能恢复、提交或取消实验。

完整协议和限定范围见 [ADR-0020](adr/0020-research-pilot.md) 与[项目台账](status.md)。


## 数据集、模型和环境管理

1. 在「环境与资源」按节点、用途或版本搜索。节点别名与登记名共同确定位置。同名环境
   分开显示。查看版本前先区分人工版本、最后一次调查指纹与原实验启动回执。
2. 新增或改动声明时，用本机 `research config-copy --host HOST --json` 生成私有副本，
   在文件内编辑目录别名或既有解释器。运行
   `research configure --host HOST --file FILE --stage --json`，在项目页审阅差异。
   声明优先用于本机草稿。修改路径需要新调查，不会改变旧实验的冻结引用。
3. 在节点页单独批准刷新，选择「编辑标注」填写用途、版本标签和短备注。版本标签最长
   24 字，使用字母、数字或下划线开头，允许连字符和点。只在调查有效时可选择新比对
   基线。身份变化时先核对旧证据。改指别处会产生新项，避免误套旧版本。
4. 展开「关联实验」查看曾实际启动的 Run 与当前声明、最近调查的关系。打开原实验
   核对启动回执和输入差异。没有登记过数据集用途时，若历史用途唯一，页面会标出推断
   来源。使用「用于草稿」时核对项目与节点，重新规划后另行批准。
5. 目录身份只核对位置、目录链与访问事实，无法发现同一目录内的文件替换。应另行
   维护样本清单、数据版本和划分证据。没有自动安装、清理或原地更新环境。标注
   和基线只存在本机控制器，不能据此授予权限或推断当前环境可以运行。

## 受托实验与多个客户端

在「Agent 与 MCP」核对每份受托试验的预算、启动截止、剩余次数、分数和未使用项。
可撤销未来权限或用同组已核验结果进入对比。签发见[受托试验与目录关联](25-reviewed-studies.md)。
同一控制器只开一个工作台，可同时连接多个 MCP 客户端。共用许可会共享额度，
详见[多进程行为](24-local-agent.md#7-多个对话或-agent-同时使用)。
