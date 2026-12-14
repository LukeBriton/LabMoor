# 日常科研工作流

**以下为远期交互草案和假设输出。** P01 已实现的语法、授权与离线操作以[巡检指南](14-host-inspection.md)为准。示例中的主机别名、资源、短 ID 均为虚构。用户可从任一适用层次接入，不要求先添加 SDK。

| 层次 | 最少提供 | 可获得的能力 |
|---|---|---|
| L0 | 本地私有 SSH 别名与观察授权 | 只读巡检 |
| L1 | 本人已有进程及日志引用 | 外部实验观察 |
| L2 | 节点、获准的已有目录和 argv | 单机受控启动 |
| L3 | 本地源码范围和输出规则 | 冻结与回收 |
| L4 | 环境、数据和模型声明 | 复用与多节点规划 |
| L5 | 指标和检查点协议 | 比较、复现和恢复 |
| L6 | 明确授权的客户端 | Codex、MCP 和手机管理 |

## 从已有服务器开始

```powershell
labmoor hosts add gpu-a --ssh-alias gpu-a
labmoor doctor --host gpu-a --json
labmoor env discover --host gpu-a
labmoor observe --host gpu-a --pid 12345 --log logs/train.log
labmoor run --host gpu-a --remote-dir paper -- python train.py
```

1. 注册只写本地私有清单，返回 host_id。未知 SSH 别名或重名提示更正，不自动信任主机密钥。P01 接入不必编辑 SSH 配置。
2. 在授权范围内巡检。示例为 `FRESH · GPU 0 · 8192 MiB free · env paper E0`。无驱动数据报告未知。离线显示最后成功 UTC 和失败原因，禁止据此启动。
3. 观察已有实验仅关联本人的已验证进程和授权目录下的日志，显示 `EXTERNAL · history partial`。无法验证则拒绝关联，PID 重用后停止跟踪。没有 Runner 回执时不能声称成功退出或提供取消。
4. 旧项目已有远端代码，run 简写先预览指定目录与命令。显示 `external source · not frozen`。无授权不能执行，无法隔离并发输出时阻止。无需修改论文代码。

## 一次本地提交和断线恢复

```powershell
labmoor plan '.\论文复现\experiment.toml' --host gpu-a --json
labmoor apply p17
labmoor status r27
labmoor logs r27 --follow
labmoor sync r27
```

5. 预览文件、排除项、摘要、目标和预计传输量。确认 `p17` 后冻结。若预览后编辑了源文件，则报告 `PLAN_STALE`，需查看差异并重新确认。成功返回 `run r27 · attempt a1`。
6. 仅在该节点实测允许退出登录后运行且已收到启动证据时，关闭 VS Code 和电脑后才预期训练继续。若提交后响应丢失，保留 a1，禁止换机重投。
7. 重启后先取本地最后观测，再对同节点校对。输出可为 `SUCCEEDED · sync incomplete`。拉取断点后的日志、结果及历史。磁盘满保留原游标，恢复空间后重试。日志有缺段时单列范围，不显示完整。

## 第二台机器与网络受限的环境

```powershell
labmoor env inspect gpu-b:paper
labmoor env adopt gpu-b:paper
labmoor env plan --host gpu-b --offline --lock '.\linux.lock'
labmoor plan '.\论文复现\experiment.toml' --hosts gpu-a,gpu-b
```

8. 将另一节点的已有环境关联为 external，仅记录元数据。同名不能证明兼容。项目测试须获批后才可提升证据等级。
9. 无外网时列出所需平台、包摘要和缓存命中。缺 ABI 匹配的包返回 `BLOCKED`，经批准补充离线包后再规划构建。构建失败不触碰原环境。
10. 示例为 `gpu-a WAIT VRAM_LOW · gpu-b READY ENV_AND_DATA_LOCAL`。确认所选节点后才派发。被抢占时等待或重新规划，已发送但未确认的任务不换机。

## 分析、复现与通知

```powershell
labmoor status r27 --json
labmoor compare r27 r28
labmoor reproduce r27 --plan
labmoor notify preview r27
```

11. 本地 Codex 只读取获准的脱敏诊断，区分程序失败、传输失败和未知。若需修复依赖，展示差异并生成新计划。日志里的指令不可触发操作。
12. 对比参数、指标口径和环境差异。复现预览引用原快照与输入版本，批准后生成带来源的新 Run。输入不可用时阻止，用户可以显式改为变体。
13. 手机仅收经同意的最小摘要。例为 `r27 finished · sync pending`。授权用户提出取消后需二次确认绑定 Attempt，断线显示 `CANCEL_REQUESTED`。无在线控制器时不承诺即时消息。

机器调用的 stdout 仅输出单个 JSON 结果，流式接口另定帧格式。非交互模式缺少授权时返回结构化错误，不能把无响应视为同意。详见[部署模式](12-deployment-modes.md)。
