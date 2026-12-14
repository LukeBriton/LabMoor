# First Codex prompt (copy into local Codex)

你现在在 LabMoor 的本地初始化仓库中工作。请先完整阅读 AGENTS.md、README.md、docs/status.md、docs/00-project-brief.md 至 07-upstream-research.md、docs/adr/ 全部现有 ADR。

只进行 P00：先检查 Git 状态、验证当前脚手架与文档一致性；针对列出的上游候选阅读公开仓库、具体代码/测试、许可证及发行历史，记录精确 revision 与引用、明确已验证与未知。对需求逐条作适配/缺口矩阵，重点是 Windows 本地、普通 SSH 用户、无 LLM 凭证上服务器、不可靠网络、幂等提交、运行状态恢复、GPU 资源竞争和环境复用。比较直接复用、适配器、自写最小 runner 的方案；提出 ADR 修订、P01 的最小任务和测试计划。不要盲目重写上游已有功能。

仅允许本地非破坏性读写与测试、公开资料查询。不得连接真实服务器、执行远程命令、下载大型模型、构建远程环境、修改系统、启动后台服务、提交/推送 Git、创建远程仓库或发布包。若有需要必须提出单独授权请求。不得将凭证、日志中的敏感内容或真实研究数据放入 Git。

在 docs/evidence/P00/ 中保存研究报告、需求映射、验证记录及建议；若尚未通过验收门槛，明确阻塞项。达到 P00 退出要求时将 docs/status.md 标为 review-ready（不是 accepted），给出变更、实际测试结果、未验证事项、Git 状态和下一阶段建议，然后停下等待维护者验收。不得提前实现 P01 或其他阶段。
