# P01-G · Gate A-G 真实逐卡核验

2026-12-15，基线 2748b54 加本次 GPU v2 工作树。维护者已报告候选机普通 nvidia-smi 成功，未提供逐卡静态值，未重复普通命令。候选机与[故障样本](nvidia-incident.md)不同。207 项本地回归、3 个子测试通过后，单独取得 30 分钟内一次巡检许可，维护者确认身份、权限及已就绪的外部网络。

## 受控操作

初次沙箱离线访问 SSH 目录被拒，窄范围批准后只核对本地配置、身份文件引用、3 条匹配信任记录及绑定。未读取私钥内容。通过隔离开发解释器 -I -B 从工作树调用 cli.main。下列顺序已执行，名称和私有参数以变量代替，不提供可重放的批准值。先用 inventory.import_ssh 和 inventory.save 单独登记一个 external-overlay 配置。启动前重新比较 profile、scope、信任绑定、探针摘要和时间，并通过本地审计钩子只允许匹配的一个系统 SSH 进程。

```powershell
$g = @('hosts','authorize','--host',$id,'--known-hosts',$trust,'--system','--gpu','--gpu-details')
labmoor --home $private @g --json
labmoor --home $private @g --confirm $binding --json
labmoor --home $private doctor --host $id --refresh --json
labmoor --home $private doctor --host $id --cached --json
labmoor --home $private gpu list --host $id --json
labmoor --home $private hosts revoke --host $id --json
```

UTC 07:54:47 起，07:54:48 采样并完成撤权。系统 OpenSSH，p01-direct-2，严格验钥，仅指定公钥，Agent 禁用。5 秒连接，20 秒本机进程等待，12 秒远端探针，每项工具 2 秒。实际 SSH 调用计数 1。固定系统 Python 成功返回，独立验证记录结构、授权范围、私有缓存、离线投影、敏感字段排除和撤权后许可文件缺失。

| 观测 | 结果 |
|---|---|
| 系统 | Linux x86_64，40 逻辑 CPU，128544 MiB |
| 卡 0 | 24576 MiB，空闲 3317 MiB，利用率 100% |
| 卡 1 | 24576 MiB，空闲 6366 MiB，利用率 100% |
| 身份和版本 | 两个完整 UUID 互异，型号均通过格式检查。每卡驱动和内核模块版本均为 575.57.08。驱动 CUDA 能力 12.9 |
| 编译器 | release 12.0，V12.0.140。默认 Toolkit 文件无可用版本 |
| 工具 | devices、capability、compiler 分别 48、48、7 ms，均退出 0 |
| 命令结果 | 刷新、离线复读、GPU 列表均退出 6，fresh，仅 toolkit:no_metadata。无 failure、无身份隔离。撤权退出 0 |

UUID、私有账号、地址、信任和配置摘要不落库。离线数据与本次原始结构化结果一致，完整私有缓存留在本机。两次独立证据都支持设备查询正常，无法比较独立型号或数量。空闲显存、利用率仅表示该时刻。没有激活环境、加载框架、运行负载或验证 CUDA 实际可用性。正常路径通过。没有重试、换机、复测故障机或使用受管连接。

## A2 待独立批准

如需真实多机证据，由维护者私下选两台，逐一确认别名、不同端点与信任、账户、身份引用、现有路径、时窗和各自 scope。每台最多一次同预算的显式单机刷新，逐机记录 UTC、独立 binding 和 TTL。未经另批不纳入故障机。遇身份、网络或协议异常停止。成功或结构化部分成功后离线 gpu list 按主机和设备核对，未知保持未知，对比每台缓存与聚合，核实一方失效不污染另一方，最后逐一撤权。未授权批量刷新，本轮未执行。
