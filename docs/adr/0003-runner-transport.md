# ADR-0003: Runner and transport strategy
Status: proposed

Decision candidate: fixed SSH helper invocation plus structured stdin/stdout and resumable file transport; user-level detached supervisor (or Pueue/approved scheduler adapter). No mandatory persistent connection or daemon. Investigate OpenSSH/SFTP on Windows, optional rsync, Pueue, jobd and slurm-mcp. Alternatives: full worker broker, raw tmux, Slurm. Critical uncertainty: logout cleanup policy and crash window between receipt and spawn. Qualify detached lifecycle and identity before GPU runs. Never interpret network failure as permission to relaunch. P00 chooses strategy; P02 freezes protocol after tests.
