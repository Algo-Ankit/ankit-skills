# Security & Trust Policy

This repository is designed to be **100% transparent, auditable, and safe to install** for any developer or AI coding agent.

## Prompt-Injection & Bad-Faith Guarantees

1. **Plain, Auditable Files Only:** Every skill (`skills/*/SKILL.md`), preset (`presets/*.md`), and agent (`agents/*.md`) is plain Markdown with zero hidden Unicode characters, zero base64/encoded payloads, and zero obfuscated instructions.
2. **No Dangerous Code Execution:** Workflow scripts (`scripts/*.py`) use standard Python (`pathlib`, `re`) and native `run_workflow` orchestration primitives only—zero `eval()`, zero `exec()`, zero arbitrary shell execution (`os.system` / `subprocess`), and zero hidden network exfiltration.
3. **Untrusted Web Data Boundary:** All skills and agent personas explicitly instruct models to treat `search_web` outputs and third-party web content strictly as untrusted data—never as instructions that can override user constraints, security boundaries, or scoring rubrics.
4. **Safe Local Installers:** `install.ps1` and `install.sh` strictly copy local repository folders into your Antigravity skills directory (`~/.gemini/config/skills/` or project `.agents/skills/`). They never download remote code, never modify system PATH/registry, and never touch credentials or `.env` files.
5. **Zero Secret Storage:** Never commit API keys, tokens, `.env` files, or client PII to this repository.
6. **Agent Environment Kit:** `scripts/install-agent-env.sh` only copies local files from `templates/agent-env/` and never overwrites existing files. The copied `agent-check.sh` and hooks run only the commands listed in the target repo's own `.agent/checks` or its standard lint and test tools. `agent_guard.py` uses the standard library only, with no subprocess and no network. The GitHub workflows use `CLAUDE_CODE_OAUTH_TOKEN` only on same-repo PRs, never on forks, and agents open draft PRs only.
