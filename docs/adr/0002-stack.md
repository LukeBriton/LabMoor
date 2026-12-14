# ADR-0002: Initial stack and packaging
Status: proposed

Decision: Python >=3.11 local, stdlib argparse/tomllib scaffold, setuptools build backend, pytest/Ruff/mypy dev tooling, SQLite proposed at P02. Native Windows/Linux; OpenSSH CLI candidate. Defer FastAPI/React/TypeScript/Vite, MCP SDK, Typer and frontend dependencies until required. Remote runtime baseline determined by P00/P01; no dependency on local Python version remotely. Alternatives: Rust/Go self-contained runner (revisit if deployment constraints), all-Python daemon, immediate frontend. Consequences: small initial dependency footprint; no remote guarantees. Before P01 accept stack, dependency ranges and supported matrix; lock reproducible dev/release environments when chosen. No package publishing yet.
