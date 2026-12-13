#!/usr/bin/env bash
set -euo pipefail

# Installs all skills from this repository into Antigravity's global skills directory
# (~/.gemini/config/skills) or into a target project's .agents/skills directory.
# Usage:
#   ./install.sh
#   ./install.sh /path/to/my-project

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ROOTS=("${REPO_ROOT}/skills" "${REPO_ROOT}/plugins/ideation/skills")

if [ "${1:-}" != "" ]; then
  TARGET_DIR="${1}/.agents/skills"
else
  TARGET_DIR="${HOME}/.gemini/config/skills"
fi

mkdir -p "${TARGET_DIR}"

count=0
for skill_dir in "${SKILL_ROOTS[0]}"/*/ "${SKILL_ROOTS[1]}"/*/; do
  skill_name="$(basename "${skill_dir}")"
  rm -rf "${TARGET_DIR}/${skill_name}"
  cp -R "${skill_dir}" "${TARGET_DIR}/${skill_name}"
  echo "[OK] Installed skill '${skill_name}' -> ${TARGET_DIR}/${skill_name}"
  count=$((count + 1))
done

echo ""
echo "Done! All ${count} skills installed cleanly."
