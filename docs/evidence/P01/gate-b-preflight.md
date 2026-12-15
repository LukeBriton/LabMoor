# Gate B · 本机预检 · 2026-12-15

状态为预检受阻。真实运行尚未批准或尝试。没有网络失败样本。参考[受管会话及审批条款](../../15-managed-connectivity.md)与[本轮矩阵](hosted-91cacde.md)。

## 已核验的文件

维护者已授权下载。核对 [EasyTier 官方 v2.6.4 发布](https://github.com/EasyTier/EasyTier/releases/tag/v2.6.4)与[发布文件摘要](https://github.com/EasyTier/EasyTier/releases/expanded_assets/v2.6.4)，使用 HTTPS 下载该版本 Windows x86_64 压缩包。先验证整个压缩包，再从唯一匹配的两个条目提取到独立目录，检查 PE 机器类型 AMD64 和落盘字节。两个可执行文件的散列是此次从已核验发行包计算的值。

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| easytier-windows-x86_64-v2.6.4.zip | 32657720 | 27af91e270e554709b048bd32327fefd2dfce5062ae1e8701af7550c6f525f84 |
| easytier-core.exe | 24395776 | da7eb2d24b5416f3d3407636949e964a0750e3f9dc53a828cb6799a57ead445d |
| easytier-cli.exe | 9973248 | d8783e851e944b44a9b71b39fd02f227ec0a2a82b3165c55ead5dd32dcde53a1 |

只保留核验包、程序对及空运行目录供后续审批。未修改 GUI 安装、系统配置或软件分发内容。

## 独立获批的离线版本查询

只允许在非提升权限的受限环境内各执行一次，单项限 2 秒。因该环境不能直接读取私有目录，单独准备了两个临时副本。检查目录权限、重解析点、AMD64 文件散列和 TokenIsElevated=0，调用 observer.query。最初的本地命令行审计钩子未处理 Windows 的空 executable，在系统创建子进程前即中止。修正核对方式后按完整 argv 限制命令。UTC 08:38:48 开始，实际创建两次进程。

| 固定命令 | 结果 |
|---|---|
| easytier-core.exe --version | OBSERVER_TIMEOUT，2 秒预算内未取得有效结果，未确认自报版本。观察器按超时路径收尾，未重试 |
| easytier-cli.exe --version | 约 1348 ms，退出 0，easytier-cli 2.6.4-8428a89d，匹配适配器 |

仅凭此次超时无法确定原因。没有访问配置、发起 RPC、启动网络或进行 SSH 巡检。核对临时副本散列后已删除两个副本及空目录。UTC 08:39:49 在宿主上复查，Core 和 CLI 均无残余进程，GUI 仍在，两个拟用 TCP 端口均空闲，私有 runtime 为空。未验证真实路由和转发 JSON。

## Windows 本机实测

- Windows 10 10.0.19045 AMD64，Python 3.13.7。通过 OpenProcessToken 和 [GetTokenInformation](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-token_elevation) 读取真实本机进程状态。TokenIsElevated=1，TokenElevationType=1，现有 _winstate.ordinary 返回 ORDINARY_USER_REQUIRED。受限沙箱内 TokenIsElevated=0，普通用户检查通过，但不能读取新建私有程序目录。两种上下文的结果不能互相替代。
- 固定 NTFS 卷新建专用目录。Get-Acl 确认所有者为当前用户，父目录权限继承关闭，用户和 SYSTEM 两项授权向子项继承。检查父链及程序、运行目录无重解析点。未放宽任何已有 ACL。私有来源文件待单独核验。
- UTC 08:21:54 调用现有 _winstate.instances 和 listeners，成功读取 Tool Help 进程快照及 IPv4、IPv6 的 TCP、UDP 所属 PID 表。检测到一个已知程序，后续只读产品信息确认 GUI 2.4.5。TCP 50222 和 50223 均未被占用。快照不能证明当前已经入网、目标可达或后续端口不会发生冲突。
- 未调用控制网络的命令，未启动、终止任何外部组网实例，无受管 SSH、转发端口、RPC 端口、临时密钥配置或会话锁需要回收。运行目录为空。未验证强制终止及实际监听释放。

## 阻塞条件和最小后续操作

1. 在另行审核的非提升权限 Windows 登录上下文运行。按该用户重新核验专用目录、身份文件和信任库。若需换账户，须另批私有资料的安全放置和重新绑定。禁止跳过 ordinary 检查、擅自修改 UAC 或扩展文件访问权限。
2. 两次离线查询许可已用完。若需继续排查，可另批仅一次同一散列 Core 的非提升权限离线版本查询并独立记录用时。若拟使用更长的诊断时限，应明确批准，不能用它替代适配器现有 2 秒门槛。真实会话仍需独立授权启动前的版本复核。
3. 尚未得到实际导出 TOML 的私有引用。常见导出目录顶层和 GUI 同目录未找到目标。没有读取 GUI 私有数据库、从连接指南提取凭据或替换为测试样本。[GUI 2.4.5 菜单源码](https://github.com/EasyTier/EasyTier/blob/v2.4.5/easytier-gui/src/pages/index.vue#L25-L39)提供查看或编辑配置入口。仅保存到经核验的本机私有文件。收到引用后用 plan-easytier 离线核对网络身份、实例、DHCP、TCP/UDP peer、监听、RPC、打洞、KCP、QUIC、中继及其他字段。当前不确定是否兼容。不得静默删除 UDP、放开路由或更换目标。
4. GUI 由维护者自行决定是否退出。审批前复查实例及监听，若现有外部路径已可用则优先复用。未获许可不探测目标。
5. 等待实际配置、程序输出、普通用户上下文、目标账户及主机身份确认后，按原条款只提交一次绑定明确计划的运行申请。包括操作员、时限、准入网络、静态对端与中继、No-TUN、两个独立回环端口、每组观察 2 秒、启动 30 秒、仅一次 system-only SSH 和 5/20/12 秒预算、强制终止及 10 秒清理、异常即停。当前没有可供批准的计划摘要，不开放无人值守启动。
