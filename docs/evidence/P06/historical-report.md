# P06 · 补同步后复核原始报告

2026-12-26 UTC。本机候选，[ADR-0056](../../adr/0056-historical-report.md)
为提案。基线 `75906a4bb70c1890587175f4bedede3d4e05677e` 为 dev6。
本轮在 `candidate/p08-local` 工作树进行，保留原报告 v1 与 v2 格式。

## 从旧版重现

Windows 3.13.7 从 `git archive --format=zip 75906a4 src tests examples pyproject.toml`
导出旧版。在隔离的 `python -I -B -X utf8` 子进程中用旧版测试夹具
`Local`、`result`、`report` 创建三个临时 Unicode 控制根。每组先记录报告摘要
和事件索引摘要，补读后使用原报告摘要调用 `eventfiles.prepare`。再在当前版
对同一根离线重开，逐字节核对 JSON 和 CSV，比较原事件索引摘要，确认写入事件。

| 原报告和后续动作 | dev6 重开 | 本轮复核 | 保留的 CSV 行数 | 保留的事件文件数 |
|---|---|---|---:|---:|
| 单项，补读 stdout | REPORT_CHANGED | 索引摘要相同 | 3 | 1 |
| 两项，第二项首次读回 metrics.json | REPORT_CHANGED | 索引摘要相同 | 3 | 1 |
| 两项均有指标，补读第二项 stdout | REPORT_CHANGED | 索引摘要相同 | 6 | 2 |

第一次跨进程试验把临时目录的另一种路径拼写传给读取端，原批准绑定检查拒绝。
两端改用创建控制根时的绝对解析路径后通过。未修改产品的身份或路径检查。
测试使用实际 SQLite、文件和报告流程，传输为合成应答。重开阶段禁止传输。

## 需求和验证

| 需求 | 新增 `tests/test_research_historical_report.py` 覆盖 |
|---|---|
| R04、R09、R10 | 完整校验当前链，旧游标组合必须符合原状态摘要。零长度、短读、512 KiB 整段和片段内伪造位置，补齐后的日志或指标不改变原报告 |
| R15、R19、R20 | 只读预览、CLI 和工作台服务返回一致，事件写入另行确认并可重试。旧报告没有第二项指标时仍无比较，混合 3.1 和 3.2 的 v2 保持原来源 |
| R20、R21 | 原批准、源码、补读字节、历史审计、CSV 或 JSON 受损均拒绝。未共存的多项组合和同一次读中凭空拆出的组合均拒绝。旧预览不能用于确认新报告 |

增加边界测试时，空日志游标、恰好一整段、回执到审计跨 UTC 秒、两项之间
插入状态查询四项先失败。加入原审计时间和读操作区间的复核后通过。

```sh
python -I -B -X utf8 -m pytest --tb=short -p no:cacheprovider -q tests/test_research_historical_report.py tests/test_research_reporting.py tests/test_research_tensorboard.py tests/test_research_multicore.py tests/test_research_comparison.py
```

两端设 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`。Windows 3.13.7 直接运行上述命令，
86 通过、1 项符号链接条件跳过，耗时 54.16 秒。WSL Ubuntu 24.04 非 root
在 Linux 临时目录复制源码、测试、示例和 pyproject.toml。使用
`/usr/bin/python3.12 -I -B -X utf8`（3.12.3），仅将本机已有 pytest 测试包
目录追加至模块搜索路径，用 `pytest.main` 传入相同选项和文件。
85 通过、2 项 Windows 路径测试跳过，耗时 33.37 秒。
三个 Python 文件的 Ruff 检查及格式、两个源文件的严格 mypy 检查通过。

## 变更和限制

交付前仅列本增量的 `git status --short --branch`。其他并行改动由集成人员记录。

```text
## candidate/p08-local
 M src/labmoor/research/reporting.py
?? docs/adr/0056-historical-report.md
?? docs/evidence/P06/historical-report.md
?? src/labmoor/research/historical_report.py
?? tests/test_research_historical_report.py
```

只有在现存证据足以复核原字节时才可恢复。游标变化时每项最多读取 4096 条
相关操作审计，尝试 2048 个状态摘要。旧记录缺字段、时间无法核实或超过上限时
可能返回 `REPORT_HISTORY_UNAVAILABLE`，不自动改写原报告。操作者须自行保留
原始摘要及控制根。本轮未使用现场数据、真实 SSH、GPU、托管 CI 或生产安装。
