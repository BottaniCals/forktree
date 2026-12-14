"""forktree.git — sole boundary to the ``git`` and ``du`` executables.

Wraps ``subprocess.run`` with argv lists (no shell) so branch/path values cannot
inject commands. All other modules go through this single mockable seam
(REQ-4, REQ-28; SPEC §6 Security).
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence

from forktree.errors import GitError


__all__ = [
    "GitResult",
    "run_tool",
    "run_git",
    "git_version",
    "is_git_repo",
    "rev_parse",
    "rev_parse_verify",
    "status_porcelain",
    "status_porcelain_excluding",
    "repo_toplevel",
    "exclude_file_path",
    "last_commit_epoch",
    "default_branch",
    "worktree_add",
    "worktree_remove",
    "worktree_prune",
    "did_worktree_add_fail_busy",
    "branch_exists",
    "branch_delete",
    "is_branch_merged",
    "has_unpushed_commits",
    "worktree_list_porcelain",
    "count_objects_verbose",
    "du_bytes",
]


@dataclass(frozen=True, slots=True)
class GitResult:
    """Captured result of one subprocess invocation."""
    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


def _trim(text: str, *, max_lines: int = 3) -> str:
    """Tail a stderr text to a short single-line-ish string."""
    if not text:
        return ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    tail = lines[-max_lines:] if lines else []
    return " | ".join(tail)


def run_tool(
    argv: list[str],
    *,
    cwd: Optional[Path] = None,
    timeout: float = 30.0,
    check: bool = True,
    subcommand: str = "?",
    input: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> GitResult:
    """Run an external command (argv list, no shell). On nonzero return + check=True, raise GitError."""
    try:
        proc = subprocess.run(
            list(argv),
            cwd=str(cwd) if cwd is not None else None,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            input=input,
            env=dict(env) if env is not None else None,
        )
    except subprocess.TimeoutExpired as e:
        raise GitError(
            subcommand=subcommand,
            reason=f"timeout after {timeout}s: {' '.join(argv)}",
            argv=tuple(argv),
            stderr_tail="",
        ) from e
    res = GitResult(
        argv=tuple(argv),
        returncode=proc.returncode,
        stdout=proc.stdout or "",
        stderr=proc.stderr or "",
    )
    if check and proc.returncode != 0:
        raise GitError(
            subcommand=subcommand,
            reason=_trim(res.stderr) or f"exit {proc.returncode}",
            argv=res.argv,
            stderr_tail=_trim(res.stderr),
        )
    return res


def run_git(
    project_path: Optional[Path],
    *args: str,
    check: bool = True,
    timeout: float = 30.0,
    subcommand: str = "?",
    input: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> GitResult:
    """Build `git -C <project_path> <args>` and run it."""
    argv = ["git"]
    if project_path is not None:
        argv.extend(["-C", str(project_path)])
    argv.extend(args)
    return run_tool(
        argv, timeout=timeout, check=check, subcommand=subcommand, input=input, env=env,
    )


def git_version() -> str:
    """Return `git --version` output (trimmed)."""
    res = run_tool(["git", "--version"], check=True, subcommand="doctor")
    return (res.stdout or "").strip() or (res.stderr or "").strip()


def is_git_repo(project_path: Path) -> bool:
    """True iff `git -C <p> rev-parse --git-dir` exits 0."""
    try:
        run_git(project_path, "rev-parse", "--git-dir", check=True, subcommand="doctor")
        return True
    except GitError:
        return False


def rev_parse(project_path: Path, rev: str) -> Optional[str]:
    """Resolve rev to a SHA. None if not resolvable."""
    try:
        res = run_git(project_path, "rev-parse", rev, check=True, subcommand="create")
    except GitError:
        return None
    out = (res.stdout or "").strip()
    return out or None


def rev_parse_verify(project_path: Path, rev: str) -> Optional[str]:
    """Resolve rev^{commit} to a SHA. None if not resolvable."""
    try:
        res = run_git(project_path, "rev-parse", f"{rev}^{{commit}}", check=True, subcommand="create")
    except GitError:
        return None
    out = (res.stdout or "").strip()
    return out or None


def status_porcelain(project_path: Path) -> str:
    """Return stdout of `git status --porcelain`. Empty string means clean."""
    res = run_git(project_path, "status", "--porcelain", check=True, subcommand="create")
    return res.stdout or ""


def status_porcelain_excluding(project_path: Path, excludes: Sequence[str]) -> str:
    """Return stdout of `git status --porcelain` with exclude pathspecs applied.

    ``excludes`` holds ``:(exclude)…`` pathspecs. An exclude-only pathspec
    keeps the whole-repository scope of the plain status call, and
    ``--untracked-files=all`` makes git list untracked paths individually so
    that a nested worktrees root is excluded precisely. An empty ``excludes``
    list degrades to the plain ``git status --porcelain`` invocation.
    """
    specs = list(excludes)
    if not specs:
        return status_porcelain(project_path)
    res = run_git(
        project_path, "status", "--porcelain", "--untracked-files=all", *specs,
        check=True, subcommand="create",
    )
    return res.stdout or ""


def repo_toplevel(project_path: Path) -> Optional[Path]:
    """Absolute path of the worktree top level. None when it cannot be resolved."""
    try:
        res = run_git(
            project_path, "rev-parse", "--show-toplevel", check=False, subcommand="create",
        )
    except GitError:
        return None
    if res.returncode != 0:
        return None
    out = (res.stdout or "").strip()
    if not out:
        return None
    return Path(out)


def exclude_file_path(project_path: Path) -> Optional[Path]:
    """Path of the repository-local ``.git/info/exclude``. None when unresolvable.

    ``git rev-parse --git-path`` prints a path relative to the current
    working directory (``.git/info/exclude`` at the repo root,
    ``../.git/info/exclude`` from a subdirectory) but an absolute path from a
    linked worktree, so a relative result is resolved against
    ``project_path``.
    """
    try:
        res = run_git(
            project_path, "rev-parse", "--git-path", "info/exclude",
            check=False, subcommand="create",
        )
    except GitError:
        return None
    if res.returncode != 0:
        return None
    out = (res.stdout or "").strip()
    if not out:
        return None
    path = Path(out)
    if not path.is_absolute():
        path = project_path / path
    return Path(os.path.normpath(path))


def last_commit_epoch(project_path: Path, rev: str) -> Optional[int]:
    """Return epoch seconds of the last commit on rev. None if no commits."""
    try:
        res = run_git(project_path, "log", "-1", "--format=%ct", rev, check=True, subcommand="list")
    except GitError:
        return None
    out = (res.stdout or "").strip()
    if not out.isdigit():
        return None
    return int(out)


_REMOTE_HEAD_TIMEOUT = 10.0


def _parse_remote_head_symref(stdout: str) -> Optional[str]:
    """Extract the branch name from ``git ls-remote --symref <remote> HEAD``.

    The HEAD advertisement is a line of the form ``ref: refs/heads/<name>\\tHEAD``.
    Returns ``None`` when the output carries no usable HEAD symref; an empty
    advertisement means the remote is reachable but its HEAD is missing or
    dangling, which must fall through rather than resolve to an empty name.
    """
    for raw in (stdout or "").splitlines():
        fields = raw.strip().split()
        if len(fields) < 3 or fields[0] != "ref:" or fields[2] != "HEAD":
            continue
        target = fields[1]
        if target.startswith("refs/heads/"):
            name = target[len("refs/heads/"):]
            if name:
                return name
    return None


def _remote_head_branch(project_path: Path) -> Optional[str]:
    """Default branch advertised by the ``origin`` remote, or ``None``.

    A missing or unreachable remote, a probe timeout, and an empty HEAD
    advertisement all yield ``None`` so resolution can fall through to the
    cached and local sources. The probe is non-interactive and time-bounded so
    it cannot stall an unattended sweep on a private remote.
    """
    try:
        res = run_git(
            project_path, "ls-remote", "--symref", "origin", "HEAD",
            check=False,
            timeout=_REMOTE_HEAD_TIMEOUT,
            subcommand="gc",
            input="",
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except GitError:
        return None
    if res.returncode != 0:
        return None
    return _parse_remote_head_symref(res.stdout or "")


def default_branch(project_path: Path) -> str:
    """Resolve the project default branch without guessing.

    Resolution order:

    1. The branch advertised by the ``origin`` remote's HEAD.
    2. The cached ``refs/remotes/origin/HEAD`` symref, accepted only when the
       symref target actually resolves to a commit (a dangling symref reads
       back fine but is not a usable merge target).
    3. A local ``main`` branch, then a local ``master`` branch, each only when
       the ref exists.

    Raises ``GitError`` when none of those sources resolves, so callers never
    compare worktrees against a branch name git cannot resolve.
    """
    remote_name = _remote_head_branch(project_path)
    if remote_name:
        return remote_name

    try:
        res = run_git(
            project_path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD",
            check=True, subcommand="doctor",
        )
        ref = (res.stdout or "").strip()
    except GitError:
        ref = ""
    if ref.startswith("origin/"):
        cached = ref[len("origin/"):]
        if cached and rev_parse_verify(project_path, "refs/remotes/origin/HEAD") is not None:
            return cached

    for candidate in ("main", "master"):
        if branch_exists(project_path, candidate):
            return candidate

    raise GitError(
        subcommand="gc",
        reason=(
            "cannot determine default branch: no remote HEAD, no resolvable "
            "refs/remotes/origin/HEAD, and neither local 'main' nor 'master' exists"
        ),
    )


# ----- worktree/branch wrappers -----


def worktree_add(project_path: Path, path: Path, branch: str, base_sha: str) -> GitResult:
    """`git -C <project> worktree add <path> -B <branch> <base_sha>`."""
    return run_git(
        project_path, "worktree", "add", str(path), "-B", branch, base_sha,
        check=False, subcommand="create",
    )


def worktree_remove(project_path: Path, path: Path, *, force: bool = False) -> GitResult:
    """`git worktree remove [--force] <path>`."""
    argv = ["worktree", "remove"]
    if force:
        argv.append("--force")
    argv.append(str(path))
    return run_git(project_path, *argv, check=False, subcommand="remove")


def worktree_prune(project_path: Path) -> GitResult:
    """`git worktree prune`."""
    return run_git(project_path, "worktree", "prune", check=False, subcommand="create")


def did_worktree_add_fail_busy(res: GitResult) -> bool:
    """True iff a `worktree add` failed with 'worktree busy'."""
    msg = (res.stderr or "").lower()
    return "worktree busy" in msg


def branch_exists(project_path: Path, branch: str) -> bool:
    """True iff `git show-ref --verify refs/heads/<branch>` succeeds."""
    try:
        run_git(
            project_path, "show-ref", "--verify", f"refs/heads/{branch}",
            check=True, subcommand="create",
        )
        return True
    except GitError:
        return False


def branch_delete(project_path: Path, branch: str, *, force: bool = False) -> GitResult:
    """`git branch (-d|-D) <branch>`."""
    flag = "-D" if force else "-d"
    return run_git(project_path, "branch", flag, branch, check=False, subcommand="create")


def _patch_ids(patches: str) -> set[str]:
    res = run_tool(
        ["git", "patch-id", "--stable"],
        input=patches,
        check=False,
        subcommand="remove",
    )
    if res.returncode != 0:
        return set()
    return {
        fields[0]
        for line in res.stdout.splitlines()
        if (fields := line.strip().split()) and fields[0]
    }


def is_branch_merged(project_path: Path, branch: str, into: str) -> bool:
    """True iff <branch> is merged into <into> by ancestry or patch equivalence."""
    try:
        run_git(
            project_path, "merge-base", "--is-ancestor", branch, into,
            check=True, subcommand="remove",
        )
        return True
    except GitError:
        pass

    merge_count = run_git(
        project_path,
        "rev-list",
        "--count",
        "--min-parents=2",
        branch,
        f"^{into}",
        check=False,
        subcommand="remove",
    )
    if merge_count.returncode == 0 and (merge_count.stdout or "").strip() == "0":
        cherry = run_git(
            project_path, "cherry", into, branch, check=False, subcommand="remove",
        )
        if cherry.returncode == 0:
            rows = [line.strip() for line in (cherry.stdout or "").splitlines() if line.strip()]
            if rows and all(row.startswith("-") for row in rows):
                return True

    base_result = run_git(
        project_path, "merge-base", branch, into, check=False, subcommand="remove",
    )
    if base_result.returncode != 0:
        return False
    base = (base_result.stdout or "").strip()
    if not base:
        return False

    branch_diff = run_git(
        project_path, "diff", base, branch, check=False, subcommand="remove",
    )
    if branch_diff.returncode != 0:
        return False
    branch_patch_ids = _patch_ids(branch_diff.stdout or "")
    if len(branch_patch_ids) != 1:
        return False

    target_log = run_git(
        project_path,
        "log",
        "--format=commit %H",
        "--no-merges",
        "-p",
        f"{base}..{into}",
        check=False,
        subcommand="remove",
    )
    if target_log.returncode != 0:
        return False
    target_patch_ids = _patch_ids(target_log.stdout or "")
    return bool(branch_patch_ids & target_patch_ids)


def has_unpushed_commits(project_path: Path, branch: str) -> bool:
    """True iff branch has commits not present on origin/<branch>."""
    try:
        run_git(
            project_path, "rev-parse", "--verify", f"origin/{branch}",
            check=True, subcommand="remove",
        )
    except GitError:
        # No origin tracking ref — treat as having unpushed commits.
        return True
    try:
        res = run_git(
            project_path,
            "log",
            f"origin/{branch}..{branch}",
            "--oneline",
            check=True,
            subcommand="remove",
        )
    except GitError:
        return True
    return bool((res.stdout or "").strip())


def worktree_list_porcelain(project_path: Path) -> list[dict[str, str]]:
    """Parse `git worktree list --porcelain` into a list of dicts."""
    res = run_git(project_path, "worktree", "list", "--porcelain", check=False, subcommand="list")
    if res.returncode != 0:
        return []
    blocks: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    for raw in (res.stdout or "").splitlines():
        if raw.strip() == "":
            if cur:
                blocks.append(cur)
                cur = {}
            continue
        if raw.startswith(" "):
            continue
        if " " in raw:
            k, v = raw.split(" ", 1)
        else:
            k, v = raw, ""
        cur[k] = v
    if cur:
        blocks.append(cur)
    return blocks


def count_objects_verbose(project_path: Path) -> dict[str, int]:
    """Parse `git count-objects --verbose`. `size` is in KiB, multiplied by 1024."""
    try:
        res = run_git(project_path, "count-objects", "--verbose", check=False, subcommand="create")
    except GitError:
        return {}
    out: dict[str, int] = {}
    for line in (res.stdout or "").splitlines():
        line = line.strip()
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if not v:
            continue
        try:
            n = int(v.split()[0])
        except ValueError:
            continue
        # Verified correction: `size` is in KiB, convert to bytes.
        if k == "size":
            n *= 1024
        out[k] = n
    return out


def du_bytes(path: Path) -> Optional[int]:
    """Run `du -sb <path>`. Returns None if du is unavailable or empty output."""
    if not shutil.which("du"):
        return None
    try:
        res = run_tool(["du", "-sb", str(path)], check=True, subcommand="create")
    except GitError:
        return None
    out = (res.stdout or "").strip()
    if not out:
        return None
    first = out.split()[0]
    try:
        return int(first)
    except ValueError:
        return None
