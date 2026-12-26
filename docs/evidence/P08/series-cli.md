# 数值文件导入、重启接续与逐字节导出

2026-12-26 UTC，开发候选 dev11，controller/1、schema 8005。
参见 [ADR-0065](../../adr/0065-local-measurements.md) 与[使用步骤](../../32-local-measurements.md)。
本次覆盖源码，Windows AMD64 Python 3.13.7 与非 root WSL Ubuntu 24.04 Python 3.12。
只用临时私有目录和合成数据。未接触生产根、研究服务器、SSH、外部模型或 GPU。

## 验证结果

| 对应范围 | 证据 |
|---|---|
| R10、R20 | 本机预检未创建根，也未调用客户端。拒绝错误摘要、超限文件、非有限数值、别名和根内路径。位置只供选文件的进程使用。 |
| R20、R28 | 真实签名客户端提交后，在调用返回处模拟丢失回复。创建后的唯一相符记录不会触发自动追加。发送一段超时后只读回一次进度，分别确认已提交和未提交。暂停回执丢失后核对目标版本，进度未变的恢复操作返回未确认。 |
| R15、R20 | 逐行核对 `index`、`line`、`offset`、`length` 和 SHA-256。验证重新计步、按拆分统计、缺失指标和保留首尾的 minmax 采样。 |
| R10、R20 | 对照各段摘要、完整摘要和保存字节。拒绝损坏内容、非规范编码、错位、错误结束标志、目标已存在与导出期间目标被占用。未发布部分文件，原目标保留。 |

[独立进程检查](../../../tools/check-controller-series.py) 在两个系统上均通过。
脚本逐次调用真实 CLI，使用独立服务和签名回环通信。没有注入服务端测试接口。

1. 1024 条 JSONL，每行 1024 B，合计恰好 1 MiB。交替使用 LF 和 CRLF，末行无换行。
   不带批准摘要时只预检，缺写请求 ID 时拒绝。第一次提交 49152 B、48 行。
   重放同一创建决定保持原进度。显式暂停，拒绝过时的版本，再重启服务并恢复接收。
2. 等长改写样本时，原批准摘要和修改后新摘要分别触发 `SERIES_DIGEST` 和
   `SERIES_CHANGED`。重选原文件后续传余下 21 段，全局调度暂停时停在
   `QUEUED`。此时导出被拒绝，未创建目标。
3. 另导入一份 6000 行 CSV 的首段，按 1 项分页找回原记录。取消 CSV 后未收到的
   预留清零，已使用额度恰为 1 MiB 加 CSV 已收部分。
4. 恢复全局调度，最终统计与预检一致，核验回执长 64 位。检查跨片段边界的第 511–514 行。
   片段 1 的验证集 accuracy 有效 256 项、缺失 256 项，采样不超过 200 点。
   最终导出与选中的 1 MiB 文件逐字节一致。再次导出至原目标被拒绝。

## 命令

```sh
python -I -B -X utf8 tools/check-controller-series.py
python -I -B -m pytest -q -p no:cacheprovider tests/test_controller_series_cli.py tests/test_controller_series_codec.py tests/test_controller_series.py
```

Windows 与 WSL 的三组用例均通过 175 项，其中 [CLI 测试](../../../tests/test_controller_series_cli.py)
15 项。WSL 的 pytest 通过既有测试路径加载源码和隔离依赖，使用 `-B`，未带 `-I`。
两系统的独立进程检查均使用 `-I -B`。变更文件通过 Ruff 检查与格式检查，CLI 模块通过
严格 mypy。Windows 另在临时目录用 PowerShell 运行手册的 5 行 CSV 和 6000 行接续样例，
两份导出均与输入逐字节一致。首次测试环境缺少 Windows 原生命令解析变量，补齐测试
子进程环境后通过，未改动系统设置。

实装复验时，使用已安装目标 wheel 的解释器运行
`python -I -B -X utf8 tools/check-controller-series.py --require-wheel`。
该模式会比对发行元数据、包版本和解释器下实际导入位置，不使用源码代替安装包。
