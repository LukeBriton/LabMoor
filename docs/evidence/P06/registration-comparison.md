# P06 · 同名项目比较与草稿来源核对

2026-12-26 UTC，本机源码验证。对应 [ADR-0058](../../adr/0058-registration-comparison.md)。
改动以 `b3fed86` 为起点，最终联测在 `55f5638` 上叠加本批工作树和同期报告改动。
旧档逐字节恢复与新报告的证据见 [报告版本互读](registration-report.md)。

## 复现与结果

Windows，Python 3.13.7，Node 22.18.0，npm 10.9.3，Chromium 141.0.7390.37。
使用临时 Unicode 路径、真实本机 SQLite、CLI、工作台 HTTP 与 MCP 调用。运行回执和
指标取回使用合成传输。复现时两次登记分别指向内容完全相同的 `run.py`，损失值为
0.25 和 0.5，划分与样本数相同。只读比较阶段禁止传输并核对控制根文件未发生变化。

最初的比较与派生筛选测试为 15 失败、3 通过。旧比较把登记差异当作可比，冻结
来源会进入文件读取。第一轮修正后，比较及 MCP 的 36 项测试通过。随后单测普通
未提交计划，5 项登记变化用例在修复前仍进入工作树读取，恢复原登记的用例通过。
补齐父计划核对后，另确认操作者不一致时，原台账保护优先拒绝全部写操作，
包括撤回。增加独立用例保留这一限制。

| 需求 | 验证入口 | 覆盖 |
|---|---|---|
| R01、R15、R20 | `tests/test_research_comparison.py`、`tests/test_research_registration_compare.py` | CLI 与工作台同一组原值，单次 SQLite 只读快照。目录变化、文件清单变化、登记缺失或损坏、三列混合及交换对照列均无差值。同一历史登记仍能比较分数和文件 |
| R02、R19、R20 | `tests/test_agent_project_scope.py` | 仅授权两项实验和指标。MCP 合并警告为 DIFFERENT_PROJECT，保留顺序和原值。未透露项目名、登记信息或 Run 标识，项目列表仍不可用 |
| R04、R19、R21 | `tests/test_research_registration_compare.py` | 当前与冻结来源、草稿、变体和重新评估在读文件前拒绝登记错配。注册审计回滚、损坏、缺失及操作者变化不生成新计划。仍可按原规则撤回。原记录完整且登记恢复后，生成独立的新计划和确认摘要 |
| R15、R20 | `tools/workbench-browser.mjs` | 选择同名历史和当前登记，核对逐列完整标识、中文警告、交换对照和禁用清单核对。390 像素宽检查历史详情，登记缺失或已变时禁用复用，当前登记允许复用。同登记原流程仍可显示正负 12.5 个百分点和核对清单 |

## 复核命令

在仓库已有开发虚拟环境与前端依赖下运行。下列文件名使用 PowerShell 参数数组。

```powershell
$python = ".venv/p00q-dev/Scripts/python.exe"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:MYPY_CACHE_DIR = ".venv/wb-reg-mypy"
$env:RUFF_CACHE_DIR = ".venv/wb-reg-ruf"
$source = @(
    "src/labmoor/research/comparison.py", "src/labmoor/research/views.py",
    "src/labmoor/research/source_review.py", "src/labmoor/research/provenance.py",
    "src/labmoor/research/commands.py", "src/labmoor/agent/queries.py",
    "src/labmoor/research/variants.py", "src/labmoor/research/drafts.py"
)
$changed = @(
    "tests/test_research_registration_compare.py", "tests/test_research_comparison.py",
    "tests/test_agent_project_scope.py"
)
$related = @(
    "tests/test_research_drafts.py", "tests/test_research_project_scope.py",
    "tests/test_research_provenance.py", "tests/test_research_source_review.py",
    "tests/test_research_templates.py", "tests/test_research_working.py",
    "tests/test_agent_live.py", "tests/test_research_reporting.py",
    "tests/test_research_historical_report.py", "tests/test_research_registration_report.py"
)
& $python -m pytest -o cache_dir=.venv/wb-reg-pt --tb=short -q @changed @related
& $python -m ruff check @source @changed
& $python -m ruff format --check @source @changed
& $python -m mypy @source
npm run build
npm test
git diff --check
```

13 个测试文件联合执行，139 项通过，用时 178.05 秒。8 个 Python 源文件通过
mypy，连同 3 个测试文件通过 Ruff 和格式检查。`git diff --check` 通过。
前端 TypeScript 及 22 个本机资产检查通过。两轮 Chromium 工作流通过，第二轮
加入对当前登记和丢失登记的操作检查。浏览器使用临时控制根和本机回环，
未访问真实库存、SSH、GPU 或实验室服务器。可滚动的比较表在窄屏横向查看，
不将浏览器测试当作远程训练资格。历史报告的差值保留旧规则，重用结论前应重新比较。
