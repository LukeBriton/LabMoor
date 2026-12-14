# ADR-0001: Local-first topology
Status: proposed

Context: unreliable network, local Codex credentials, ordinary-user shared GPU nodes. Decision: local source and controller by default; remote autonomous per-job execution; optional broker later. Remote receipt/local intent separate. Alternatives: remote IDE as center, mandatory broker, cluster orchestrator. Consequences: no background scheduling/phone monitoring when controller off unless optional infrastructure; reconciliation required; simpler deployment. Acceptance: maintainer confirms topology and actual host policy during P00/P02.

## P00 复核

优先保持单写，本地断网不触发接管。可选 Broker 上线前必须通过[控制权交接](../12-deployment-modes.md)的旧写者隔离验证。无法隔离的部署只读，暂停自动接管。
