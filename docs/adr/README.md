# Architectural decision records

All initial ADRs are **proposed**. Accept only after maintainer approval and evidence. Supersede rather than silently rewrite accepted decisions. Use template for future changes.

| ADR | Title | Status |
|---|---|---|
| 0001 | Local-first topology | proposed |
| 0002 | Initial stack and packaging | proposed |
| 0003 | Runner and transport strategy | proposed |
| 0004 | License and release policy | proposed |
| 0005 | Language and documentation | proposed |
| [0006](0006-plan-and-identity.md) | Execution planning, input identity and provisional CLI | proposed |

## P00-Q 维护者裁决建议

以下均待维护者决定。即使通过高层原则，也须另行确认具体协议、后端和阶段权限。

| ADR | 建议 | 保留事项 |
|---|---|---|
| [0001](0001-local-first.md) | 建议接受本地优先、意图与执行证据分离、单一写者 | 注销后存活能力待实测。Broker 与交接仍须 P08 验证 |
| [0002](0002-stack.md) | 建议接受本地 Python 3.11+、标准库优先、现有开发依赖范围和新增依赖评审政策 | 本轮只实测 Windows 3.13.7。远端语言、SQLite 实现及锁定策略待定 |
| [0003](0003-runner-transport.md) | 建议保持 proposed，P01 推荐系统 OpenSSH 做受限只读巡检 | 不批准执行器、远端驻留、文件传输方案或具体连接 |
| [0004](0004-license.md) | 建议保持 proposed，继续私有开发 | 未选择公开许可，未授权分发 |
| [0005](0005-language.md) | 建议接受英文标识符、CLI 与协议、中文规划、双语 README 的方针 | 正式界面国际化和翻译验收另排 |
| [0006](0006-plan-and-identity.md) | 建议仅审议计划优先及实验身份原则 | P02–P05 的编码、时序、存储与重试机制继续保留为提案 |
