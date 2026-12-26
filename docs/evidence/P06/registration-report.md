# P06 · 报告 v3 登记依据与旧版复核

2026-12-26 UTC。本机候选，开发起点 `0d87010fa3237f3a603d486e9313fe06a64d53f3`。
适用 [ADR-0058](../../adr/0058-registration-comparison.md) 的私有报告部分，
延续[历史报告恢复](historical-report.md)。本轮使用工作树源码，包内版本检查时
仍为 dev7，计划随下一候选构建。下表区分源码提交与新增行为。

## 版本互读

在 Windows 3.13.7 分别用 `git archive --format=zip REV src tests examples pyproject.toml`
导出基线，用独立 `python -I -B -X utf8` 子进程和原版测试夹具创建临时控制根。
每组先注册项目，完成一项实验。同名项目改绑另一个目录，保持脚本及评测值相同，
完成第二项实验。相同 Runner 保存 v1，3.1 与 3.2 混合保存 v2。旧报告均含
accuracy 的差值。记录事件索引摘要，补读第二项 stdout，再按原报告摘要重开。

| 生成端与用例数 | 生成端补读后重开 | 当前源码复核原件 | 生成端尝试读取新 v3 |
|---|---|---|---|
| dev6 `75906a4`，2 组 | REPORT_CHANGED | v1 与 v2 均通过 | 均返回 REPORT_FILE_CHANGED |
| dev7 `0d87010`，2 组 | v1 与 v2 均通过 | v1 与 v2 均通过 | 均返回 REPORT_FILE_CHANGED |

四组原报告的 JSON 和 CSV 逐字节核对，每组保留原来 6 行数据和 2 份事件文件，
确认生成的事件索引摘要与原预览相同。同组重新预览、确认并重开 v3，CSV 不变，
新增 `DIFFERENT_REGISTRATION`，不再提供分数差值。旧报告不被覆盖。
以上是源码间的实测。未安装 wheel，未用旧版接管任何生产环境。

## 测试范围

| 需求 | `tests/test_research_registration_report.py` 证据 |
|---|---|
| R02、R15、R19 | 同一历史登记仍可比较。变更对照顺序会变更比较摘要。报告不导出项目名、路径、登记标识和原始参数 |
| R04、R20、R21 | 删除原登记或使两项登记一起变化时，旧确认、原 v3 重开和事件写入均拒绝。两项现存登记仍相同、分数差值没变化时也要重审。缺失登记的新预览使用 REGISTRATION_UNKNOWN，隐藏差值 |
| R09、R10、R15 | 单项或指标不全时跳过登记比较。混合与单一 Runner 的同名异登记测试覆盖补读后的 v1、v2、v3。伪造版本、替换比较摘要或向 v3 填入旧版差值均拒绝 |

改动前新增测试 5 失败、1 通过。两端运行时均设置 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`。
Windows 3.13.7 分两次执行下列命令。新增测试 6 通过，末次 13.52 秒。
其他专项 94 通过、1 项符号链接条件跳过，115.25 秒。

```sh
python -I -B -X utf8 -m pytest --tb=short -p no:cacheprovider -q tests/test_research_registration_report.py
python -I -B -X utf8 -m pytest --tb=short -p no:cacheprovider -q tests/test_research_historical_report.py tests/test_research_reporting.py tests/test_research_tensorboard.py tests/test_research_multicore.py tests/test_research_comparison.py
```

WSL Ubuntu 24.04 非 root，Linux 临时目录的源码副本与本机已有 pytest 测试包。
用 `/usr/bin/python3.12 -I -B -X utf8`（3.12.3）和 `pytest.main` 一次传入上述
相同选项及六个文件，99 通过、2 项 Windows 路径条件跳过，79.67 秒。
两个 Python 文件的 Ruff 检查、格式复核及源文件严格 mypy 通过。

## 本增量状态与限制

交付前对本次负责的四个文件执行 `git status --short --branch`。
比较 API、ADR、界面等并行改动由集成人员合并记录。

```text
## candidate/p08-local
 M docs/23-research-workbench.md
 M src/labmoor/research/reporting.py
?? docs/evidence/P06/registration-report.md
?? tests/test_research_registration_report.py
```

保留原报告摘要和控制根。登记证据来自本机计划与审计，不能证明环境、样本或
评测协议可比，也不能防御同一账号整体替换控制根。旧版差值未核实登记，解释结果
应使用新比较。测试用合成传输和本机真实文件，未访问现场、GPU 或托管 CI。
