"""Import-root regression guard for the forktree test suite.

Fails when the suite binds to a different checkout than the one under test,
when a test reintroduces a ``src``-rooted import, or when a shared symbol has
more than one object identity.
"""
import ast
import importlib
import sys
import unittest
from pathlib import Path

import forktree
import forktree.config
import forktree.errors
import forktree.git
import forktree.preflight
import forktree.worktree
from forktree.config import DEFAULTS
from forktree.worktree import WorktreeInfo

_TESTS_DIR = Path(__file__).resolve().parent
_CHECKOUT_ROOT = _TESTS_DIR.parent
_EXPECTED_PACKAGE_DIR = _CHECKOUT_ROOT / "src" / "forktree"


class TestImportRoot(unittest.TestCase):
    def test_forktree_resolves_to_checkout(self):
        actual = Path(forktree.__file__).resolve().parent
        expected = _EXPECTED_PACKAGE_DIR.resolve()
        self.assertEqual(
            actual,
            expected,
            "forktree resolves outside the checkout under test.\n"
            f"  actual:   {actual}\n"
            f"  expected: {expected}\n"
            f"  python:   {sys.executable}\n"
            "Run the suite from the per-checkout virtualenv documented in "
            "AGENTS.md: python3 -m venv .venv && .venv/bin/pip install -e . "
            "then .venv/bin/python -m unittest discover -s tests",
        )

    def test_no_src_rooted_imports(self):
        offenders = []
        for path in sorted(_TESTS_DIR.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "src" or alias.name.startswith("src."):
                            offenders.append((path, node.lineno, alias.name))
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if module == "src" or module.startswith("src."):
                        offenders.append((path, node.lineno, module))
        if offenders:
            details = "\n".join(
                f"  {path}:{lineno}: {module}"
                for path, lineno, module in offenders
            )
            self.fail(
                "Tests must import through forktree.*, never src.*:\n" + details
            )

    def test_shared_symbols_have_single_identity(self):
        self.assertIs(forktree.errors.ConfigError, forktree.config.ConfigError)
        self.assertIs(forktree.errors.PreflightError, forktree.preflight.PreflightError)
        self.assertIs(forktree.errors.GitError, forktree.git.GitError)
        self.assertIs(forktree.config.Config, forktree.worktree.Config)

        self.assertIs(importlib.import_module("forktree.config"), forktree.config)
        self.assertIs(forktree.config.DEFAULTS, DEFAULTS)

        self.assertIs(importlib.import_module("forktree.worktree"), forktree.worktree)
        self.assertIs(forktree.worktree.WorktreeInfo, WorktreeInfo)


if __name__ == "__main__":
    unittest.main()
