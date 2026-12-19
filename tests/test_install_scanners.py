import re
import unittest
from pathlib import Path

AGENT = Path(__file__).resolve().parent.parent / "templates/agent-env/scripts/agent"


class InstallScannersTests(unittest.TestCase):
    def test_every_python_package_is_pinned_by_hash(self):
        entries = re.split(r"\n(?=\S)", (AGENT / "scanner-pins.lock").read_text().strip())
        self.assertGreater(len(entries), 10)
        for entry in entries:
            with self.subTest(entry=entry.split()[0]):
                self.assertRegex(entry.split()[0], r"^[A-Za-z0-9._-]+==\S+$")
                self.assertIn("--hash=sha256:", entry)

    def test_installer_refuses_unhashed_or_source_installs(self):
        script = (AGENT / "install-scanners.sh").read_text()
        self.assertIn("--require-hashes --no-deps --only-binary :all: -r \"$here/scanner-pins.lock\"", script)
        self.assertIn("sha256sum -c", script)
        lock = (AGENT / "scanner-pins.lock").read_text()
        version = re.search(r'SEMGREP_VERSION="([^"]+)"', script)[1]
        self.assertIn(f"semgrep=={version} ", lock)

    def test_scanners_install_outside_the_repo(self):
        script = (AGENT / "install-scanners.sh").read_text()
        self.assertIn("agent-kit-tools", script)
        self.assertIn("AGENT_TOOLS_DIR must be outside the repo", script)


class SecurityJobTests(unittest.TestCase):
    def test_trusted_job_keeps_no_token_and_installs_for_the_pr(self):
        job = (AGENT.parent.parent / ".github/workflows/agent-security.yml").read_text()
        self.assertIn("persist-credentials: false", job)
        self.assertIn("AGENT_SCAN_DIR: ${{ github.workspace }}/pr", job)
        self.assertIn('scan_dir="${AGENT_SCAN_DIR:-$root}"', (AGENT / "install-scanners.sh").read_text())


if __name__ == "__main__":
    unittest.main()
