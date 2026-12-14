# Security, permissions and privacy

Status: proposed. Threat model: shared GPU server, intermittent network, potentially hostile log content, accidental credential inclusion, same-UID peers, compromised remote host, bot abuse. Not a sandbox for hostile training code. Ordinary user rights only.

| Risk | Required behavior |
|---|---|
| SSH MITM | Existing known_hosts; strict verification; operator handles key rotation out of band; no auto-trust. |
| Credential leakage | No API keys, auth.json, .env, SSH private keys, agent forwarding, inherited local env wholesale, proxy/bot tokens on worker; explicit allowlist. Scan staged payload and logs; cannot guarantee detection of all secrets. |
| Same UID | Explicitly report as no isolation; recommend individual accounts; never assume directory mode protects against same UID/admin. |
| Command injection | Fixed remote helper command, typed JSON/argv payload, avoid shell=True, test metacharacters, newline, Unicode, quoting; remote env overrides allowlisted. |
| Path escape | Validate canonical relative paths, resolved roots, symlink/hardlink policy, archive traversal, case collisions; avoid follow links; atomic staging. |
| Wrong process | Verify owner/boot/start identity and supervisor token; no process kill by name or stale PID; no other-user action. |
| Data exposure | Explicit artifact allowlist; no default model/dataset upload; log redaction best effort; third-party notices opt-in with minimal summary. |
| MCP/log injection | Treat remote output as untrusted; no arbitrary shell MCP/Bot; user confirmation for sensitive actions; cap output. |
| Bot abuse | Sender allowlist, authenticated events, replay protection, scoped job commands, confirmation for cancel/resume; no credentials on shared workers. |
| Unbounded compute | Explicit host authorization, resource request, retry cap, safe dry-run, no GPU reservation promises without cooperative scheduler. |
| Cleanup | Own verified managed objects only; preview + approval; never delete dataset/model caches by default. |

## Permissions / background lifecycle
Only authorized SSH user, writable storage, existing GPU device access, approved process persistence. No sudo/driver install/admin firewall changes. `systemd --user` or linger only if policy allows; do not enable without consent. No bypass of logind, quota or scheduler policies. First real test uses harmless CPU job and explicit host/command/time limit; GPU and package downloads separately approved. Controller and worker do not require public inbound port in P01–P05.

## Local data
Private inventory, SSH config and credentials outside Git; optional OS keyring for future broker secrets. Dashboard binds loopback by default; remote access needs separate ADR, authenticated access and TLS/tunnel policy. Audit records identify actor, operation, IDs, outcome, timestamp without raw secrets; local logs may include research data; backup/retention opt-in. Never publish research code/logs without explicit authorization.

## Incident handling
On secret detection abort staging, identify affected file without exposing value, advise operator rotate if exposure occurred. On host mismatch or unknown task state stop mutations and reconcile. On policy denial explain rather than work around. Document vulnerabilities privately until disclosure policy approved.
