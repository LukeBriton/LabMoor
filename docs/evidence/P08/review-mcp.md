# 草稿送审的 MCP 核验

2026-12-26 UTC，基于 `0d90a27` 的 dev15 开发树。范围见
[ADR-0069](../../adr/0069-plan-review.md) 与 [MCP 操作说明](../../28-controller-mcp.md)。
仅使用隔离源码副本、临时控制根、签名回环调用和本机合成实验。

## 授权与结果

| 角色 | 8006 工具数 | 8007 工具数 | 8007 的计划审阅操作 |
|---|---:|---:|---|
| read | 7 | 7 | 可查询本项目计划及送审状态 |
| prepare | 8 | 9 | 另可为此授权自己创建的草稿送审 |
| execute | 9 | 10 | 可送审自己的草稿，可按当前批准版本入队 |
| submit | 8 | 8 | 可查项目，只可提交授权绑定的已批准计划 |
| report | 4 | 4 | 只限已封存的单份报告，无计划查询或送审工具 |

- **R16 读取和写入范围**。仅 prepare、execute 发现
  `labmoor_controller_request_review`。同项目另一份授权不能代原创建者送审。
  跨项目精确 ID 筛选为空。MCP 无批准或关闭工具。测试覆盖受托签名调用拒绝关闭、
  无效版本、未知目的、自由文本、任意路径、伪造项目及额外参数。
- **决定与回执**。两个独立 stdio 进程和操作员 CLI 处理三份草稿。
  两份待审按每页一条查询，筛选先于分页。缺当前版本不能批准待审计划。
  一份明确拒绝，一份批准后撤回，另一份批准并入队。服务保持 PAUSED，
  仅一项任务处于 QUEUED。入队后再撤回返回 ALREADY_CONSUMED。
- **R30 过期与重开**。到期测试仅将服务时钟模拟至批准到期时刻，使用真实签名和
  临时数据库。执行授权读到 EXPIRED，提交被拒绝，单计划授权也已失效。
  另一组在实际服务重启后按原键复读送审和入队回执。旧回执不改变已拒绝或已撤回状态，
  未新增任务。更改同键意图、使用旧 revision 或撤销后重试均拒绝。
- **投影和协议**。服务替身验证审阅记录与计划 ID、项目、摘要、状态和期限的绑定。
  嵌套私有字段、来源描述、运行时、续算记录和签名方标识未进入 MCP 回复。
  上限 20 项的计划页和最大合法 revision 通过现有帧限制。回复前服务版本发生变化时
  不返回已读结果。原握手与单报告投影回归通过。

## 复验

Windows Python 3.13.7 与非 root WSL Ubuntu 24.04 Python 3.12 各 **73 passed**。
两端的 `check-review-mcp.py --source` 均通过，两个独立进程，送审三份、
拒绝一份、撤回一份、消费一份、暂停排队一项。脚本对照服务版本和构建摘要，
复用同目录的 `check-controller-series.py` 与 `check-controller-mcp.py`。
从仓库根使用已具备 pytest 的开发解释器。

```powershell
& $Python -I -B -m pytest -q -p no:cacheprovider tests/test_agent_controller.py tests/test_agent_controller_reviews.py tests/test_agent_report_access.py tests/test_agent_controller_service.py
& $Python -I -B tools/check-review-mcp.py --source
```

```bash
python3.12 -B -m pytest -q -p no:cacheprovider tests/test_agent_controller.py tests/test_agent_controller_reviews.py tests/test_agent_report_access.py tests/test_agent_controller_service.py
python3.12 -I -B tools/check-review-mcp.py --source
```

Windows 另运行 `python -I -B tools/check-controller-mcp.py`，四个真实 stdio 进程、
四项合成 CPU 任务完成。Ruff 和格式检查覆盖六个 Python 文件，严格 mypy 检查覆盖
适配器。安装复验可用 `python -I -B tools/check-review-mcp.py --require-wheel`。
可编辑开发解释器已按预期拒绝该模式，本文未将源码结果计作安装核验。

## 旧服务实测与限制

另在 Windows 使用 `git archive --format=zip 0d90a279f4cbd4bb6ba750e22e9f0b33ffe99399 src/labmoor`
的临时解包副本启动 dev14 服务。用旧版操作员新建独立 8006 根，暂停后签发 execute。
由 dev15 的独立 stdio 进程读取旧菜单、起草、查询并在旧操作员批准后入队。
旧菜单拒绝新的送审动作和精确计划筛选。任务在排队时由旧版取消，保存为单份报告，
再以 report 授权由第二个新版进程读取。两份授权各自撤销后原进程访问均被拒绝。

逐项比对旧版静态定义，五种角色完整工具菜单均与 8006 对应版本一致。
新版操作员访问旧根仍被拒绝。此处只验证 8006 受托通道，没有验证更早结构互通、
历史根迁移、浏览器或模型客户端。未访问真实实验室服务器或调用外部模型。
