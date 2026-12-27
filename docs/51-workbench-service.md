# 让研究工作台在终端关闭后继续运行

如果常在演示、开会或下班前关掉所有窗口，可在个人电脑上选用研究后台。
配对一次、记住浏览器后，关掉工作台、浏览器和启动终端都可以。
回来时用同一浏览器配置。服务仍在才可以返回。电脑重启或主动停机需要重新配对。

本章适用于从 dev31 起单独安装的研究工作台。**本机 CPU 应用**使用
[维护窗口和 controller 命令](27-local-controller.md)，有自己的后台和队列。
日常只关浏览器且愿意保留研究终端时，仍可按[关闭后返回](49-workbench-return.md)操作。

dev32 独立研究安装可直接使用[桌面管理窗口](52-research-manager.md)。

## 启动后台

先在原应用保存草稿，结束或查清尚未完成的操作。若原研究工作台在前台运行，
先在原窗口按 Ctrl+C 正常结束。不能接管尚在运行的前台进程。
切换运行方式需要一次新配对。下例从本次核验过的研究安装目录操作，
其中有 `workbench.py` 和 `Open-LabMoor.cmd`。**请勿使用其他项目的安装或控制根。**

在 Windows PowerShell 运行以下命令。命令完成后可以关闭 PowerShell。

```powershell
$ResearchPython = '.\Scripts\python.exe'
& $ResearchPython -I -B -X utf8 .\workbench.py --status
& $ResearchPython -I -B -X utf8 .\workbench.py --background
```

在 Linux 研究安装目录运行以下命令。

```sh
./bin/python -I -B -X utf8 ./workbench.py --status
./bin/python -I -B -X utf8 ./workbench.py --background
```

1. 首次应看到 `STOPPED`，确认 `controller_tag` 为原研究根短指纹。
   若显示 `ONLINE`，请先核对是哪次启动，再直接返回。不要试图启动第二个进程。
2. `--background` 首次成功返回 `ONLINE`、`already=false` 和实例编号。
   `opened=true` 表示系统接收了打开请求。在 3 分钟内完成一次配对。
   如果不希望自动打开，追加 `--no-open`，按 `launcher` 给出的相对位置，
   在原私有**控制根**内打开一次性 HTML。启动命令重复执行只显示原进程状态。
3. 在首页选择「记住此浏览器」并确认。再次查状态，看到 `remembered=true`
   后就可以关闭全部窗口。记住这一份配置意味着使用它的人可以行使操作员权限。
   共享电脑上请保留默认的单标签短会话。关闭前先保存所有未提交的编辑。

## 返回同一研究服务

在已记住的配置中再次双击原研究启动器，或使用以下命令。只想复制网址时，
在 `--revisit` 后加 `--no-open`。返回的 `return_url` 只含本机地址和临时端口。
不要共享配对文件、私有根或浏览器配置。若不确定服务是否还在，优先用
`--status` 和 `--revisit`。双击一个已停机的应用会按原有默认方式启动前台。

```powershell
& $ResearchPython -I -B -X utf8 .\workbench.py --revisit
```

8 小时是每段浏览器会话的上限。已记住的配置能在原进程内按需验证并新建短会话。
这不会延长审批、MCP 共享或远端访问权限。返回不会自动提交作业、同步文件，
也不会恢复关闭前没保存的编辑。系统注销、进程结束、清除站点数据、更换配置后，
请核对服务状态再配对。

## 重新配对或停止

- 看到 `BROWSER_NOT_REMEMBERED` 时，先在原标签选择记住。原标签已失效、
  配对页已过期或需换浏览器时，使用 `--pair`，也可以加 `--no-open`。
  这会立即撤销原浏览器、旧标签和工作台内尚未确认的临时操作。
- 完成当天工作时可以手动停止。使用原安装的 `--stop` 后复查 `--status`。
  应看到 `STOPPED`。升级、切换构建、备份、移动目录前必须确认停机。
  **停止工作台不会取消远端作业或释放其预留。** 此模式无系统自启动和无人值守派发。

```powershell
& $ResearchPython -I -B -X utf8 .\workbench.py --stop
& $ResearchPython -I -B -X utf8 .\workbench.py --status
```

## 按实例核对

使用原研究应用的 `labmoor` 命令和原路径写法。ROOT 代表私有控制根。
将 INSTANCE 替换为刚查到的完整实例编号。这样只会作用于所核对的那次运行。

```text
labmoor --home ROOT workbench status --json
labmoor --home ROOT workbench revisit --instance INSTANCE --no-open --json
```

服务已停止时可用 `workbench start`。有意撤销原访问时用
`workbench pair --instance INSTANCE`，停止用 `workbench stop --instance INSTANCE`。
后台命令不接受固定端口。前台的 `O` 和 `R` 仅在前台终端生效。

## 拒绝时如何处理

| 看到的结果 | 下一步 |
|---|---|
| WORKBENCH_BUSY | 有请求尚未结束。先等当前操作完成，核对回执并关闭不再使用的页面 |
| CONTROLLER_BUSY | 先检查原前台终端、构建和安装。不要删锁文件或通过 PID 停服务 |
| STALE | 未发现原持锁服务，但保留了同一构建的上次记录。先核对中断前的操作，再用原安装明确启动 |
| CONTROLLER_CHANGED、MANAGEMENT_CHANGED 或 REVIEW_REQUIRED | 核对安装、原根短指纹和实例。保留现场，不手改运行记录 |
| START_UNCONFIRMED、STOP_UNCONFIRMED 或 SERVICE_UNAVAILABLE | 启停结果未确认。查原应用状态和在途操作，避免自动重发 |
| BROWSER_OPEN_FAILED | 使用原浏览器打开提示的干净网址，或仅查询回访网址 |
