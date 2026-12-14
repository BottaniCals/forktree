# forktree

> A stdlib-only Python CLI that wraps `git worktree add/list/remove` with safety pre-flights, TOML configuration, and an agent-capture stdout/stderr contract.

`forktree` makes `git worktree` safe to call from a shell pipeline, a CI job, or an unattended coding agent. Every subcommand is non-interactive, exits with one of four codes, writes only data to stdout and only diagnostics to stderr, and resolves every path through `realpath`.

Linux and macOS. Python 3.11+. **No third-party dependencies.**

## Install

```bash
pip install forktree
```

For development:

```bash
git clone https://github.com/BottaniCals/forktree.git
cd forktree
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/forktree --help
.venv/bin/python -m unittest discover -s tests -v
```

## Quick start

```bash
# Create a worktree from the default base ref
wt=$(forktree create "$project_path" "$slug" 2>/tmp/forktree.err) || {
    cat /tmp/forktree.err
    exit 1
}
cd "$wt"
```

That idiom — capture stdout into a variable, route stderr to a file — is the whole point of the tool. If `forktree create` exits non-zero, the worktree was not created.

## Subcommands

| Subcommand | What it does                                                   |
| ---------- | -------------------------------------------------------------- |
| `create`   | Create a new worktree, after running seven safety pre-flights. |
| `list`     | List existing worktrees for a project.                         |
| `remove`   | Remove a worktree (with optional `--force-if-lossless`).       |
| `gc`       | Garbage-collect stale worktrees by age and merge status.       |
| `init`     | Write `.forktree.toml` with the effective resolved config.     |
| `doctor`   | Print a diagnostics report (always exits `0`).                 |

Run `forktree <subcommand> --help` for the full flag reference.

## Output contract

- **stdout** carries data only:
  - `create` → one line: the absolute path of the new worktree.
  - `list --porcelain` → one TSV line per worktree, no header.
  - `list --json` → one JSON array of objects; compact in a pipe, pretty-printed in a TTY. Keys sorted, field order stable.
  - `list` (TTY, default) → a human-readable table.
  - `gc --dry-run` → one slug per line (sorted), the worktrees that would be removed.
  - Everything else: empty on stdout.
- **stderr** carries progress under `-v`, warnings, errors, and the `doctor` diagnostics report.
- **Errors** are formatted exactly as: `forktree: <subcommand>: <one-line reason>`.

## Exit codes

| Code | Meaning                                          |
| ---- | ------------------------------------------------ |
| `0`  | Success                                          |
| `1`  | Preflight refused the operation                  |
| `2`  | Git op failed, setup hook failed, or usage error |
| `3`  | Config error in `--strict` / `FORKTREE_STRICT=1` |

## Configuration

TOML is resolved in this order: **CLI flags > project `.forktree.toml` > `~/.config/forktree/config.toml` > built-in defaults**. Missing files fall back silently. Malformed TOML under `--strict` exits `3`.

```toml
# .forktree.toml (per-project) or ~/.config/forktree/config.toml (global)
[worktree]
base_ref = "main"
max_count = 20
warn_disk_pct = 10
fail_disk_gib = 4
setup_script = ".forktree-setup.sh"   # opt-in; non-zero exit removes the worktree

[paths]
worktrees_dir = "../worktrees"
allowed_root = "/home/me/projects"    # empty = open

[gc]
idle_days = 14
prune = true
```

The worktrees root (`paths.worktrees_dir`) is kept out of your `git status`: on the first `create`, forktree appends it to the repository-local `.git/info/exclude` — an untracked, per-repository ignore file. Your tracked `.gitignore` is never modified, and the entry is written once (later `create` calls do not duplicate it). The dirty pre-flight ignores that root as well, so repeated `create` calls in the same project behave identically.

Environment variables:

- `FORKTREE_STRICT=1` — equivalent to `--strict` on every subcommand. TOML errors exit `3` instead of warning.
- `NO_COLOR=1` — disable ANSI color in human output.

## Out of MVP scope

Windows, sparse-checkout profiles, Btrfs/APFS awareness, daemons, TUI/web UI, snapshot/restore. Not built, not stubbed. Spec rationale lives in `.specs/forktree-mvp/`.

## License

MIT — see [`LICENSE`](./LICENSE).
