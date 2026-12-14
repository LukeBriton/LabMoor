# ADR-0001: Local-first topology
Status: proposed

Context: unreliable network, local Codex credentials, ordinary-user shared GPU nodes. Decision: local source and controller by default; remote autonomous per-job execution; optional broker later. Remote receipt/local intent separate. Alternatives: remote IDE as center, mandatory broker, cluster orchestrator. Consequences: no background scheduling/phone monitoring when controller off unless optional infrastructure; reconciliation required; simpler deployment. Acceptance: maintainer confirms topology and actual host policy during P00/P02.
