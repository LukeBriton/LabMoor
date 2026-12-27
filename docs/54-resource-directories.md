# 在同一节点切换多个模型目录

dev33 的研究工作台把每台节点**已登记的数据集和模型目录合计上限**从 4 个提高到 64 个。
每次实验仍最多引用 8 个输入。例如，登记 1 个数据集和 12 个模型，实验 A 使用同一个
数据集和第 1 个模型，实验 B 换成第 12 个模型。无需为了换模型反复替换同一目录别名。

| 范围 | 上限 | 用途 |
|---|---|---|
| 每台节点 `resources` | 64 个 | 每个别名绑定一个获准的既有目录 |
| 每份实验 `references` | 8 项 | 数据集和模型合计，只向程序提供选中的输入 |
| 每台节点 `environments` | 4 个 | 既有解释器前缀 |
| 每台节点 `aliases` 和 `catalog` | 各 4 项 | 逐项批准的符号链接和可选的范围检查 |

登记是本机配置，不会创建目录、同步模型、分配显卡或授权训练。目录数量与显卡数量无关。
旧版应用不会因新包存在而升级。新配置超过 4 项前，请先阅读下方回退说明。

## 增加已登记目录

在已经核准的研究应用中操作。`$Python` 指向该应用的解释器，`$Research` 是原研究控制根，
`$Node` 填已登记的逻辑节点名。先导出可编辑的私有副本。不要提交副本、示例中的实际替换值
或 CLI 返回的复核信息。

```powershell
$Node = Read-Host 'Node ID'
$Copy = & $Python -I -B -m labmoor --home $Research research config-copy --host $Node --json | ConvertFrom-Json
if (-not $Copy.ok) { throw 'Check the node registration' }
$File = Join-Path $Research $Copy.configuration.file
```

用本机文本编辑器打开 `$File`。保留 `labmoor_base`、原核准根、原有表和仍需使用的条目。
在**已有**的 `[resources]` 下追加条目。以下为示意，假定核准根为 `/private/research`。
请换成自己的已核准目录，不要再写第二个表头。

```toml
[resources]
corpus = "/private/research/corpus"
weights01 = "/private/research/weights01"
weights12 = "/private/research/weights12"
```

为了让训练程序能引用，别名以英文字母开头，其余只用字母、数字和下划线，全长不超过
48 个字符。避免仅用大小写区分别名。不要把账号、地址、凭据或私有路径片段写入别名。

```powershell
& $Python -I -B -m labmoor --home $Research research configure --host $Node --file $File --stage --json
```

在研究工作台读取台账，核对完整复核摘要、目录数以及新增、变更和移除数。
确认符合预期后再保存。暂存一小时内有效。若基准已改变，重新导出当前配置再编辑。
这是整表替换，缺少的原有条目会被移除。已保存的旧实验继续保留原输入证据。

## 在实验中切换

1. 到「环境与资源」按节点和别名核对目录。在「新建实验」的「环境与远端输入」中，
   用别名搜索。先将 `corpus` 选为数据集，再将 `weights12` 选为模型。
2. 勾选「只看已选」。筛选不会取消隐藏项，计数包括当前不可见的选择。
   每台候选节点都要另行核对相同别名所指的目录。第 9 个引用不能用于有效计划。
3. 点「核对配置」。这一步不访问远端。可先保存离线草稿，
   再按需[核对训练参数](53-training-arguments.md)。登记没有证明目录存在或模型适配。
   执行前必须在已核实节点上另行批准完整刷新、放置和运行。
4. 训练程序通过 `LABMOOR_DATASET_CORPUS` 和 `LABMOOR_MODEL_WEIGHTS12` 读取本次的路径。
   请按项目约定只读使用。仅登记而没有选中的目录不会作为本次输入注入。

## 故障和回退

- 原私有 TOML 上限 64 KiB，数量和字节限制同时适用。第 65 项导致
  `RESOURCE_DIRECTORY_LIMIT`。请核对别名和范围，旧关联不会被部分替换。
- 在 5–64 个目录时，完整刷新通过同一次只读核验压缩传送目录证据，保持 16 KiB
  请求和 64 KiB 回执限制。`REQUEST_LIMIT` 或 `SURVEY_RESULT_LIMIT` 表示内容过大，
  请缩小已审范围。不会为凑齐结果自动连接第二次，也不会采信缺项的回执。
- 超过 4 项后，旧客户端不能验证该节点的新配置。用新版先处理未决登记，
  重新导出私有副本，经确认改回兼容范围，复核影响后停机再回退。保留原应用和备份，
  不混用新旧写入端。升级本机应用不替代原节点的身份复核，也不要求重装 Runner。
