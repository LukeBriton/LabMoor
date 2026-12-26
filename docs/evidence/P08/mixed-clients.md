# S4 · 同一控制根上的浏览器、CLI 和三个 MCP 客户端

2026-12-26 UTC。Windows 开发树 `0.1.0.dev8`，schema 8002，Chromium
141.0.7390.37，Node 22.18.0。完整到期检查时的应用构建摘要为
`6ebb7e6e0213fe9c18ae5b2ed700db54359e8512c60d1f9ae2041137446bad5e`。
这是含开发中界面资源的源码检查，已安装候选需使用各自构建摘要另行核对。
依据见 [0055](../../adr/0055-local-controller.md)、
[0059](../../adr/0059-offline-maintenance.md) 和
[受托客户端说明](../../28-controller-mcp.md)。

## 复现

使用已有的 Playwright Core 和 Chromium，从仓库根运行。
每次都创建临时私有目录、两个合成登记和新的本地 CPU 控制器，未提供复用已有根的入口。
仅通过显式参数选择源码或已安装 wheel。解释器、浏览器和软件包均应预先核对。

```powershell
$env:LABMOOR_TEST_PYTHON = (Get-Item .\.venv\p00q-dev\Scripts\python.exe).FullName
node tools/check-controller-mixed.mjs --source --expiry
```

验证某个已安装候选时，将环境变量改为该应用的 Python 绝对路径。

```powershell
$env:LABMOOR_TEST_PYTHON = (Get-Item .\CandidateApp\Scripts\python.exe).FullName
node tools/check-controller-mixed.mjs --require-wheel --expiry
```

`--require-wheel` 核对独立解释器、发行包元数据和实际导入文件位置。
本机开发解释器冒充已安装包的负例在初始化前退出 1。去掉 `--expiry` 可快速复查其他步骤，
不会声称验证授权到期。检查工具只输出阶段、版本、公开构建摘要和计数。
网页只允许访问本次临时启动页和对应回环服务。

## 源码实测

`node --check tools/check-controller-mixed.mjs` 和带 `--expiry` 的源码命令均退出 0。
三名客户端是独立 stdio 进程。两份执行授权属于同一项目，分别使用 2026-07-28 和
2025-11-25 协议，第三份授权只能读取另一个项目。

| 过程 | 已核对的结果 |
|---|---|
| 浏览器暂停调度，一名代理准备两项参数组合 | 相同请求的 MCP 重放与带授权的本机客户端重放都得到原草稿。改动参数后得到 `REQUEST_CONFLICT`。未批入队得到 `APPROVAL_REQUIRED` |
| 操作者核对创建者、组合数和精确摘要，在浏览器批准 | 两名执行代理并发入队，只有一方成功，另一方得到 `ALREADY_CONSUMED`。胜方重放得到同一对任务。隔离项目看不到草稿、任务或其他项目内容 |
| 原页面失效、暂停态重启、续读 | 共四次配对。再次配对使旧标签失效。服务关闭期间原 MCP 进程得到 `SERVICE_UNAVAILABLE`。重启后实例变化、控制器不变，任务仍暂停，重复请求不新增任务 |
| 浏览器撤销胜方授权 | 旧客户端工具列表为空，即使原请求重放也得到 `GRANT_REVOKED`。另一方从重启前的事件游标读到撤销事件，并继续查询 |
| 浏览器恢复派发并跟踪 | 两项各 72 轮，客户端观察到进行中和完成状态，分页取得指标。两项比较与 CLI 一致 |
| 浏览器保存报告、批准续算 | 受托入队续算得到 `PERMISSION_DENIED`。操作者另行入队到第 128 轮，新 Attempt 的前 72 个点与原任务一致。浏览器显示沿用轮次，再配对后可重开原报告 |
| 授权边界 | 通过受托本机接口单独拒绝九项操作，含保存、读取及导出报告、创建续算、审批、恢复派发和配对。受托结果与重放均不带新增的环境和血缘字段。MCP 不返回报告 ID、授权 ID、项目名称或本机路径 |
| 真实到期 | 只读授权满 60 秒后得到 `GRANT_EXPIRED`，工具列表为空。另一项目的有效授权仍可读三项任务 |

合计两次审批消费、三项成功任务、272 条进度记录、291 条本项目事件。
脚本核验服务正常停机、客户端退出和临时目录清理。未访问研究服务器、在线模型、
生产台账或全局客户端配置。同一系统账号下的合作进程仍共享本机文件访问边界。
