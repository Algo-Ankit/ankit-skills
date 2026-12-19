#!/usr/bin/env bash
# Installs the security scanners agent-check uses, at pinned versions, into
# a cache outside the repo (AGENT_TOOLS_DIR, default ~/.cache/agent-kit-tools),
# so a branch cannot ship its own scanner. The gitleaks download is checked
# against its release checksum; Semgrep, pip-audit and every package they need
# install only from scanner-pins.lock, each pinned by hash.
# CI calls this from .github/actions/agent-setup; run it once locally too.
# Regenerate the lock after a bump:
#   uv pip compile --universal --generate-hashes --python-version 3.10 --no-header --no-annotate <(printf 'semgrep==X\npip-audit==Y\n') -o scripts/agent/scanner-pins.lock
# Bump the pins on the schedule in docs/agent-env/SECURITY-SCANS.md.
set -euo pipefail

GITLEAKS_VERSION="8.28.0"
SEMGREP_VERSION="1.190.0"
PIP_AUDIT_VERSION="2.10.1"
GOVULNCHECK_VERSION="v1.1.4"

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(git rev-parse --show-toplevel)"
dest="${AGENT_TOOLS_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/agent-kit-tools}"
case "$(cd "$(dirname "$dest")" 2>/dev/null && pwd)/" in
  "$root"/*) echo "install-scanners: AGENT_TOOLS_DIR must be outside the repo" >&2; exit 1 ;;
esac
mkdir -p "$dest/bin"

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) asset="linux_x64"; sum="a65b5253807a68ac0cafa4414031fd740aeb55f54fb7e55f386acb52e6a840eb" ;;
  Linux-aarch64|Linux-arm64) asset="linux_arm64"; sum="eff65261156100e5d94a6b3dec313d532fddfe19ae1590bf7a2b4f2699128356" ;;
  Darwin-x86_64) asset="darwin_x64"; sum="edf5a507008b0d2ef4959575772772770586409c1f6f74dabf19cbe7ec341ced" ;;
  Darwin-arm64) asset="darwin_arm64"; sum="d942f3ad147250c9edbaab3fed9e482f98d3b59ba10ae97b8d75647e3ade492c" ;;
  *) echo "install-scanners: no pinned gitleaks for $(uname -s)-$(uname -m); install gitleaks $GITLEAKS_VERSION yourself" >&2; exit 1 ;;
esac

version_of() { "$@" 2>/dev/null || true; }

if [ "$(version_of "$dest/bin/gitleaks" version)" != "$GITLEAKS_VERSION" ]; then
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  tarball="gitleaks_${GITLEAKS_VERSION}_${asset}.tar.gz"
  curl -sSfL -o "$tmp/$tarball" "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/${tarball}"
  echo "$sum  $tmp/$tarball" | sha256sum -c --quiet - 2>/dev/null || echo "$sum  $tmp/$tarball" | shasum -a 256 -c --quiet -
  tar -xzf "$tmp/$tarball" -C "$tmp" gitleaks
  install -m 0755 "$tmp/gitleaks" "$dest/bin/gitleaks"
fi

if [ "$(version_of "$dest/venv/bin/semgrep" --version)" != "$SEMGREP_VERSION" ] \
    || [ "$(version_of "$dest/venv/bin/pip-audit" --version)" != "pip-audit $PIP_AUDIT_VERSION" ]; then
  python3 -m venv --clear "$dest/venv"
  "$dest/venv/bin/python" -m pip install --quiet --disable-pip-version-check \
    --require-hashes --no-deps --only-binary :all: -r "$here/scanner-pins.lock"
fi

scan_dir="${AGENT_SCAN_DIR:-$root}"
if [ -n "$(git -C "$scan_dir" ls-files -- go.mod '*/go.mod')" ]; then
  if command -v go >/dev/null 2>&1; then
    GOBIN="$dest/bin" go install "golang.org/x/vuln/cmd/govulncheck@$GOVULNCHECK_VERSION"
  else
    echo "install-scanners: go.mod found but Go is not installed, so govulncheck was not installed" >&2
  fi
fi

echo "install-scanners: gitleaks $GITLEAKS_VERSION, semgrep $SEMGREP_VERSION, pip-audit $PIP_AUDIT_VERSION in $dest"
