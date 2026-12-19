# 版本共存、核对与切换

**现有研究继续使用原应用、原控制器和原授权。** 更新仓库不改变已有 wheel 安装。
试用 0.1.0.dev3 请按[隔离安装说明](23-research-workbench.md#安装和启动)新建两个目录。
不要复制活动账本、凭据或研究数据。两个独立控制器之间没有资源互锁，只能用合成环境试用。

dev2（`17d3e66`）和 dev3（`124c0f0`）分别与 dev1 做过双向安装验证。核对
[对应构建的摘要和验证范围](evidence/P06/coexistence.md)，勿混用同版本早期包。
独立试用不会中断原任务。关闭试用窗口即可回到原启动器。

## 给使用方的简讯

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

以下是实现约束。实际覆盖的安装对和用例见[验证记录](evidence/P06/coexistence.md)。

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
