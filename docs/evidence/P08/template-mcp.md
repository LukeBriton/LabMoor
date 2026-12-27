# 参数模板与 MCP 角色投影

关联 [ADR-0070](../../adr/0070-grid-templates.md) 与[本机 MCP 指南](../../28-controller-mcp.md)。
只使用私有合成根和本地 stdio 进程，无外部模型、网络下载或实验数据。

## 来源与复现

在临时目录准备两个旧源码归档，工具先核对提交标识、路径和文件内容摘要，再从归档启动旧服务。
以下命令从仓库根运行，`$Archives` 指向新建的私有目录。

```powershell
git archive --format=zip --output="$Archives/dev14.zip" 0d90a279f4cbd4bb6ba750e22e9f0b33ffe99399 src/labmoor
git archive --format=zip --output="$Archives/dev15.zip" 2ba4617eab7ddd93fffa70addac11d154b715912 src/labmoor
python -I -B -X utf8 tools/check-template-mcp.py --source --archives $Archives
```

安装验证用安装目录的 Python 和 `--require-wheel` 替换 `--source`。
Windows 源码测试退出 0，跨 8006、8007、8008 共 8 个 stdio 进程，两版模板，
一份已消费批准，4 项实际本机合成训练全部成功。安装版与完整回归记录随对应候选提供。

## 核对内容

- 针对旧服务按其原有能力列工具。8006 无送审工具，8007 支持送审。旧根未原地迁移。
- 8008 下由操作员保存模板并追加版本，选中历史版本另起草稿。项目角色的计划、
  事件与回执没有模板名称、引用和版本摘要，模板写入不产生受托工具。
- 受托方可以按已有权限送审自己的计划。单计划入队授权绑定已批准版本。
  进程重启后，相同请求可重读原回执，不能重复创建任务。逐项核对完成状态和比较结果。
- 拒绝条件、旧版本菜单和结构投影见 [专项测试](../../../tests/test_agent_template_projection.py)
  与[进程用例](../../../tools/check-template-mcp.py)。作用域限制不提供跨系统用户的隔离。

## 两个安装版之间的回退

2026-12-27 UTC 在 Windows 与非 root WSL 复测。使用分别从 `2ba4617` 和 `a25a1e6`
构建的两个独立 wheel。每个安装版各初始化一个新合成根，启动、暂停、登记项目，签发
600 秒的 `read` 授权。对同一根分别用两个应用的 Python 运行
`-I -B -m labmoor controller --home ROOT mcp --grant GRANT_ID --legacy`。
独立发送 initialize、notifications/initialized、tools/list 后关闭标准输入。

| 被访问的服务 | dev15 客户端 | dev16 客户端 |
|---|---|---|
| dev15，8007 | 列出 7 个只读工具 | 列出 7 个只读工具 |
| dev16，8008 | 初始化拒绝，退出 3 | 列出 7 个只读工具 |

核对服务端返回的工具均无模板操作，读取前后的事件页相同。各自撤销授权后重复初始化，
所有组合均拒绝，退出 3，标准输出与错误流为空。最终两个服务均已停止。
回到 dev15 时仍需使用 dev15 的应用和可读的控制根。此处只确认项目只读客户端的兼容范围。
