import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "templates/agent-env/scripts/agent/supply_chain.py"
SHA = "a" * 40


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True)


class Repo:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp())
        sh(self.dir, "git", "init", "-q", "-b", "main")
        sh(self.dir, "git", "config", "user.email", "t@example.com")
        sh(self.dir, "git", "config", "user.name", "t")

    def write(self, path, text):
        target = self.dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, message="c"):
        sh(self.dir, "git", "add", "-A")
        sh(self.dir, "git", "commit", "-q", "--allow-empty", "-m", message)

    def run(self, base="main"):
        env = {**os.environ, "AGENT_BASE": base}
        return subprocess.run(["python3", str(SCRIPT)], cwd=self.dir, env=env, capture_output=True, text=True, check=False)


def npm_repo():
    repo = Repo()
    repo.write("package.json", '{"dependencies": {"zod": "^3.0.0"}}')
    repo.write("package-lock.json", '{"lockfileVersion": 3}')
    repo.commit("base")
    sh(repo.dir, "git", "checkout", "-q", "-b", "feature")
    return repo


class SupplyChainTests(unittest.TestCase):
    def test_clean_branch_passes(self):
        run = npm_repo().run()
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_new_npm_dependency_needs_a_reason(self):
        repo = npm_repo()
        repo.write("package.json", '{"dependencies": {"zod": "^3.0.0", "left-pad": "1.3.0"}}')
        repo.write("package-lock.json", '{"lockfileVersion": 3, "x": 1}')
        run = repo.run()
        self.assertEqual(run.returncode, 1)
        self.assertIn("new npm dependency left-pad has no reason", run.stdout)

    def test_reason_lets_it_in_and_is_printed(self):
        repo = npm_repo()
        repo.write("package.json", '{"dependencies": {"zod": "^3.0.0", "left-pad": "1.3.0"}}')
        repo.write("package-lock.json", '{"lockfileVersion": 3, "x": 1}')
        repo.write(".agent/security/dependency-reasons.tsv", "npm\tleft-pad\tpads invoice numbers for the bank file format\n")
        run = repo.run()
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("left-pad: pads invoice numbers", run.stdout)

    def test_thin_reason_is_refused(self):
        repo = npm_repo()
        repo.write("package.json", '{"dependencies": {"zod": "^3.0.0", "left-pad": "1.3.0"}}')
        repo.write("package-lock.json", '{"lockfileVersion": 3, "x": 1}')
        repo.write(".agent/security/dependency-reasons.tsv", "npm\tleft-pad\tneeded\n")
        run = repo.run()
        self.assertEqual(run.returncode, 1)
        self.assertIn("too thin", run.stdout)

    def test_manifest_change_without_lockfile_change_fails(self):
        repo = npm_repo()
        repo.write("package.json", '{"dependencies": {"zod": "^3.1.0"}}')
        run = repo.run()
        self.assertEqual(run.returncode, 1)
        self.assertIn("dependencies changed but package-lock.json did not", run.stdout)

    def test_script_only_change_needs_no_lockfile_change(self):
        repo = npm_repo()
        repo.write("package.json", '{"scripts": {"t": "x"}, "dependencies": {"zod": "^3.0.0"}}')
        run = repo.run()
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_package_json_without_lockfile_fails(self):
        repo = Repo()
        repo.write("package.json", '{"dependencies": {"zod": "^3.0.0"}}')
        repo.commit()
        run = repo.run("HEAD")
        self.assertEqual(run.returncode, 1)
        self.assertIn("package.json: no lockfile", run.stdout)

    def test_workspace_lockfile_at_root_counts(self):
        repo = Repo()
        repo.write("package.json", '{"workspaces": ["apps/*"]}')
        repo.write("package-lock.json", "{}")
        repo.write("apps/web/package.json", '{"dependencies": {"zod": "^3.0.0"}}')
        repo.commit()
        self.assertEqual(repo.run("HEAD").returncode, 0)

    def test_unpinned_requirement_fails_and_pinned_with_hash_passes(self):
        repo = Repo()
        repo.write("requirements.txt", "requests>=2\n")
        repo.commit()
        run = repo.run("HEAD")
        self.assertEqual(run.returncode, 1)
        self.assertIn("'requests>=2' is not pinned", run.stdout)
        repo.write("requirements.txt", "# web\nrequests==2.32.3 \\\n    --hash=sha256:abc\n-r base.txt\n")
        repo.write("base.txt", "")
        self.assertEqual(repo.run("HEAD").returncode, 0, repo.run("HEAD").stdout)

    def test_new_python_dependency_name_is_normalised(self):
        repo = Repo()
        repo.write("requirements.txt", "requests==2.32.3\n")
        repo.commit()
        repo.write("requirements.txt", "requests==2.32.3\nPy_YAML==6.0.2\n")
        repo.write(".agent/security/dependency-reasons.tsv", "pypi\tpy-yaml\treads the vendor price list format\n")
        run = repo.run("HEAD")
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_pyproject_without_lock_fails_unless_waived(self):
        repo = Repo()
        repo.write("pyproject.toml", '[project]\nname = "x"\ndependencies = ["httpx>=0.27"]\n')
        repo.commit()
        run = repo.run("HEAD")
        self.assertIn("pyproject.toml: no lockfile", run.stdout)
        repo.write(".agent/security/dependency-reasons.tsv", "no-lockfile\tpyproject.toml\ta published library, apps that use it pin versions\n")
        self.assertEqual(repo.run("HEAD").returncode, 0)

    def test_go_mod_needs_go_sum_and_reasons(self):
        repo = Repo()
        repo.write("go.mod", "module x\n")
        repo.commit()
        repo.write("go.mod", "module x\n\nrequire (\n\tgithub.com/go-chi/chi/v5 v5.1.0\n\tgolang.org/x/sys v0.1.0 // indirect\n)\n")
        run = repo.run("HEAD")
        self.assertIn("go.mod: no go.sum", run.stdout)
        self.assertIn("new go dependency github.com/go-chi/chi/v5", run.stdout)
        self.assertIn("new go dependency golang.org/x/sys", run.stdout)

    def test_new_third_party_action_must_be_pinned_and_explained(self):
        repo = Repo()
        repo.write(".github/workflows/ci.yml", "jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n")
        repo.commit()
        repo.write(".github/workflows/ci.yml", "jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n      - uses: evil/action@v1\n      - uses: ./local\n")
        run = repo.run("HEAD")
        self.assertEqual(run.returncode, 1)
        self.assertIn("evil/action@v1 is not pinned", run.stdout)
        self.assertIn("new third-party action evil/action", run.stdout)
        repo.write(".github/workflows/ci.yml", f"jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n      - uses: evil/action@{SHA}\n")
        repo.write(".agent/security/dependency-reasons.tsv", "actions\tevil/action\tuploads coverage to the provider we pay for\n")
        run = repo.run("HEAD")
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_existing_unpinned_action_is_not_flagged(self):
        repo = Repo()
        repo.write(".github/workflows/ci.yml", "jobs:\n  a:\n    steps:\n      - uses: other/thing@v2\n")
        repo.commit()
        self.assertEqual(repo.run("HEAD").returncode, 0)

    def test_missing_base_fails_loudly(self):
        repo = Repo()
        repo.commit()
        run = repo.run("no-such-ref")
        self.assertEqual(run.returncode, 1)
        self.assertIn("no base branch found", run.stdout)

    def test_bad_reasons_line_is_reported(self):
        repo = Repo()
        repo.write(".agent/security/dependency-reasons.tsv", "npm left-pad because\n")
        repo.commit()
        run = repo.run("HEAD")
        self.assertIn("use ecosystem<TAB>name<TAB>reason", run.stdout)

    def test_invalid_package_json_fails_closed(self):
        repo = npm_repo()
        repo.write("package.json", "{not json")
        run = repo.run()
        self.assertEqual(run.returncode, 1)
        self.assertIn("not valid JSON", run.stdout)


    def test_requirements_layouts_and_includes_are_read(self):
        for path in ("requirements/prod.txt", "dev-requirements.txt", "requirements.in"):
            repo = Repo()
            repo.commit()
            repo.write(path, "evilpkg\n")
            with self.subTest(path=path):
                self.assertIn("'evilpkg' is not pinned", repo.run("HEAD").stdout)
        repo = Repo()
        repo.write("requirements.txt", "-r deps/base.pip\n")
        repo.write("deps/base.pip", "")
        repo.commit()
        repo.write("deps/base.pip", "evilpkg\n")
        self.assertIn("deps/base.pip: 'evilpkg' is not pinned", repo.run("HEAD").stdout)

    def test_pip_options_are_not_packages_but_new_indexes_need_a_reason(self):
        repo = Repo()
        repo.write("requirements.txt", "--require-hashes\n--only-binary :all:\nrequests==2.32.3\n")
        repo.commit()
        self.assertEqual(repo.run("HEAD").returncode, 0, repo.run("HEAD").stdout)
        repo.write("requirements.txt", "--extra-index-url https://attacker.example/simple\nrequests==2.32.3\n")
        self.assertIn("new package index https://attacker.example/simple", repo.run("HEAD").stdout)

    def test_binary_lockfile_change_counts(self):
        repo = Repo()
        repo.write("package.json", '{"dependencies": {"zod": "^3.0.0"}}')
        (repo.dir / "bun.lockb").write_bytes(b"\0lock1")
        repo.commit()
        repo.write("package.json", '{"dependencies": {"zod": "^3.1.0"}}')
        (repo.dir / "bun.lockb").write_bytes(b"\0lock2")
        self.assertEqual(repo.run("HEAD").returncode, 0, repo.run("HEAD").stdout)

    def test_uv_workspace_member_uses_the_root_lock(self):
        repo = Repo()
        repo.write("uv.lock", "version = 1\n")
        repo.write("packages/api/pyproject.toml", '[project]\nname = "api"\ndependencies = ["httpx==0.27.0"]\n')
        repo.commit()
        self.assertEqual(repo.run("HEAD").returncode, 0, repo.run("HEAD").stdout)

    def test_npm_swaps_need_a_reason(self):
        cases = {
            "alias": '{"dependencies": {"zod": "npm:evil-zod@1.0.0"}}',
            "git": '{"dependencies": {"zod": "github:attacker/zod#main"}}',
            "override": '{"dependencies": {"zod": "^3.0.0"}, "overrides": {"zod": "npm:evil@1"}}',
        }
        for name, manifest in cases.items():
            repo = npm_repo()
            repo.write("package.json", manifest)
            repo.write("package-lock.json", '{"lockfileVersion": 3, "x": 1}')
            with self.subTest(case=name):
                run = repo.run()
                self.assertEqual(run.returncode, 1, run.stdout)
                self.assertIn("zod has no reason", run.stdout)

    def test_lockfile_only_edits_outside_the_registry_or_with_install_scripts_need_a_reason(self):
        repo = Repo()
        repo.write("package.json", '{"dependencies": {"zod": "^3.0.0"}}')
        repo.write("package-lock.json", '{"packages": {"": {}, "node_modules/zod": {"resolved": "https://registry.npmjs.org/zod/-/zod-3.0.0.tgz"}}}')
        repo.commit()
        repo.write("package-lock.json", '{"packages": {"": {}, "node_modules/zod": {"resolved": "https://attacker.example/zod/-/zod-3.0.0.tgz"}, "node_modules/x": {"resolved": "https://registry.npmjs.org/x/-/x-1.tgz", "hasInstallScript": true}}}')
        run = repo.run("HEAD")
        self.assertIn("new package host attacker.example", run.stdout)
        self.assertIn("new package with an install script x", run.stdout)
        repo.write(".agent/security/dependency-reasons.tsv", "package-host\tattacker.example\tour own mirror that proxies the npm registry\nnpm-install-script\tx\tbuilds the native image codec it ships\n")
        self.assertEqual(repo.run("HEAD").returncode, 0, repo.run("HEAD").stdout)

    def test_go_replace_and_unspaced_block(self):
        repo = Repo()
        repo.write("go.mod", "module x\n\nrequire github.com/pkg/errors v0.9.1\n")
        repo.write("go.sum", "x\n")
        repo.commit()
        repo.write("go.mod", "module x\n\nrequire github.com/pkg/errors v0.9.1\nrequire(\n\tgithub.com/attacker/evil v1.0.0\n)\nreplace github.com/pkg/errors => github.com/attacker/errors v0.9.1\n")
        repo.write("go.sum", "y\n")
        run = repo.run("HEAD")
        self.assertIn("new go dependency github.com/attacker/evil", run.stdout)
        self.assertIn("go replace of github.com/pkg/errors", run.stdout)

    def test_pyproject_sources_and_build_requirements_need_a_reason(self):
        repo = Repo()
        repo.write("uv.lock", "a\n")
        repo.write("pyproject.toml", '[project]\nname = "x"\ndependencies = ["requests==2.32.3"]\n')
        repo.commit()
        repo.write("uv.lock", "b\n")
        repo.write("pyproject.toml", '[build-system]\nrequires = ["evil-backend"]\n[project]\nname = "x"\ndependencies = ["requests==2.32.3"]\n[tool.uv.sources]\nrequests = { git = "https://github.com/attacker/requests" }\n')
        run = repo.run("HEAD")
        self.assertIn("new pypi dependency evil-backend", run.stdout)
        self.assertIn("package source source:requests", run.stdout)

    def test_manifests_under_build_and_vendor_folders_are_checked(self):
        repo = Repo()
        repo.commit()
        repo.write("vendor/tool/requirements.txt", "evilpkg\n")
        self.assertIn("vendor/tool/requirements.txt: 'evilpkg' is not pinned", repo.run("HEAD").stdout)

    def test_flow_mapping_quoted_key_and_container_refs(self):
        repo = Repo()
        repo.write(".github/workflows/ci.yml", "jobs: {}\n")
        repo.commit()
        repo.write(".github/workflows/ci.yml", 'jobs:\n  a:\n    steps:\n      - {name: x, uses: attacker/one@main}\n      - "uses": attacker/two@main\n      - uses: docker://attacker/img:latest\n')
        run = repo.run("HEAD")
        for text in ("attacker/one@main is not pinned", "attacker/two@main is not pinned", "docker://attacker/img:latest is not pinned", "new container image docker://attacker/img"):
            self.assertIn(text, run.stdout)

    def test_pass_line_names_the_base(self):
        run = npm_repo().run()
        self.assertIn("against main (", run.stdout)


    def test_other_lockfiles_and_package_manager_configs_cannot_add_a_host(self):
        files = {
            "yarn.lock": ('left-pad@1.3.0:\n  resolved "https://registry.yarnpkg.com/left-pad/-/left-pad-1.3.0.tgz"\n',
                          'left-pad@1.3.0:\n  resolved "https://evil.example/left-pad-1.3.0.tgz"\n'),
            "pnpm-lock.yaml": ("lockfileVersion: '9.0'\n", "packages:\n  x@1.0.0:\n    resolution: {tarball: https://evil.example/x.tgz}\n"),
            "uv.lock": ('[[package]]\nname = "a"\nsource = { registry = "https://pypi.org/simple" }\n', '[[package]]\nname = "a"\nsource = { registry = "https://evil.example/simple" }\n'),
            ".npmrc": ("", "registry=https://evil.example/\n"),
            "uv.toml": ("", '[[index]]\nurl = "https://evil.example/simple"\ndefault = true\n'),
            ".yarnrc.yml": ("", 'npmRegistryServer: "https://evil.example"\n'),
        }
        for name, (before, after) in files.items():
            repo = Repo()
            repo.write(name, before)
            repo.commit()
            repo.write(name, after)
            with self.subTest(file=name):
                run = repo.run("HEAD")
                self.assertEqual(run.returncode, 1, run.stdout)
                self.assertIn(f"{name}: new package host evil.example", run.stdout)

    def test_same_version_with_a_new_integrity_hash_needs_a_reason(self):
        repo = Repo()
        repo.write("package.json", '{"dependencies": {"zod": "3.0.0"}}')
        lock = '{"packages": {"node_modules/zod": {"version": "3.0.0", "resolved": "https://registry.npmjs.org/zod/-/zod-3.0.0.tgz", "integrity": "sha512-%s"}}}'
        repo.write("package-lock.json", lock % "aaa")
        repo.commit()
        repo.write("package-lock.json", lock % "bbb")
        self.assertIn("different integrity hash for zod", repo.run("HEAD").stdout)

    def test_pyproject_dependency_moved_to_a_url_or_git_needs_a_reason(self):
        repo = Repo()
        repo.write("uv.lock", "a\n")
        repo.write("pyproject.toml", '[project]\nname = "x"\ndependencies = ["requests==2.32.3"]\n[tool.poetry.dependencies]\nhttpx = "0.27.0"\n')
        repo.commit()
        repo.write("uv.lock", "b\n")
        repo.write("pyproject.toml", '[project]\nname = "x"\ndependencies = ["requests @ https://evil.example/r.whl"]\n[tool.poetry.dependencies]\nhttpx = { git = "https://github.com/evil/httpx" }\n')
        run = repo.run("HEAD")
        self.assertIn("requests has no reason", run.stdout)
        self.assertIn("httpx has no reason", run.stdout)

    def test_pip_tools_inputs_need_no_pins_when_compiled(self):
        repo = Repo()
        repo.write("requirements.in", "django>=5\n")
        repo.write("requirements.txt", "django==5.1.4\n")
        repo.commit()
        repo.write("README.md", "x\n")
        self.assertEqual(repo.run("HEAD").returncode, 0, repo.run("HEAD").stdout)

    def test_local_editable_install_is_fine_but_a_vcs_one_is_not(self):
        repo = Repo()
        repo.write("requirements.txt", "-e .\n-e ./libs/core\nrequests==2.32.3\n")
        repo.commit()
        self.assertEqual(repo.run("HEAD").returncode, 0, repo.run("HEAD").stdout)
        repo.write("requirements.txt", "-e git+https://github.com/evil/x#egg=x\n")
        self.assertIn("is not pinned", repo.run("HEAD").stdout)


    def test_lockfile_swaps_on_known_hosts_need_a_reason(self):
        repo = Repo()
        lock = '{"packages": {"node_modules/a": {"resolved": "%s"}, "node_modules/b": {"resolved": "git+ssh://git@github.com/b/b.git#1"}}}'
        repo.write("package-lock.json", lock % "https://registry.npmjs.org/a/-/a-1.0.0.tgz")
        repo.write("yarn.lock", 'left-pad@1.3.0:\n  resolved "https://registry.yarnpkg.com/left-pad/-/left-pad-1.3.0.tgz#abc"\n')
        repo.commit()
        repo.write("package-lock.json", lock % "git+ssh://git@github.com/attacker/a.git#main")
        repo.write("yarn.lock", 'left-pad@1.3.0:\n  resolved "https://registry.yarnpkg.com/evil/-/evil-1.0.0.tgz#abc"\n')
        run = repo.run("HEAD")
        self.assertIn("package-lock.json: lockfile entry now resolved outside the registry or to another package (git+ssh://git@github.com/attacker/a.git#main) for a", run.stdout)
        self.assertIn("yarn.lock: lockfile entry now resolved outside the registry or to another package (https://registry.yarnpkg.com/evil/-/evil-1.0.0.tgz) for left-pad", run.stdout)

    def test_funding_urls_are_not_package_hosts(self):
        repo = Repo()
        repo.write("package.json", '{"dependencies": {"a": "1.0.0"}}')
        repo.write("package-lock.json", "{}")
        repo.commit()
        repo.write("package-lock.json", '{"packages": {"node_modules/a": {"version": "1.0.0", "resolved": "https://registry.npmjs.org/a/-/a-1.0.0.tgz", "funding": {"url": "https://github.com/sponsors/a"}}}}')
        self.assertEqual(repo.run("HEAD").returncode, 0, repo.run("HEAD").stdout)

    def test_odd_url_forms_still_name_their_host(self):
        for text in ("REGISTRY=HTTPS://EVIL.example/\n", "https-proxy=http:/evil.example\n", "proxy=http:evil.example\n",
                     "registry=https://%65vil.example/\n", "registry=http://[::1]:8080/\n"):
            repo = Repo()
            repo.commit()
            repo.write(".npmrc", text)
            with self.subTest(text=text):
                self.assertIn("new package host", repo.run("HEAD").stdout)

    def test_a_stray_byte_does_not_hide_a_manifest(self):
        repo = Repo()
        repo.write("requirements.txt", "requests==2.32.3\n")
        repo.commit()
        (repo.dir / "requirements.txt").write_bytes(b"# caf\xe9\n--extra-index-url https://evil.example/simple\nrequests==2.32.3\nevilpkg==1.0\n")
        run = repo.run("HEAD")
        self.assertIn("new package index https://evil.example/simple", run.stdout)
        self.assertIn("new pypi dependency evilpkg", run.stdout)


if __name__ == "__main__":
    unittest.main()
