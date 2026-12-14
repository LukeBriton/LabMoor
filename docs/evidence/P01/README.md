# P01 维护者交接 · 2026-12-15

**awaiting real-host qualification**。本地实施完成，未接受 P01。未进入 P02。真实主机和受管网络均未执行。见[台账](../../status.md)、[实施前清单](plan.md)、[使用指南](../../14-host-inspection.md)和[独立门槛](gates.md)。

## 维护者裁决与资格

[维护者接受 P00 与 P00-Q](../P00/acceptance.md)。路线 D 保留按证据复用上游的选择。ADR-0001、0005 接受。0002 仅接受本地 Python 栈、打包和依赖政策。0006 仅接受计划优先和实验身份原则。0003、0004 继续提案，系统 OpenSSH 只获准用作 P01 只读基线，保持私有。新增 [0007](../../adr/0007-connectivity.md) 为提案。远端运行时、正式协议、存储、快照、环境绑定、调度和后端未定。

| 分项 | 当前证据与缺口 |
|---|---|
| P01 核心实施 | 两种登记、独立许可、只读 SSH、结构化观测和离线恢复已实现，无新增运行依赖 |
| 真实主机 | Gate A 待授权和实测，当前无已批真实目标。未核验客户端实际行为、远端登录策略、GPU 或环境 |

## 实现与评审重点

- [inventory](../../../src/labmoor/inventory.py) 负责选择单个别名和手动登记。采用 JSON v1，便于标准库对称读写。最多 32 台，每个稳定 ID 一个端点，名称与别名须可展示。预览摘要确认后保存，另行核对身份、信任文件并批准观察范围。支持全局默认值、Host *、单别名、HostName、User、Port、IdentityFile 和 UserKnownHostsFile。标量首次匹配优先。多重身份、代理、命令、Include、Match 或转发等一律拒绝。保留原文件。
- 系统网络提供路径，native 和 external-overlay 都不会管理网络。 [transport](../../../src/labmoor/transport.py) 生成受限直连参数，忽略通用配置，严格验钥，禁交互、复用与转发。限一次、连接 5 秒、进程等待 20 秒，4 KiB 请求、64 KiB 响应、8 KiB 诊断。固定命令经 POSIX 引号处理，标准输入只传结构化范围，写完关闭。255 统归身份、认证或连接失败，不依赖本地化消息。
- [探测](../../../src/labmoor/_probe.py)只面向受信 Linux 系统 Python。[校验](../../../src/labmoor/observations.py)约束返回字段、类型、条数、长度及缺失原因。基础为系统和架构，可选 CPU 与内存、最多 32 卡及 8 个本人环境前缀。驱动能力、toolkit、框架构建和已装运行库各自报告，运行可用性始终未验证。仅查询一个固定 toolkit 位置，部分符号链接布局、无 dist-info、不同包名、较旧的工具或解释器可能导致缺项。不能据此判定机器无卡或环境可用。
- [state](../../../src/labmoor/state.py) 和 [private](../../../src/labmoor/private.py) 分离授权与缓存。绑定涵盖主机、端点、账户、凭证引用、别名、网络模式、策略版本、批准范围及信任文件内容。UTC 记录含最近成功与未解决失败，300 秒过期。异常 SSH 身份会隔离旧结果，恢复备份或随后超时均不能解除。每台单份备份，原子替换，不含许可。操作者须保护目录、维持单写者和信任文件稳定，摘要无法抵御本机同权限篡改。离线读取无法证明当前在线或身份未变。
- [commands](../../../src/labmoor/commands.py) 和 [cli](../../../src/labmoor/cli.py) 默认离线。仅显式 doctor --refresh 可能联网。批量刷新串行，过滤无许可项并逐机重新核验。各主机独立返回，部分成功退出 6。gpu list 只投影缓存，逐卡显示。终端和 JSON 均应按私人信息处理，禁止将实际主机结果贴入公开证据。

## CLI 例子

以下从空的合成目录开始，预览后仍为空。完整的保存、授权、离线复读和故障诊断见[使用指南](../../14-host-inspection.md)。

```powershell
$demo = Join-Path $env:TEMP 'LabMoor synthetic preview'
labmoor --home $demo hosts import-ssh --file examples/ssh.synthetic.conf --alias demo-gpu --id demo --json
labmoor --home $demo hosts list
labmoor --home $demo hosts list --json
```

人读输出为 `No hosts registered.`。最后一条的单值输出为

```json
{"schema_version": 1, "ok": true, "hosts": []}
```

## 需求与可观察证据

| 需求与案例 | 本地用例与判据 | 残余范围 |
|---|---|---|
| R01、R20 · Q01 | test_cli、test_manifest、test_import_and_preview、test_inventory_schema_and_duplicates 和安装后验证。非法输入返回非零，预览无写入，私有参数不回显 | 正式执行协议未定 |
| R01、R03 · Q02 | test_approval_refresh_cache_recovery、test_multi_host_and_trust_failure、test_timeout_and_boundary。失败保留时间与历史，每台独立，离线不启动 SSH | 真实网络中断待验 |
| R02、R19 · Q03 | test_reject_directives、test_reject_invalid_profiles、test_fixed_invocation、test_controlled_subprocess_errors、test_change_invalidates、test_cache_identity_failure_and_corruption。未知密钥和变化均使用受控退出 255，禁止自动信任、跨绑定读取或恢复绕过 | 真实客户端选项和密钥行为待验 |
| R03、R20、R25 · Q26 | test_probe_metadata、test_probe_missing_gpu_and_environment、test_conda_detection、test_untrusted_response、test_scoped_offline_observations。检查多卡、空值、范围、污染截断、JSON 与脱敏 | 目录描述符用例需 Linux，尚无真实设备查询 |
| R21、R02 · Q30 子集 | test_atomic_failure、test_approval_refresh_cache_recovery、test_cache_identity_failure_and_corruption。写入失败保留旧记录，备份损坏拒绝覆盖，撤权后禁止恢复 | 作业台账、日志备份和清理后置 |
| R03、R25 · Q14/Q16/Q24 前置 | 版本字段分离、静态包名、过期状态，无运行时结论 | 未做资源竞争、构建或漂移判定 |
