# 本机候选开发记录

## 2026-12-26 UTC · 启动

- 起点 `75906a4bb70c1890587175f4bedede3d4e05677e`。开始时
  `git status --short --branch` 仅 `## main...origin/main`，单一工作树。
  `git fetch --no-prune --no-prune-tags origin` 成功，左右差异 0/0。
  本轮使用本地分支 `candidate/p08-local`。GitHub 连接器与仓库 REST 元数据均返回
  public，后者 private=false。维护者仅授权私有候选推送/发行，故不推送、不发远端
  标签、不改变可见性、不触发托管工作流。保留本机提交、构建、核验和安装。
- 本轮单次授权覆盖 P05–P09 本机实现、并行、合成测试、提交与候选发行，
  替代旧逐阶段停等。保留 AGENTS.md、维护者验收权与现场隔离。
  真实服务器操作及生产修改均为 0。不检查私有实验。机器上存在多套目录，
  不能从源码或目录名判断哪一套正在使用。原控制根、启动器及全局配置均不接管。
- 已有 dev6、v1 账本、research-3.1 至 3.4、工作台、2/22/5 种工具、
  存储/计算预留、核销、分段同步与当前数据的报告。优先填补常驻权威、
  审批消费、任务持久性与恢复、安装后多客户端闭环。其次补历史报告复算、
  比较、同步和备份。真实 GPU、主机恢复与站点核验暂缓。
- 基线 Windows Python 3.13.7，pytest 9.2.0。执行
  `python -m pytest -q tests/test_{capabilities,controller_compatibility,research_storage_breakdown,research_plan_replay,research_backup_settlement,workbench_http,agent_stdio,research_reporting}.py --tb=short`
  （花括号代表八个展开文件）。131 passed，47.90s，退出 0。
  Runner SHA-256 按 3.1–3.4 顺序为
  `98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547`、
  `528bf4659fd535300448768fc42a57aae10ec27924888f54fe6ba5cc351ded7e`、
  `1e5b2924cc9cbe518a9c86bc1b2295fbd481d762bae535aa6499593da8a146cf`、
  `405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc`。

| 负责人 | 同工作树的独立范围 | 状态 |
|---|---|---|
| 集成 | [契约](../../adr/0055-local-controller.md)、控制服务、CLI、数据库、构建和验证 | 开发 |
| workbench | 工作台静态模块、类型和浏览器测试 | 开发 |
| agentclient | 受托 MCP 适配器和多进程验证 | 开发 |
| science | 有界 CPU 训练、比较和确定性测试 | 开发 |

仅集成人操作 Git 索引。合成测试按进程隔离根。旧版协议和既有资格记录独立。

## 01 · 本机队列与实验

从 `64a09ae` 开始，集成、science 完成 schema 8001、操作事务、审批、跨项目
队列容量、项目范围、事件与合成分类器。固定内置源码按字节入库。任务在本机线程
完成，未开放用户程序。Windows 实验用 3 个种子、2 档学习率、40 轮，六项在进程内
完成需 3.081 秒，WSL 非 root 需 2.307 秒。重开结果一致，仅用于验证流程。
R01、R04、R06、R13–R17、R20、R21、R23、R28–R30 的本机子集见
`test_controller_decisions.py`、`test_controller_training.py`、`test_controller_analysis.py`。
与 `test_agent_controller_service.py` 合跑 Windows 67 passed，6.16s，退出 0。
其中两项依赖下一笔服务适配。WSL 单独测试训练与比较 38 passed。尚未安装。
并行中的 GUI、CLI、MCP 和旧报告修复单独集成。分支未推送，origin/main 仍为起点。
