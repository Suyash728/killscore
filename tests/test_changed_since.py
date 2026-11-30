"""`audit --changed-since REF`: judge only what a change touched, and say so.

Every test builds a real git repository in tmp_path - no git mocks - because the semantics
(merge-base, uncommitted, untracked, subdirectories, missing history) live in git itself.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

import pytest

from killscore import cli, store
from killscore.changes import ChangeScope, ChangeScopeError, changed_files
from killscore.mcp_server import audit_payload


SWALLOWED = "def load():\n    try:\n        return open('x').read()\n    except Exception:\n        pass\n"
CLEAN = "def add(a, b):\n    return a + b\n"


def git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    }
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
        cwd=repo, env=env, capture_output=True, text=True, timeout=30, check=True,
    )
    return done.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """`main` has old.py with a pre-existing defect; branch `feature` is checked out."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "old.py").write_text(SWALLOWED)
    (root / "fine.py").write_text(CLEAN)
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    git(root, "checkout", "-qb", "feature")
    return root


def run(monkeypatch, capsys, *args: str) -> tuple[int, str, str]:
    monkeypatch.setattr("sys.argv", ["killscore", *args])
    code = cli.main_entry()
    out = capsys.readouterr()
    return code, out.out, out.err


def audit_json(monkeypatch, capsys, root: Path, ref: str = "main") -> tuple[int, dict]:
    code, out, _ = run(
        monkeypatch, capsys, "audit", str(root), "--only", "fail-open", "--json",
        "--no-save", "--changed-since", ref,
    )
    return code, json.loads(out)


# --------------------------------------------------------------------- what is in scope


def test_a_finding_in_a_changed_file_is_kept_and_an_untouched_one_is_counted(
    repo, monkeypatch, capsys
):
    (repo / "fine.py").write_text(CLEAN + "\n" + SWALLOWED.replace("load", "load2"))
    git(repo, "commit", "-qam", "add a swallowed exception")

    code, payload = audit_json(monkeypatch, capsys, repo)

    assert {f["file"] for f in payload["findings"]} == {"fine.py"}
    assert payload["scope"]["changed_since"] == "main"
    assert payload["scope"]["files"] == ["fine.py"]
    assert payload["scope"]["out_of_scope"] == 1  # old.py's pre-existing finding
    assert code == 1  # swallowed-exception is MEDIUM


def test_the_unscoped_run_still_sees_both(repo, monkeypatch, capsys):
    (repo / "fine.py").write_text(SWALLOWED.replace("load", "load2"))
    _, out, _ = run(monkeypatch, capsys, "audit", str(repo), "--only", "fail-open", "--json", "--no-save")
    payload = json.loads(out)

    assert {f["file"] for f in payload["findings"]} == {"fine.py", "old.py"}
    assert payload["scope"] is None


def test_uncommitted_and_untracked_files_are_in_scope(repo, monkeypatch, capsys):
    (repo / "fine.py").write_text(SWALLOWED)  # tracked, not committed
    (repo / "new.py").write_text(SWALLOWED)  # untracked
    (repo / "ignored.py").write_text(SWALLOWED)
    (repo / ".gitignore").write_text("ignored.py\n")

    _, payload = audit_json(monkeypatch, capsys, repo)

    assert sorted(payload["scope"]["files"]) == [".gitignore", "fine.py", "new.py"]
    assert {f["file"] for f in payload["findings"]} == {"fine.py", "new.py"}


def test_a_scoped_clean_says_it_is_scoped(repo, monkeypatch, capsys):
    """Nothing changed: clean, but never a clean that reads like a whole-repo clean."""
    code, out, _ = run(
        monkeypatch, capsys, "audit", str(repo), "--only", "fail-open", "--no-save",
        "--changed-since", "main", "--no-color",
    )

    assert code == 0
    assert "scope  changed since main @" in out
    assert "0 files, 1 finding(s) outside scope" in out
    assert "(scoped: changed since main @" in out.splitlines()[-1]


def test_changes_on_the_base_branch_after_the_fork_are_not_in_scope(repo, monkeypatch, capsys):
    """merge-base, not the tip of REF: what main did since the fork is not this change."""
    git(repo, "checkout", "-q", "main")
    (repo / "main_only.py").write_text(SWALLOWED)
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "main moves on")
    git(repo, "checkout", "-q", "feature")

    _, payload = audit_json(monkeypatch, capsys, repo)

    assert payload["scope"]["files"] == []


