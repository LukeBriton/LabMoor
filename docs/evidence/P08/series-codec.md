# P08 · 本机数值文件的逐行核对

2026-12-26 UTC，dev11 开发树，基于 `5865865`。[ADR-0065](../../adr/0065-local-measurements.md)
仍为提议。范围仅含[解析、摘要与曲线](../../../src/labmoor/controller/series_codec.py)。
数据全部在内存中合成，无真实科研资料、生产根、服务器或额外安装。输入由调用方核对
文件边界并提供完整行。缺少末尾换行的文件若在一个合法数字的中间截断，仅凭语法
无法区分，因此仍需独立核对全文件大小与摘要。

## 自动检查

[测试](../../../tests/test_controller_series_codec.py)在 Windows Python 3.13.7
通过 109 项，0.89 秒。非 root WSL Ubuntu 24.04 Python 3.12.3 通过 109 项，
0.64 秒。两端均无跳过。Windows 使用已有开发环境，WSL 的隔离解释器通过已有
纯 Python 开发依赖以相同参数调用 `pytest.main`。Ruff 与严格 mypy 在 Windows 通过。

```sh
python -I -B -X utf8 -m pytest -q -p no:cacheprovider tests/test_controller_series_codec.py
ruff check src/labmoor/controller/series_codec.py tests/test_controller_series_codec.py
ruff format --check src/labmoor/controller/series_codec.py tests/test_controller_series_codec.py
mypy --strict --follow-imports=silent src/labmoor/controller/series_codec.py
```

| 需求子集 | 核对内容 |
|---|---|
| R01、R20 · 本地与跨平台 | CSV、JSONL 使用同一数值解释。重排字段、转义键、空列、null、缺列、LF、CRLF、末行无行尾均有独立样例 |
| R02、R20 · 拒绝错误输入 | 拒绝 BOM、非 UTF-8、裸 CR、空行、多余字段、重名列、转义后重复键、嵌套对象或数组、引号包裹的数字和布尔值。异常只含错误码，无原解码异常链 |
| R15、R29 · 数值口径 | 整数字段只接受无符号十进制整数，零以外无前导零。其余数字遵循 JSON 数字语法，最多 64 个 ASCII 字节。测试安全整数上限、有限双精度最大值、最小正次正规数、非零值下溢为零、负零归一及比例略大于 1 却舍入到 1 的情况 |
| R15、R29 · 时序与缺项 | 同段同拆分的 step 严格递增。切换拆分或暂缺数值不重置 epoch、samples 和 elapsed_s 的下界。显式增大 segment 后可以重新计数。每个指标分别统计有效值与缺项 |
| R21、R29 · 来源 | 逐条按原行起始字节和长度取回，核对含行尾的 SHA-256。CSV 标题占一行。完整行前缀在追加后保持相同的索引、行号、偏移、长度、摘要和数值 |
| R15、R20 · 边界 | 分别核对恰好及超出 1,024 B 一行、1 MiB 一文件、8,192 行、32 组。有效值 200 项全部呈现，201 项起保留首尾和 99 桶内极值。单独验证相同极值取首次、同位置去重、缺项不占桶和时间顺序 |

另在两个最小文件中逐位置替换为其余 255 种字节。每个平台的 CSV 共 6,885 种，
其中 49 种仍是有效测量。JSONL 共 9,435 种，其中 42 种有效。其余输入均被拒绝。
这些用例只验证解析边界。语法有效的变动仍可能改变实验含义。

## 8,192 行测量

使用测试文件中的 `_dense(fmt)`，单个 val 组每行均含八个指标。JSONL 用行尾
空格填充至每行含 LF 共 128 B。预先构造输入后，每轮先调用 `gc.collect()`，
再分别用 `time.perf_counter()` 计时 `parse(data, fmt)`、`summarize(points)`
和 `curve(points, 0, "val", "loss")`。表中为各自五轮中位数。另一次单独开启
`tracemalloc` 记录这三步合计的峰值，输入字节不计入。没有设置耗时断言。

| 系统 | 格式 | 输入 B | 解析 ms | 摘要 ms | 曲线 ms | Python 跟踪峰值 B |
|---|---|---:|---:|---:|---:|---:|
| Windows | CSV | 322559 | 123.164 | 8.144 | 2.401 | 8388014 |
| Windows | JSONL | 1048576 | 136.430 | 6.053 | 1.732 | 8397558 |
| WSL | CSV | 322559 | 92.448 | 6.942 | 2.459 | 8388078 |
| WSL | JSONL | 1048576 | 113.547 | 5.767 | 1.801 | 8397558 |

四组均保留 200 个绘图点，loss 的最小值 0、最大值 96。仅为跨格式复核，
去除与文件格式相关的物理位置和行摘要，按原序对索引、片段、拆分、步数、实际数值、
分组摘要和绘图结果作规范编码。四组 SHA-256 均为
`907884739c0d6671aaf4a97da62a911357c462a537039a20684b8ebe79e4a0cf`。
文件原字节摘要和接收凭证须分别核对。以上测量仅描述本机一次完整解析，
未涵盖多段追加、持久化、跨进程调用、浏览器显示或端到端导入延迟。
