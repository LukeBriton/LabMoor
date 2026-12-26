# 研究工作台跨版本接续与 MCP 字节字段

2026-12-26 UTC，复核 Windows AMD64、Python 3.13.7。
本次仅更新[接续检查器](../../../tools/check-coexistence.py)和测试。
未修改以下已冻结的 wheel。

| wheel 版本 | 源码 | SHA-256 |
|---|---|---|
| 0.1.0.dev6 | `75906a4` | `67377eac5cc3895b6aad2e6382a6632de0e28d4d6865ae2ce5c2837b1c76d823` |
| 0.1.0.dev8 | `cbab8b8` | `b4d57648ed6f7cb33a7e55cfa1c3bb66d86a9b9969018d2f37415345d993bddd` |
| 0.1.0.dev9 | `6e17dc9` | `e1129cdeae9fc5e79522d0d968eff377d86e2ce673be2bdf725e8ab9fa39d9c5` |

## 检查器原先为什么停止

dev6 先启动、dev9 接管时，旧脚本在比对全部 MCP 输入和输出约束时停止。
逐一核对三份包中的 29 个工具，dev6 与 dev8 的定义相同。dev9 相对它们的
变化符合 [ADR-0060](../../adr/0060-storage-numbers.md) 的提案。

| 输出路径 | dev9 变化 |
|---|---|
| `labmoor_list_artifacts.items[].bytes` | 仍接受 0 到 9007199254740991 的整数和 null。在这两项之间新增 16 至 19 位的十进制字符串分支。 |
| `labmoor_list_sync_tasks.items[].progress.pending_bytes` | 保留相同的整数范围，新增 16 至 20 位的十进制字符串分支。两个字符串分支均以 1 至 9 开头，仅接受 ASCII 数字。 |
| `progress.required` | 只有相邻的 `pending_bytes` 与 `unknown_sizes` 交换顺序。两项依然必填。 |
| 以上两个工具的说明 | 各追加同一句，说明超过 9007199254740991 的字节数采用精确十进制字符串。 |

检查器保留[原有 CPU 与时限范围比较](coexistence.md)，完整定义相同仍通过。
遇到变化时，只在旧定义的副本上一次生成表中所有改动，分别逐项比对全量类型和
真实 stdio 工具目录。先启动哪个版本都按基线到候选的方向比较。不跳过输出、
说明、其他字段或整个工具。即使 JSON 布尔值在 Python 中与 0 或 1 相等也会被区分。
旧客户端若预生成了固定输出类型，仍需重新读取工具定义才能解析超大值。

## 复验

将 `$old`、`$next` 设为表中对应的 wheel 文件，摘要取同一行。
在预装开发依赖的隔离解释器中，从仓库根运行。

```powershell
python -I -B -X utf8 tools/check-coexistence.py --baseline "$old" --baseline-sha256 "$oldHash" --candidate "$next" --candidate-sha256 "$nextHash"
python -I -B -m pytest -q -p no:cacheprovider tests/test_coexistence_numbers.py tests/test_agent_storage_numbers.py
```

| 基线 → 候选 | 基线先启动 | 候选先启动 |
|---|---|---|
| dev6 → dev8 | 通过 | 通过 |
| dev6 → dev9 | 通过 | 通过 |
| dev8 → dev9 | 通过 | 通过 |

另从三个已核对摘要的 wheel 直接加载全部 29 项工具定义。三个组合正向比对均通过。
以 dev9 为基线反向比对 dev6 或 dev8 的定义，检查器均拒绝收窄字节类型。

- R04、R07、R09、R10。Windows 在新临时目录离线安装两个实际包，共用合成的
  research-3.4 账本。每组分别从两版开始。未确认提交只发送一次，原 Attempt
  完成核对。跨版本从 512 KiB 接续日志，从 32 MiB 继续取回检查点的最后 257 B。
- R16、R20、R23。核对真实 stdio 读写权限、重复草稿不重复扣减、独立只读共享、
  撤销及未来台账格式拒绝。临时台账升至未知格式后，两版拒绝且文件字节不变。
- [检查器回归](../../../tests/test_coexistence_numbers.py) 17 项，覆盖部分变更、
  反向收窄、正则与位数、空值、字段顺序、其他输出、输入分页、注解和说明等。
  加上[数值测试](../../../tests/test_agent_storage_numbers.py)，Windows 和非 root
  WSL Ubuntu 24.04、Python 3.12 各 33 项通过。变更脚本与测试通过 Ruff 检查及格式检查。

实装使用真实 CLI、回环 HTTP 和独立 MCP 子进程，远端为合成应答。
未连接 SSH、外部模型或真实研究服务器。此处验证历史研究工作台，
不替代后台控制器的独立升级与恢复验证。
