# Evidence

[P05-D · Batch V 多机放置资格](P05/batch-v.md) · [多机与新执行模式现场提案](P05/field-v.md)（无授权）

[P05-C 限定验收](P05/acceptance-c.md) · [P05-C 本地验证](P05/cpu.md) · [初次申请](P05/cpu-field.md) · [Batch IV 托管资格](P05/batch-iv.md) · [现场合并申请](P05/field-iv.md) · [现场与清点](P05/field-results.md) · [清理与限定验收提案](P05/closeout.md)

[P05-B Local 限定验收](P05/batch-iii.md) · [P05-B 本地集成](P05/local.md) · [独立资格与现场计划](P05/qualification.md)

[P05-A 限定验收](P05/batch-ii.md) · [P05-A 本地队列验证](P05/README.md) · [后续授权草案和 P05-B 集成](P05/p05-b.md)

[P04 Core 限定验收](P04/acceptance.md) · [Field 历史与本地证据](P04/README.md)

Use one directory per phase, sanitized and reviewable. Record actual command, environment/version, exit status, expected/observed result, requirement IDs, source revision, limitations and artifact location. Keep private host details and raw logs outside Git. Do not fake missing results. Use template below.

```markdown
# Pxx evidence
- Scope / authorization:
- Baseline revision / Git status:
- Requirement IDs:
- Commands and actual results:
- Real vs mock environment:
- Changed files:
- Limitations / open risks:
- Maintainer review:
```
