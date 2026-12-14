"""Resolution tests for forktree.git.default_branch."""
import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.forktree import cli, git
from forktree.errors import GitError


def _git(cwd, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(cwd)] + list(args),
        capture_output=True,
        text=True,
        check=check,
    )


def _init_repo(path: Path, branch: str = "main") -> None:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "t@e.com")
    _git(path, "config", "user.name", "T")
    (path / "README.md").write_text("x")
    _git(path, "add", "README.md")
    _git(path, "commit", "-q", "-m", "init")
    _git(path, "branch", "-M", branch)


def _init_bare(path: Path) -> None:
    subprocess.run(
        ["git", "init", "-q", "--bare", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )


def _clone(remote: Path, clone: Path) -> None:
    subprocess.run(
        ["git", "clone", "-q", str(remote), str(clone)],
        capture_output=True,
        text=True,
        check=True,
    )


class TestRemoteHeadParsing(unittest.TestCase):
    def test_parses_symref_line(self):
        text = "ref: refs/heads/main\tHEAD\n0123abcd\tHEAD\n"
        self.assertEqual(git._parse_remote_head_symref(text), "main")

    def test_parses_branch_name_with_slash(self):
        text = "ref: refs/heads/release/1.0\tHEAD\n0123abcd\tHEAD\n"
        self.assertEqual(git._parse_remote_head_symref(text), "release/1.0")

    def test_empty_output_yields_none(self):
        self.assertIsNone(git._parse_remote_head_symref(""))

    def test_sha_only_output_yields_none(self):
        self.assertIsNone(git._parse_remote_head_symref("0123abcd\tHEAD\n"))

    def test_non_heads_symref_yields_none(self):
        text = "ref: refs/tags/v1\tHEAD\n0123abcd\tHEAD\n"
        self.assertIsNone(git._parse_remote_head_symref(text))


@unittest.skipUnless(shutil.which("git"), "git not on PATH")
class TestDefaultBranchResolution(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dangling_cached_symref_falls_back_to_local_main(self):
        repo = self.root / "repo"
        _init_repo(repo, "main")
        _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        self.assertEqual(git.default_branch(repo), "main")

    def test_valid_cached_symref_is_returned(self):
        repo = self.root / "repo"
        _init_repo(repo, "main")
        _git(repo, "update-ref", "refs/remotes/origin/topic", "HEAD")
        _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/topic")
        _git(repo, "remote", "add", "origin", str(self.root / "missing.git"))
        self.assertEqual(git.default_branch(repo), "topic")

    def test_no_origin_head_falls_back_to_local_main(self):
        repo = self.root / "repo"
        _init_repo(repo, "main")
        self.assertEqual(git.default_branch(repo), "main")

    def test_no_origin_head_falls_back_to_local_master(self):
        repo = self.root / "repo"
        _init_repo(repo, "master")
        self.assertEqual(git.default_branch(repo), "master")

    def test_remote_head_wins_over_stale_cache(self):
        remote = self.root / "remote.git"
        _init_bare(remote)
        seed = self.root / "seed"
        _init_repo(seed, "main")
        _git(seed, "remote", "add", "origin", str(remote))
        _git(seed, "push", "-q", "-u", "origin", "main")
        _git(remote, "symbolic-ref", "HEAD", "refs/heads/main")

        clone = self.root / "clone"
        _clone(remote, clone)
        _git(clone, "update-ref", "refs/remotes/origin/master", "refs/remotes/origin/main")
        _git(clone, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")

        self.assertEqual(git.default_branch(clone), "main")

    def test_empty_remote_head_advertisement_falls_through(self):
        repo = self.root / "repo"
        _init_repo(repo, "main")
        empty_remote = self.root / "empty.git"
        _init_bare(empty_remote)
        _git(repo, "remote", "add", "origin", str(empty_remote))
        self.assertEqual(git.default_branch(repo), "main")

    def test_nothing_resolves_raises_git_error(self):
        repo = self.root / "repo"
        _init_repo(repo, "develop")
        with self.assertRaises(GitError) as cm:
            git.default_branch(repo)
        reason = cm.exception.reason
        self.assertIn("cannot determine default branch", reason)
        self.assertIn("main", reason)
        self.assertIn("master", reason)

    def test_unresolvable_default_branch_exits_two_with_diagnostic(self):
        repo = self.root / "repo"
        _init_repo(repo, "develop")
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli.main(["gc", str(repo), "--dry-run"])
        self.assertEqual(code, 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("forktree: gc: cannot determine default branch", stderr.getvalue())