def test_a_subdirectory_audit_sees_paths_relative_to_itself(repo, monkeypatch, capsys):
    (repo / "pkg").mkdir()
    (repo / "pkg" / "mod.py").write_text(SWALLOWED)
    (repo / "outside.py").write_text(SWALLOWED)

    _, payload = audit_json(monkeypatch, capsys, repo / "pkg")

    assert payload["scope"]["files"] == ["mod.py"]
    assert [f["file"] for f in payload["findings"]] == ["mod.py"]


def test_sarif_carries_the_scope(repo, monkeypatch, capsys):
    (repo / "fine.py").write_text(SWALLOWED)
    _, out, _ = run(
        monkeypatch, capsys, "audit", str(repo), "--only", "fail-open", "--format", "sarif",
        "--no-save", "--changed-since", "main",
    )
    sarif_run = json.loads(out)["runs"][0]

    assert sarif_run["properties"]["killscoreScope"]["out_of_scope"] == 1
    notes = [n["message"]["text"] for n in sarif_run["invocations"][0]["toolExecutionNotifications"]]
    assert any(text.startswith("scoped: changed since main @") for text in notes)


def test_a_scoped_run_is_never_recorded(repo, monkeypatch, capsys):
    """history and diff compare whole-repository runs."""
    code, _, err = run(
        monkeypatch, capsys, "audit", str(repo), "--only", "fail-open", "--changed-since", "main",
    )

    assert code == 0
    assert "not recorded in history" in err
    assert store.list_runs(repo.resolve()) == []


# ----------------------------------------------------------- dependency files as a pair


def test_a_lockfile_only_change_keeps_dependency_findings_reported_at_the_manifest():
    """lock-drift reports at pyproject.toml even when the PR only rewrote uv.lock."""
    scope = ChangeScope("main", "0" * 40, frozenset({"svc/uv.lock"}))

    assert scope.keeps("lock-drift", "svc/pyproject.toml")
    assert scope.keeps("slopsquat:pypi", "svc/pyproject.toml")
    assert scope.keeps("pinned-version", "svc/pyproject.toml")
    # Only the same directory, and only dependency checks.
    assert not scope.keeps("lock-drift", "other/pyproject.toml")
    assert not scope.keeps("fail-open:python", "svc/app.py")
    assert not scope.keeps("stale-models", "svc/pyproject.toml")


def test_a_source_only_change_does_not_pull_in_dependency_findings():
    scope = ChangeScope("main", "0" * 40, frozenset({"svc/app.py"}))

    assert not scope.keeps("lock-drift", "svc/pyproject.toml")


def test_requirements_files_count_as_dependency_files():
    scope = ChangeScope("main", "0" * 40, frozenset({"requirements-dev.txt"}))

    assert scope.keeps("slopsquat:pypi", "requirements.txt")


# ----------------------------------------------------------------- never a silent fallback


def test_an_unknown_ref_exits_three_with_the_fetch_depth_hint(repo, monkeypatch, capsys):
    code, out, err = run(
        monkeypatch, capsys, "audit", str(repo), "--no-save", "--changed-since", "no-such-ref",
    )

    assert code == 3
    assert out == ""
    assert "fetch-depth: 0" in err


def test_a_directory_outside_git_exits_three(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "a.py").write_text(SWALLOWED)

    code, _, err = run(monkeypatch, capsys, "audit", str(plain), "--no-save", "--changed-since", "HEAD")

    assert code == 3
    assert "not inside a git repository" in err


def test_a_ref_with_no_common_history_exits_three(repo, monkeypatch, capsys):
    """What a shallow clone without the base looks like: the ref exists, the ancestry doesn't."""
    git(repo, "checkout", "-q", "--orphan", "unrelated")
    git(repo, "commit", "-qm", "orphan", "--allow-empty")
    git(repo, "checkout", "-q", "feature")

    code, _, err = run(monkeypatch, capsys, "audit", str(repo), "--no-save", "--changed-since", "unrelated")

    assert code == 3
    assert "no common ancestor" in err
    assert "fetch-depth: 0" in err


def test_a_ref_that_looks_like_an_option_is_refused(repo):
    with pytest.raises(ChangeScopeError):
        changed_files(repo, "--output=/tmp/x")


# ------------------------------------------------------------------------------- MCP


def test_mcp_audit_takes_changed_since(repo):
    (repo / "fine.py").write_text(SWALLOWED)

    payload = audit_payload(str(repo), checks=["fail-open"], changed_since="main")

    assert payload["scope"]["files"] == ["fine.py"]
    assert {f["file"] for f in payload["findings"]} == {"fine.py"}


def test_mcp_audit_with_a_bad_ref_is_exit_three(repo):
    payload = audit_payload(str(repo), changed_since="no-such-ref")

    assert payload["exit_code"] == 3
    assert "fetch-depth: 0" in payload["error"]
