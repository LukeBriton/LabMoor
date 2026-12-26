# ADR-0066 · 安装目录绑定的本机维护窗口

状态 proposed，适用 dev12。沿用 [0057](0057-candidate-install.md) 和
[0059](0059-offline-maintenance.md)。在没有浏览器会话、服务已经停止或需要
从旧候选离线恢复时，操作员仍应能看清当前安装、控制器、预期影响和恢复目标。

## 范围和兼容性

- 只在新 local-cpu 安装提供第二个入口 Manage-LabMoor.cmd（POSIX 为
  Manage-LabMoor）及 workbench.py --manage。使用随 Python 可选提供的
  tkinter/ttk。依赖不可用时明确失败，所有 CLI 和原工作台入口独立运行。
  新入口只在用户显式启动后创建窗口，无常驻代理、自动启动、系统服务或额外监听器。
  窗口退出不停止控制器。不会通过浏览器、MCP 或 SSH 接受维护请求。
- 安装绑定 local-cpu-2 固定两个启动文件以及 workbench.py 的内容，检查应用包、
  版本、控制根路径与完整身份。保留 local-2 与 local-cpu-1 的检查。
  维护窗口只能管理已绑定的一个当前根。选择旧目录仅供显式停机核对和备份，
  不能从该选择启动服务或改写绑定。用户需在本地私有目录保存备份与恢复结果。
- 不新增数据库表。dev11 与 dev12 使用同一 controller/1、local-cpu、8005
  及相同持久记录。已知兼容的旧 CLI 协议保留，授权、计费和调度不会自动扩展。
  使用原应用核对、备份、停机后再切换。不同构建的运行实例不得由新维护窗口控制。
  8001–8004 保持只离线兼容，未知版本拒绝。没有旧式研究台账或站点控制入口。
  回退使用未改动的原根和原安装。若已有新决策，不能把旧副本当作最新。

## 本机应用内接口

由 Python 同进程调用 `labmoor.controller.maintenance.Center`。构造函数接收
已经复核的 home、完整控制器 ID 及安装报告。UI 不保存密钥，不拼接命令。
所有路径均为 pathlib.Path。错误用 Problem.code，其他错误显示 LOCAL_IO，
不展示异常、目录清单、凭据、原始日志或用户实验内容。

- `center.overview()` 只读返回字典
  `{at,controller_tag,version,api,schema,build,wheel_sha256,service,mode,capacity,counts,actions,ticket}`。
  counts 为各合成任务状态数，缺项为零。service 为 ONLINE、STOPPED、UNCONFIRMED
  或 DIFFERENT_BUILD。仅根据 actions 启用按钮。首次打开只发这项查询。
  actions 是 start、recover、open、pause、resume、drain、stop 的子集。
  ticket 为不显示、不落盘的预期状态摘要，绑定根、构建、实例和模式。
- `center.control(action, ticket)` 在用户确认后核对身份和当前状态。
  不同实例或服务状态变化返回 REVIEW_REQUIRED，旧票据不能影响替代实例。
  发送控制操作使用已有签名 IPC 并约束目标实例，停止再次确认锁和台账。
  `pause`、`resume`、`drain`、`stop` 和 `open` 接受可选 `expected_mode`，
  在锁内检查。在建新会话或写入决定前模式不符即拒绝。旧客户端可省略此字段。
  启动与恢复时把只读核对的摘要传给受控子进程，独占锁和写事务内重验身份、事件头、
  模式、实例和起止时间。Open-LabMoor 对未证实停机返回 RECOVERY_REQUIRED。
  在维护窗口使用原应用确认旧进程已退出。
  只有显式 recover 可恢复未证实停机的根，凭原独占写锁协调，不杀 PID。
  调整和启动返回 `{action}`，打开返回 `{action,opened,launcher}`。
  如果浏览器未打开，仅在私有界面提示本机打开相对路径。不显示配对码。
  成功或失败后均重新查询实际状态。禁止盲目重试。
- `center.inspect(home)` 只读核对显式选择的已停机源，返回
  `{controller_tag,schema,capacity,counts,ticket}`。counts 与该版的备份清单相同。
  `center.export(home,output,ticket)` 在写锁和同一读取事务内重对根、事件链头、
  模式、版本、计数和凭据后导出。返回现有 backup 的摘要。必须创建新文件。
  目录选择后不自动备份。原目录和所选路径留在本机。
- `center.verify(file,sha256)` 使用来自可信渠道的完整摘要独立校验，
  返回既有 verify-backup 响应。不能自动把文件算出的摘要当作预期值。
  `center.rehearse(file,sha256,target)` 对全新路径做 dry-run，返回既有
  restore 结果和 ticket。预演票据绑定原件、目标、摘要、预演结果并仅限当前窗口。
  `center.restore(file,sha256,target,ticket)` 单次使用，重新核验包和目标，只发布
  未启动、PAUSED 的全新根。失败也需重新预演。不能覆盖已有目录、改变当前安装
  或自动启动新根。显示新 controller_tag、复核计数、重新绑定新应用的下一步。
- 维护 UI 使用一个有界工作线程，所有 Tk 交互留在主线程。长操作提供可见反馈，
  不排队重复提交，未确认结果不报告成功，操作进行中不得销毁窗口或中途杀进程。
  输入变化后丢弃先前审阅凭据，切换路径须重新核对。任何新增权限需另行决策。

## 验证重点

使用无敏感内容的隔离安装，核对真实后台启动和停机、不同应用构建、
旧实例竞态、异常退出、活动库拒绝、异地预演、目标占用和复用票据拒绝。
GUI 测试须调用实际控件与后端；无图形环境保留明确拒绝并验证 CLI。
历史根和新根使用真实 wheel 分开测试。任何本机结果均不能替代实机或生产验证。
