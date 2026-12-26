# P08 · 两份数值文件按原始步数对齐

2026-12-26 UTC，dev14 开发树，基于 `2d16e67`。[ADR-0068](../../adr/0068-measurement-comparison.md)
为提议。本次范围是[对齐计算](../../../src/labmoor/controller/alignment.py)和
[数值测试](../../../tests/test_controller_alignment.py)。两端分别使用隔离源码副本，
两个文件的 SHA-256 前 12 位依次为 `7c0e3c3f7a73`、`45c712c59ed6`。

## 数据与检查

调用方提供已核验的预览和两份完整解析结果。测试以合成 CSV、JSONL 调用
`series_codec.parse`，构造固定的本地预览。两侧的标签、资料标识、原件摘要、
收据和复核权限由调用方核验。对齐函数再核对所选片段、拆分、指标、行数、
有效值数、首尾步号及严格递增顺序。没有可比较的共同步号时仍保留并集。

| 需求子集 | 实际核对 |
|---|---|
| R15、R29 · 相同观测时点 | 逐步区分无记录、记录存在但指标为空、实测为零。按数值步号排序，同一资料可比较不同片段。拆分不同的行不参与，重置前后不拼接 |
| R15、R29 · 原始单位 | 8 种指标均有测试。候选减基线，比例保留比例差。epoch 和 samples 正负差保持整数，核对到 9,007,199,254,740,991。浮点数覆盖最小正次正规数和最大有限双精度数 |
| R20、R21 · 原行与证据 | 混合 CRLF、LF、末行无换行。逐项验证物理行号、从零开始的字节偏移和含行尾的长度。独立序列化并比对 SHA-256。改变图中未显示行的偏移会改变证据原文 |
| R15、R20 · 取样 | 1、127、128 行完整展示。129 行起保留首尾，并按完整并集的行序分 21 个区间。分别验证三组极值、并列取首次、位置去重、全缺区间和恰好选出 128 个点。极值和最后一对由全量行计算 |
| R02、R29 · 拒绝不一致输入 | 覆盖两边的预览计数和步号不符、无有效值、重复步号、非法片段、复用同一片段、未知指标、非有限值及布尔值 |

独立参考算法按点的序号分配区间，再用稳定排序核对每侧与差值的极值。
固定种子 19、237、941，共 21 对不等间距的稀疏曲线。另在两端各做一次
三步枚举。每个步号取无记录、指标为空、0、1 四种状态，排除没有任何有效值的
曲线后余 56 条。对不同曲线做有序排列，3,080 对全部与参考结果、来源位置是否
存在及独立计算的摘要一致。枚举使用测试中的 `curve`、`case`、`oracle`、
`check_evidence`，未计入下述 pytest 项数。

## 双端执行

在各自的私有临时目录复制所需 Python 源码、测试和 pyproject.toml。Windows 使用
既有开发环境，非 root WSL 使用既有纯 Python 开发依赖。以 `python -I -B -X utf8`
调用 `pytest.main`，关闭插件自动发现。等效命令如下。

```text
pytest -q -p no:cacheprovider --basetemp <private-root> --tb=short tests/test_controller_alignment.py
ruff check --no-cache src/labmoor/controller/alignment.py tests/test_controller_alignment.py
ruff format --no-cache --check src/labmoor/controller/alignment.py tests/test_controller_alignment.py
mypy --strict --follow-imports=silent --cache-dir=nul src/labmoor/controller/alignment.py
```

Windows CPython 3.13.7 通过 44 项，1.29 秒。非 root WSL CPython 3.12.3
通过 44 项，1.08 秒。Windows Ruff 两项和严格 mypy 均通过，MYPYPATH 为 src。

## 两份各 8,192 行的对齐开销

使用测试中的 `maximum(False)` 和 `maximum(True)`。步号从安全整数上限减
16,383 开始，每侧间隔 2，第二侧分别错开 1 步或完全重合。两侧 loss 分别取
从零开始的行序号模 29 和模 37。预先解析，逐轮先 `gc.collect()`，再用
`time.perf_counter()` 分别计时 `compare`（含计算证据摘要）和再次调用
`evidence_bytes`（仅生成完整 JSON）。表中为五轮中位数。另开一轮
`tracemalloc` 测量 `compare` 期间 Python 分配峰值，不计已解析输入。

| 环境 | 并集行数 | 有效对数 | 取样点数 | 对齐 ms | 再编码 ms | 跟踪峰值 B | 证据 JSON 字节 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Windows | 16,384 | 0 | 85 | 77.61 | 38.74 | 11,666,428 | 2,212,675 |
| WSL | 16,384 | 0 | 85 | 89.21 | 51.35 | 11,666,428 | 2,212,675 |
| Windows | 8,192 | 8,192 | 120 | 85.80 | 37.82 | 8,663,150 | 1,512,344 |
| WSL | 8,192 | 8,192 | 120 | 63.51 | 32.72 | 8,663,150 | 1,512,344 |

两端证据 SHA-256 一致。完全错开的结果为
`dce5131dd49b2e686e153752d470b9c7bd919c349da90cedfc4932cb964c4274`，
完全重合的结果为
`995b122659a478936ab14bca7378e14ced30561d246c55d19b4b8da78999d2c4`。

测量时本机还有其他开发验证，耗时仅供复测参考。这里核对纯计算，未测数据库、
复核流程、页面、文件发布或安装包。所有输入均为合成数据。是否能跨实验比较
指标定义、样本集和计步方式须由研究者判断，不能将连续步号作为独立重复试验。
