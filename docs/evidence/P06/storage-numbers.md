# 研究工作台、CLI 与限时共享的字节数核对

2026-12-26 UTC，开发候选 dev9，从 `cbab8b8` 开始。
[ADR-0060](../../adr/0060-storage-numbers.md) 为实施提案。
Windows AMD64、Python 3.13.7、Node 22.18.0、Chromium 141.0.7390.37。
本机临时账本和合成 SSH 传输，实际 CLI 入口、stdio 消息、回环 HTTP 和浏览器。
超大检查点只模拟合法的终态索引，未分配同等大小的文件。

## 修复前的复现

在同一合成实验中放入两份 6 B 日志、一份 6 B 文本产物和一个检查点。通过原始终态
回执写入大小，使用原实验的本机记录生成限时共享。两个默认分页请求均取 4 项。

| 检查点字节 | CLI 的未取回字节 | MCP 文件列表 | MCP 同步汇总 |
|---:|---:|---|---|
| 9007199254740864 | 9007199254740882 | 正常 | 正常 |
| 9007199254740991 | 9007199254741009 | 正常 | LOCAL_UNAVAILABLE |
| 9007199254740993 | 9007199254741011 | LOCAL_UNAVAILABLE | LOCAL_UNAVAILABLE |
| 9223372036854775807 | 9223372036854775825 | LOCAL_UNAVAILABLE | LOCAL_UNAVAILABLE |

受影响的文件查询将 `limit` 降为 1 后首项成功，说明错误取决于该页内容。
第三行的工作台提示显示 9007199254740992。回送这个舍入值定位时，服务端返回
HTTP 400 和 `CHECKPOINT_CHANGED`，回送精确整数则成功。普通部分下载的本机进度
33554432 / 33554433 原先显示为“32 MiB / 32 MiB”。

## 修复后的证据

| 范围 | 检查 |
|---|---|
| R10、R16、R20 | [专项测试](../../../tests/test_agent_storage_numbers.py) 运行现代和三种旧版 stdio。单项及汇总独立处理数值边界，最多八个最大检查点，保留普通整数、分页、索引状态和隐私范围。CLI 保持整数。 |
| R13、R15、R20 | 对照存储账、超出额度、基础申请缺口、估算明细、节点磁盘可用字节、项目与实验汇总。定位记录写回精确整数，差一字节或不规范输入均拒绝。指标字段不受转换影响。 |
| R09、R10、R15、R23 | [浏览器检查](../../../tools/check-storage-numbers.mjs) 在 390 和 1440 像素视口运行。超大索引不显示下载按钮，保存位置后核对本机 JSON。另一个 32 MiB + 1 B 文件实际完成首段并暂停，浏览器明确显示余 1 B，重新批准后只取回末字节，最后逐字节核对副本。 |

隔离环境预装项目测试依赖与 Chromium 后，在仓库根运行以下检查。

```powershell
python -I -B -m pytest -q -p no:cacheprovider tests/test_agent_storage_numbers.py tests/test_agent_live.py tests/test_workbench_http.py tests/test_research_storage_budget.py tests/test_research_sync_tasks.py tests/test_research_download.py
node tools/check-storage-numbers.mjs
node tools/workbench-browser.mjs
node node_modules/typescript/bin/tsc --project tsconfig.json --noEmit
node tools/check-ui.mjs
```

定向测试 118 项通过，耗时 102.57 秒。两项浏览器检查、TypeScript、22 个工作台
资源及模块图通过。变更的三个 Python
模块和一份测试通过 Ruff 检查和格式检查，三个源码模块通过严格 mypy。
可把 `LABMOOR_TEST_PYTHON` 指向已安装候选和 pytest 的独立解释器，另行执行
`node tools/check-storage-numbers.mjs --require-wheel`。以上记录仅覆盖源码。
未调用外部模型，未连接研究服务器，未验证远端文件、硬件或真实站点预算。
