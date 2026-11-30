"""Which files a change touched, so a PR gate judges only what the PR touched.

Changed files = `git diff --name-only <merge-base(ref, HEAD)>` (committed and uncommitted
changes to tracked files) plus untracked files that are not ignored. Paths are re-expressed
relative to the audited directory; files outside it drop out.

Checks still run on the whole repository - api-resolution and the rest need the context -
and findings are filtered afterwards, in `checks/runner.suppress`, the one suppression path.

Anything that stops this from answering (not a repository, an unknown ref, a shallow clone
without the base commit, git missing or timing out) raises `ChangeScopeError`. There is no
fallback to the whole repository: a scoped "clean" that silently judged something else is a
false claim.
"""

from __future__ import annotations

from dataclasses import dataclass
import fnmatch
from pathlib import Path, PurePosixPath

from killscore.checks.base import run_tool
from killscore.deps import JAVASCRIPT_LOCKFILES, PYTHON_LOCKFILES, REQUIREMENTS_GLOB


GIT_TIMEOUT_SECONDS = 30

# Findings from these checks are claims about a manifest *and* its lockfile, but each is
# reported at one of them (lock-drift at the manifest even when only the lockfile changed).
# So they stay in scope when any dependency file in the finding's directory changed. That
# keeps more findings than strictly necessary and never hides one the change could cause.
DEPENDENCY_CHECKS = ("lock-drift", "slopsquat", "pinned-version")
DEPENDENCY_FILES = frozenset(
    {"pyproject.toml", "setup.py", "setup.cfg", "package.json", "yarn.lock"}
    | set(PYTHON_LOCKFILES)
    | set(JAVASCRIPT_LOCKFILES)
)
SHALLOW_HINT = (
    "if this is a shallow clone, fetch the history (GitHub Actions: actions/checkout with "
    "`fetch-depth: 0`)"
)


class ChangeScopeError(Exception):
    """The changed-file set could not be determined. Always an operational error (exit 3)."""


@dataclass(frozen=True)
class ChangeScope:
    ref: str
    base_sha: str
    files: frozenset[str]  # relative to the audited root, POSIX separators

    def describe(self) -> str:
        return f"changed since {self.ref} @ {self.base_sha[:7]}"

    def keeps(self, check: str, file: str) -> bool:
        """Is a finding from `check` at `file` (root-relative) inside this change?"""
        if file in self.files:
            return True
        if check.split(":", 1)[0] in DEPENDENCY_CHECKS:
            directory = PurePosixPath(file).parent
            return any(
                PurePosixPath(changed).parent == directory and is_dependency_file(changed)
                for changed in self.files
            )
        return False


def is_dependency_file(path: str) -> bool:
    name = PurePosixPath(path).name
    return name in DEPENDENCY_FILES or fnmatch.fnmatch(name, REQUIREMENTS_GLOB)


def _git(args: list[str], cwd: Path) -> str:
    run = run_tool(["git", *args], cwd=cwd, timeout=GIT_TIMEOUT_SECONDS)
    if run.error:
        raise ChangeScopeError(run.error)
    if not run.ok:
        detail = (run.stderr.strip().splitlines() or [f"exit {run.returncode}"])[-1]
        raise ChangeScopeError(f"git {args[0]} failed: {detail}")
    return run.stdout


def changed_files(root: Path, ref: str) -> ChangeScope:
    """The files changed since `merge-base(ref, HEAD)`, relative to `root`."""
    root = root.resolve()
    if not ref.strip() or ref.startswith("-"):
        raise ChangeScopeError(f"not a usable git ref: {ref!r}")

    try:
        toplevel = Path(_git(["rev-parse", "--show-toplevel"], root).strip())
    except ChangeScopeError as error:
        raise ChangeScopeError(f"{root} is not inside a git repository ({error})") from error

    try:
        _git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], root)
    except ChangeScopeError as error:
        raise ChangeScopeError(f"unknown git ref {ref!r}; {SHALLOW_HINT}") from error

    try:
        base = _git(["merge-base", ref, "HEAD"], root).strip()
    except ChangeScopeError as error:
        raise ChangeScopeError(
            f"no common ancestor between {ref!r} and HEAD; {SHALLOW_HINT}"
        ) from error
    if not base:
        raise ChangeScopeError(f"no common ancestor between {ref!r} and HEAD; {SHALLOW_HINT}")

    # `--` ends options, so a ref can never be read as a path or a flag. -z keeps any path
    # byte-exact (no quoting of unusual names).
    diffed = _git(["diff", "--name-only", "--no-renames", "-z", base, "--"], toplevel)
    untracked = _git(["ls-files", "--others", "--exclude-standard", "-z"], toplevel)

    relative_root = PurePosixPath(root.relative_to(toplevel.resolve()).as_posix())
    files: set[str] = set()
    for name in (diffed + untracked).split("\0"):
        if not name:
            continue
        path = PurePosixPath(name)
        if str(relative_root) == ".":
            files.add(str(path))
        elif path.is_relative_to(relative_root):
            files.add(str(path.relative_to(relative_root)))
    return ChangeScope(ref=ref, base_sha=base, files=frozenset(files))
