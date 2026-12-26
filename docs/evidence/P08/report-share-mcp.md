# 单份封存报告的 MCP 实测

2026-12-26 UTC。基于 `6ce856d` 的 dev13 开发树，`controller/1`、schema 8006、local-cpu。
范围见 [ADR-0067](../../adr/0067-frozen-report-access.md) 和
[操作手册](../../28-controller-mcp.md)。本页只记录开发树的定向测试。

## 观察结果

| 核对项 | 实际结果 |
|---|---|
| R16 权限与输入 | `report` 仅列四个只读工具。项目角色未增加报告工具。报告、项目、任务、路径和请求键等额外参数被拒绝。四种协议模式均覆盖，最早的初始化版本只返回文本 |
| R16 输出与边界 | 签名服务替身提供嵌套的无关私有字段，工具投影不含它们。非法类型、摘要不符、曲线游标错位或回复前换实例均未交付数据。16 个分组和末页 20 个点通过现有帧限制 |
| R30 期限与撤销 | 临时真服务签发两份授权。仅模拟墙钟前进 120 秒，60 秒授权到期，600 秒授权继续可读。还原墙钟后独立撤销第一份，禁止退回项目读取 |
| 两个进程与两份报告 | 同一项目三种 seed、学习率 0.04 与 0.08、目标三轮。入队六项，一项在暂停期间取消，五项真实合成 CPU 训练完成。分别封存全部六项和 seed 7 的两项。各进程只看到对应报告，不能用另一份报告 ID 切换范围 |
| 数值与缺失 | 用操作员报告逐项核对末点、分组、跨页曲线、配对差值、样本标准差。第一份有两对，seed 11 的候选标为 CANCELLED，曲线为空。第二份仅一对，标准差为 null |
| 中断与重开 | 原进程在控制器停止后读取失败。重启后实例变化，两份摘要和数值保持一致。撤销第一份后其工具列表为空，第二份仍可读取。撤销第二份后也拒绝读取 |
| Codex 本机互通 | Windows Codex CLI 0.177.4 经 `--legacy` 发现并调用全部四个工具。除读取时间外与第二个 stdio 进程结果一致，撤销后原客户端读取失败 |

## 复验

Windows Python 3.13.7 和非 root WSL Ubuntu 24.04 Python 3.12 两端均为 **57 passed**。
包含新用例和原有 controller MCP 回归。Windows 使用可编辑开发解释器，WSL 的 pytest
使用源码及现有隔离测试依赖。进程检查使用带独立用户和临时目录的解释器，
WSL 仅将源码包复制至临时无 pip 的虚拟环境。均未打开现有控制根。

```powershell
& $Python -I -B -m pytest -q -p no:cacheprovider tests/test_agent_report_access.py tests/test_agent_controller.py tests/test_agent_controller_service.py
& $Python -I -B tools/check-report-mcp.py --codex (Get-Command codex.exe).Source
```

```bash
python3.12 -B -m pytest -q -p no:cacheprovider tests/test_agent_report_access.py tests/test_agent_controller.py tests/test_agent_controller_service.py
"$Python" -I -B tools/check-report-mcp.py
```

两个平台的进程结果均为 `edition=development`、两个独立 stdio 进程、两份报告、
成功五项、取消一项。Windows 的 `codex_tools=4`，WSL 未启动 Codex。
Windows 开发环境添加 `--require-wheel` 返回 2，正确拒绝将开发树计为安装验证。
Ruff 检查和格式复核覆盖三个 Python 文件，严格 mypy 检查覆盖适配器，均通过。

Codex 使用一次性配置、临时只读线程及不可用的回环模型地址，没有发起模型回合。
未连接真实研究服务器、外部模型或生产控制根。同一账号的本机文件权限和已经交付
给其他客户端的数据不受撤销约束。未在此处验证正式安装、历史迁移或 GUI。
