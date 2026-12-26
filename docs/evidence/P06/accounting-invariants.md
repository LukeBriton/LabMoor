# 早期 3.1 多次部署的存储核算

2026-12-26 UTC，`candidate/p08-local`，起点 `0d90a27`。沿用
[ADR-0052](../../adr/0052-storage-identity.md) 的容量组恢复规则，以及
[ADR-0047](../../adr/0047-storage-budget.md) 和
[ADR-0054](../../adr/0054-measurement-scope.md) 的计费和留存范围。
改动限于[控制端核算](../../../src/labmoor/research/storage_budget.py)和
[回归测试](../../../tests/test_research_accounting_invariants.py)。两个文件的
SHA-256 前 12 位分别为 `9e18b9d3b421`、`8b31930dd0f2`。

## 复现与处理

在单一隔离台账为同一主机、同一绑定创建两次 research-3.1 部署，按早期保存格式
从部署记录去掉容量组。另建地址不同、启动身份相同的入口。只给原端点的一次部署
保存可放置计划。原绑定仍可核对时，两个顺序的安装费均为 566,085 字节。随后仅
模拟原绑定不可核对，保留其他入口及其本机证据。

| 历史计划所在部署 | 原版行为 | 修复后的行为 |
|---|---|---|
| 较早部署 | 取得三项安装费 | 金额不变 |
| 较晚部署 | 另一入口查账和新计划均报 IDENTITY_UNVERIFIED，未提供根目录时查账报 DEPLOYMENT_CHANGED | 取得相同三项安装费，另一入口继续按自身条件预览 |
| 两次部署均无计划 | 必须核实原绑定 | 保留原限制，同一启动身份的其他入口不能替代 |
| 后续计划与已有容量组冲突，或计划审计损坏 | 找到首个结果即返回，可能漏掉冲突 | 拒绝继续核算 |

现先找出缺少容量组的精确主机名与绑定组合。仅有此类记录时，每次 `sites` 调用
顺序读取一次计划表，解码计划正文识别部署，再对相关计划核对摘要、操作者、
原审计和对应的部署。包括相同绑定下已经明确登记容量组的部署。所有相关容量组
必须一致。仍无依据时，每个缺失组合至多核对一次原端点的本机绑定。无法解码的
计划正文不能安全归类，会中止该次核算。全为明确容量组的台账不增加计划扫描。

## 预留和留存不变量

- R04、R07、R13、R14。模拟提交后失去回包，原 Attempt 保持 AMBIGUOUS，
  同一调用换项目仍报 RECONCILE_FIRST。另一项目在同一启动身份上只扣一次原申请
  的 2 核、8,192 MiB 和存储声明，沿用更严的 2 GiB 额度。模拟节点共 4 核和
  12,288 MiB，剩余 2 核和 4,096 MiB，新增 3 核、8,192 MiB 申请保持等待。
  首版夹具误用超出单项上限的 8,193 MiB，触发输入拒绝，已改为上述合法申请。
- R09、R10、R19、R21。模拟已有终态回执和目录测量。工作区逻辑大小为 1 字节，
  分配量为 128 MiB，元数据分配量为 4,096 字节。按较大值加归档大小核算该部署，
  再加两个未测部署费。节点账单相同，测量覆盖仍限原部署。确认回执、原尝试和
  只读连接写入计数未变化。
- R02、R03。分别注入同一部署多计划冲突、跨部署冲突、与明确登记冲突、
  计划节点不符、缺失审计及摘要损坏，均拒绝。现有同卡显存共享、旧观测与
  别名预留回归也纳入定向测试。

## 执行与限制

在独立临时副本使用现有开发依赖，关闭 pytest 插件自动发现，以
`python -I -B -X utf8` 调用 `pytest.main`。先在 Windows 私有副本用
`git show 0d90a27:src/labmoor/research/storage_budget.py` 取原版核算模块，
只运行新增 11 项，9 项失败、2 项通过。换回修复版后 11 项全部通过。
双端定向回归的等效命令如下。

```sh
pytest -q -p no:cacheprovider --tb=short \
  tests/test_research_accounting_invariants.py tests/test_research_storage_budget.py \
  tests/test_research_storage_breakdown.py tests/test_research_plan_replay.py \
  tests/test_research_measurement_scope.py tests/test_research_budget.py \
  tests/test_research_runtime.py tests/test_research_stale_holds.py
ruff check --no-cache src/labmoor/research/storage_budget.py tests/test_research_accounting_invariants.py
ruff format --no-cache --check src/labmoor/research/storage_budget.py tests/test_research_accounting_invariants.py
mypy --strict --follow-imports=silent --cache-dir=nul src/labmoor/research/storage_budget.py
```

Windows CPython 3.13.7 通过 130 项，134.66 秒。非 root WSL CPython 3.12.3 通过
130 项，79.64 秒。Windows Ruff 两项和严格 mypy 通过，MYPYPATH 为 src。
所有输入和传输均由本机合成夹具提供。未访问现场节点、现用控制根或已有科研资料。
未改变数据库结构、历史计划、远端程序、许可和站点配额。不同控制根仍无共同预留。
