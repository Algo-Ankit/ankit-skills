"""The builtin mutation runner: each mutant runs the tests in a throwaway copy of the repo.

run_builtin() copies the repo once per job, checks the tests pass with no mutant, then
plants one mutant at a time, runs its test command and restores the file. A mutant whose
tests fail or hang is killed. The real working tree is never written.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

import mutants
from strength_profile import Config, ProfileError, matches

KILLED, SURVIVED, NOT_RUN = "killed", "survived", "not run"
MIN_MUTANT_SECONDS = 2
SHARE_NAME = re.compile(r"[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*")


@dataclass(frozen=True)
class Result:
    mutant: mutants.Mutant
    invariant: bool
    status: str


def git(*args: str, root: Path) -> str:
    return subprocess.run(["git", "--literal-pathspecs", "-c", "core.quotePath=false", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout


def run_shell(command: str | list[str], cwd: Path, timeout: float) -> tuple[int | None, str]:
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(command, shell=isinstance(command, str), cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True,
                                env={**os.environ, "AGENT_MUTATION": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        try:
            code = proc.wait(timeout=max(timeout, 0.1))
        except subprocess.TimeoutExpired:
            code = None
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        out.seek(0)
        return code, out.read()[-4000:].decode("utf-8", "replace")


@contextmanager
def workspace(root: Path, share):
    with tempfile.TemporaryDirectory(prefix="agent-mutation-") as tmp:
        ws = Path(tmp)
        for rel in filter(None, git("ls-files", "-z", "-co", "--exclude-standard", root=root).split("\0")):
            src = root / rel
            if src.is_symlink() or src.is_file():
                (ws / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, ws / rel, follow_symlinks=False)
        for rel in share:
            if SHARE_NAME.fullmatch(rel) and ".." not in rel.split("/") and (root / rel).exists() and not (ws / rel).exists():
                (ws / rel).parent.mkdir(parents=True, exist_ok=True)
                os.symlink((root / rel).resolve(), ws / rel)
        yield ws


def write_stamped(target: Path, text: str, stamp: float) -> float:
    target.write_bytes(text.encode("utf-8"))
    os.utime(target, (stamp, stamp))
    return stamp + 2


def command_for(cfg: Config, path: str) -> str:
    for glob, command in cfg.test_for:
        if matches(path, (glob,)):
            return command
    return cfg.test_command


def canary(command: str, ws: Path, paths: list, texts: dict, limit: float, left) -> None:
    stamp = time.time()
    for path in paths:
        if left() < limit:
            raise ProfileError(f"time-budget ran out while checking that the tests ignore a blank line ({command}): raise time-budget")
        stamp = write_stamped(ws / path, texts[path] + "\n", stamp)
        try:
            code, tail = run_shell(command, ws, limit)
        finally:
            stamp = write_stamped(ws / path, texts[path], stamp)
        if code != 0:
            raise ProfileError(f"tests fail when only a blank line is added to {path}, so they check the source text, "
                               f"not behaviour, and mutation results would mean nothing ({command}):\n{tail[-800:]}")


def run_builtin(cfg: Config, chosen: list, texts: dict, root: Path, now=time.monotonic) -> list:
    if not chosen:
        return []
    deadline = now() + cfg.time_budget
    jobs = max(1, min(cfg.jobs, len(chosen)))
    with ExitStack() as stack:
        spaces = [stack.enter_context(workspace(root, cfg.share)) for _ in range(jobs)]
        limits = {}
        for command in sorted({command_for(cfg, m.path) for m in chosen}):
            start = now()
            code, tail = run_shell(command, spaces[0], max(deadline - now(), 0))
            if code != 0:
                raise ProfileError(f"tests fail with no mutant planted, in a clean copy of the repo ({command}):\n{tail[-1500:]}")
            limits[command] = max(MIN_MUTANT_SECONDS, 4 * (now() - start))
            canary(command, spaces[0], sorted({m.path for m in chosen if command_for(cfg, m.path) == command}), texts,
                   limits[command], lambda: deadline - now())

        def run_chunk(ws: Path, chunk: list) -> list:
            out, stamp = [], time.time()
            for index, m in chunk:
                command, invariant = command_for(cfg, m.path), matches(m.path, cfg.invariant)
                if deadline - now() < limits[command]:
                    out.append((index, Result(m, invariant, NOT_RUN)))
                    continue
                target = ws / m.path
                stamp = write_stamped(target, m.apply(texts[m.path]), stamp)
                try:
                    code, _ = run_shell(command, ws, limits[command])
                finally:
                    stamp = write_stamped(target, texts[m.path], stamp)
                out.append((index, Result(m, invariant, SURVIVED if code == 0 else KILLED)))
            return out

        numbered = list(enumerate(chosen))
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            done = pool.map(run_chunk, spaces, [numbered[i::jobs] for i in range(jobs)])
            return [result for _, result in sorted((pair for chunk in done for pair in chunk), key=lambda pair: pair[0])]
