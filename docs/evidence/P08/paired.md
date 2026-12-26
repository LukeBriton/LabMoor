# P08 · 本机历史报告内的配对差值

2026-12-26 UTC，dev10 开发工作树。操作见[历史报告](../../31-controller-reports.md)，
[ADR-0063](../../adr/0063-paired-report.md) 仍为提议。只读操作按报告中原始测量
重算配对差值，以候选减基线。没有修改历史 JSON、CSV、审批、训练或报告格式。

## 自动检查

在 Windows 3.13.7 和非 root WSL Ubuntu 24.04 的 Python 3.12.3 上分别运行
`tests/test_controller_paired.py`。Windows 45 通过，10.67 秒。WSL 45 通过，
9.34 秒。两端均无跳过。初测时服务还没有新动作，路由用例收到 UNSUPPORTED_OPERATION。
接入后重跑该用例和全文件均通过。

```sh
python -I -B -X utf8 -m pytest -p no:cacheprovider -q tests/test_controller_paired.py --tb=short
ruff check --no-cache src/labmoor/controller/paired.py tests/test_controller_paired.py
ruff format --check src/labmoor/controller/paired.py tests/test_controller_paired.py
MYPYPATH=src python -m mypy --strict src/labmoor/controller/paired.py
```

Windows 使用已有开发环境。WSL 在临时 Linux 目录复制相同源码、测试和已有
pytest 9.2.0 的纯 Python 运行依赖，通过隔离解释器加载后调用相同参数的
`pytest.main`。没有安装包。Ruff 和严格 mypy 在 Windows 执行并通过。

| 需求子集 | 观察与试验 |
|---|---|
| R15、R29 · 比较口径 | 同一目标轮次、程序、运行时和种子，每对只有一次最终差值。逆向交换逐项变号，标准差不变。五项指标逐一对照原测量。组外轮次和学习率单列 |
| R18、R29 · 可用种子 | 真实本机分类、取消、阻断、失败、中断和续算混合，部分完成的点不代替末轮。覆盖单侧缺位、只选网格子集、只有一对和没有配对。两组已知运行时不同的注入样本被拒绝 |
| R02、R17、R20 · 权限和输入 | read、prepare、execute 三种授权均被拒绝。严格整数边界，拒绝额外路径、请求键、任务列表和同一学习率。操作者响应不包含权重或完整曲线 |
| R21、R24 · 历史证据 | 检查报告、保存事件、来源、试验唯一性、组内成员、最终点、计划和检查点。独立内存副本注入重复试验、错误曲线或来源，即使更新了外层摘要仍拒绝。已保存输入在临时当前任务表变更后仍可只读重建 |
| R01、R21 · 恢复 | 实际 CLI 验证 dev9 的旧报告离线恢复到新根。跨 Windows 和 WSL 复核同一份备份，检查比例差值、原报告和输入摘要、配对证据及两份导出文件 |

## 独立本机检查

每项均在新临时目录运行，复制固定源码后再启动。仅使用内置合成数据。
以下构建摘要用于区分并行开发中的三个快照。没有运行生产应用或访问现场服务器。

### dev9 报告经 CLI 恢复

取 `git archive --format=zip 6e17dc9 src/labmoor` 得到 dev9 源码。Windows 使用
`tools/check-controller-upgrade.py` 的隔离启动与 CLI 辅助函数，两版均从各自
源码目录进入 `labmoor.cli.main`。dev9 在容量 2 的新根创建种子 9、0、2 与学习率
参数 50、80 的组合，每项 3 轮。批准、入队、等待全部成功、保存和导出，再正常停机。

dev10 构建摘要 `685b830d3c50b068b47f2d7d58007b55eb052252c5681830af2b27da4e1edc3a`。
对原根执行 `backup`，核对包摘要，`restore --dry-run` 后再实际恢复。新根从
8003 升至 8004，首次启动仍为 PAUSED。通过本机回环调用只读接口，报告 ID
取自原保存回执。下面给出安装版的等效调用，实测使用上文的源码入口。

```sh
python -I -B -m labmoor controller --home "$ROOT" report-paired \
  --report "$REPORT" --epochs 3 --baseline 50 --candidate 80
```

结果 3 对、没有缺失，原报告有 18 个点。核对去掉 evidence 的规范 JSON 摘要，
交换两侧后逐对核实符号，再按原顺序调用取得相同结果。相同学习率及无相应组
分别返回 INVALID_REQUEST、PAIRED_GROUP_MISSING。重新导出后，JSON 14,210 字节、
CSV 3,858 字节，与原文件逐字节一致。两项服务均已确认停止。

### dev7 缺失证据

取 `1cf2cf7` 归档源码，在 Windows 独立解释器中使用实际 dev7 代码、临时 SQLite、
操作层和工作线程的领取、执行函数。种子 0、37，学习率参数 50、150，各训练 2 轮，
四项均成功。首次检查脚本误读旧 Root 的 schema 属性。改读包内常量和 SQLite
`PRAGMA user_version` 后核实 8001。新版本导出并恢复到独立 8004 根，再保存报告。

dev10 构建摘要 `8e4ecac58cf8b4a7c4538e49ecc239f08cb149f95b539683b3b18d90db119e32`。
报告提示 LEGACY_EVIDENCE。两个种子的两侧均为 RUNTIME_UNVERIFIED，配对数为 0，
均值和标准差全为空，保留 INCOMPLETE 和 NO_PAIRS。未以当前运行时填补。

### 跨系统极值组合

dev10 构建摘要 `155785a36e60c16267aa51dc0a59832f6de9ef3bdc47c4f0951d575c161f67b0`。
Windows 容量 4，种子 0、1、7、17、29、99、1000、999999，学习率参数 1 和 1000。
实际执行 16 项 3 轮的任务，停机重开后保存报告，48 个测量点。停机备份，向独立
WSL 临时目录只复制应用源码和这份合成备份，独立校验摘要并恢复到新根。Linux
当前运行时摘要与历史不同。按原报告计算仍有 8 对，规范 paired 对象 6,568 字节，
两端配对证据完全相同。重新导出的 JSON 和 CSV 两项 SHA-256 均一致。

## 限制与交接

结果仅限控制器自带合成数据的描述统计。没有做显著性检验，也没有比较不同版本
解释器训练出来的模型。跨系统试验复核的是同一份已保存测量。散列不能证明私有
控制根未被同账号整体替换。浏览器交互、安装版和正式发行资格另记。

工作起点为 `6e17dc9`。代码、测试、操作说明、设计提议和本页的局部状态如下。
服务路由、CLI、浏览器和 schema 的同时变更由集成人员分别记录。

```text
## candidate/p08-local
 M docs/31-controller-reports.md
?? docs/adr/0063-paired-report.md
?? docs/evidence/P08/paired.md
?? src/labmoor/controller/paired.py
?? tests/test_controller_paired.py
```
