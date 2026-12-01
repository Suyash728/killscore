"""Run killscore over the pinned field-test repositories and record every finding.

    uv run python bench/run.py                       # this checkout's killscore
    uv run python bench/run.py --killscore "uvx --from git+https://github.com/Suyash728/killscore@v0.2.0 killscore"

Each repository in bench/repos.toml is fetched at its pinned SHA into
~/.cache/killscore-bench/<name> (reused when already there), audited with
`killscore audit <repo> --all --format json --no-save`, and the findings are written to
bench/results/<killscore version>.json, sorted, so two runs of the same version differ only
where a registry or GitHub answered differently. Those findings are marked `"network": true`.

The audit runs with a PATH that holds exactly git, node, uv, uvx, a few coreutils and a ruff pinned to
RUFF_VERSION, so `composed` reports the same thing on every machine: ruff is measured, and
semgrep, vulture, eslint and knip are skipped with a reason. api-resolution needs each
repository's own installed environment, which the benchmark does not build, so it skips too.

Stdlib only, plus whatever killscore command is given. Every subprocess has a timeout.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tomllib


BENCH = Path(__file__).resolve().parent
ROOT = BENCH.parent
CACHE = Path.home() / ".cache" / "killscore-bench"
RUFF_VERSION = "0.16.1"
NETWORK_CHECKS = ("slopsquat", "pinned-version", "gha-refs")
GIT_TIMEOUT = 300
AUDIT_TIMEOUT = 900
DEFAULT_KILLSCORE = f"{shlex.quote(sys.executable)} -m killscore"


def run(command: list[str], *, cwd: Path | None = None, timeout: float, env=None):
    return subprocess.run(
        command, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, check=False
    )


def fetch(name: str, url: str, sha: str) -> Path:
    """The repository at exactly `sha`, without its history."""
    target = CACHE / name
    if (target / ".git").is_dir():
        head = run(["git", "rev-parse", "HEAD"], cwd=target, timeout=GIT_TIMEOUT)
        if head.returncode == 0 and head.stdout.strip() == sha:
            return target
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for command in (
        ["git", "init", "-q"],
        ["git", "remote", "add", "origin", url],
        ["git", "fetch", "-q", "--depth", "1", "origin", sha],
        ["git", "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD"],
    ):
        done = run(command, cwd=target, timeout=GIT_TIMEOUT)
        if done.returncode != 0:
            raise SystemExit(f"{name}: {' '.join(command)} failed: {done.stderr.strip()}")
    return target


def tool_path(workdir: Path) -> str:
    """A bin dir with git, node, uv, uvx, basic coreutils and a pinned ruff - nothing else."""
    bindir = workdir / "bin"
    if bindir.exists():
        shutil.rmtree(bindir)
    bindir.mkdir(parents=True)
    # Coreutils too: uv's script entry points call realpath and dirname. None is a linter.
    for tool in ("git", "node", "uv", "uvx", "sh", "env", "realpath", "dirname", "basename",
                 "readlink", "uname", "cat"):
        found = shutil.which(tool)
        if found is None:
            raise SystemExit(f"{tool} is not on PATH")
        (bindir / tool).symlink_to(found)
    ruff = bindir / "ruff"
    ruff.write_text(f'#!/bin/sh\nexec uvx ruff@{RUFF_VERSION} "$@"\n')
    ruff.chmod(0o755)
    # The interpreter's own directory would expose the dev venv's ruff; it is not added.
    return str(bindir)


def audit(killscore: list[str], repo: Path, path: str) -> dict:
    env = {**os.environ, "PATH": path, "NO_COLOR": "1"}
    done = run(
        [*killscore, "audit", str(repo), "--all", "--format", "json", "--no-save"],
        timeout=AUDIT_TIMEOUT,
        env=env,
    )
    if done.returncode == 3 or not done.stdout.strip():
        raise SystemExit(f"audit of {repo} could not run (exit {done.returncode}): {done.stderr.strip()}")
    return json.loads(done.stdout) | {"_exit": done.returncode}


def version_of(killscore: list[str], path: str) -> str:
    done = run([*killscore, "--version"], timeout=600, env={**os.environ, "PATH": path})
    if done.returncode != 0:
        raise SystemExit(f"{' '.join(killscore)} --version failed: {done.stderr.strip()}")
    return done.stdout.split()[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--killscore", default=DEFAULT_KILLSCORE, help="command that runs killscore")
    parser.add_argument("--only", help="audit just this repository (by name)")
    args = parser.parse_args()

    killscore = shlex.split(args.killscore)
    repos = tomllib.loads((BENCH / "repos.toml").read_text())["repo"]
    if args.only:
        repos = [r for r in repos if r["name"] == args.only]
    CACHE.mkdir(parents=True, exist_ok=True)
    path = tool_path(CACHE)
    version = version_of(killscore, path)

    results = []
    for repo in repos:
        print(f"{repo['name']:<24} {repo['sha'][:12]}", end="  ", flush=True)
        checkout = fetch(repo["name"], repo["url"], repo["sha"])
        payload = audit(killscore, checkout, path)
        findings = sorted(
            (
                {
                    "check": f["check"],
                    "file": f["file"],
                    "line": f["line"],
                    "claim": f["claim"],
                    "verdict": f["verdict"],
                    "severity": f["severity"],
                    "evidence": f["evidence"],
                    "network": f["check"].split(":", 1)[0] in NETWORK_CHECKS,
                }
                for f in payload["findings"]
            ),
            key=lambda f: (f["check"], f["file"], f["line"], f["claim"], f["verdict"]),
        )
        results.append({
            "name": repo["name"],
            "url": repo["url"],
            "sha": repo["sha"],
            "exit_code": payload["_exit"],
            "findings": findings,
            "skipped": [
                {"check": c["check"], "reason": c["skip_reason"]}
                for c in sorted(payload["checks"], key=lambda c: c["check"]) if c["skipped"]
            ],
        })
        summary = payload["summary"]
        print(f"exit {payload['_exit']}  {summary['high']} high  {summary['medium']} medium  {summary['low']} low")

    out = BENCH / "results" / f"{version}.json"
    out.parent.mkdir(exist_ok=True)
    document = {
        "killscore_version": version,
        "command": "killscore audit <repo> --all --format json --no-save",
        "ruff": RUFF_VERSION,
        "network_checks": list(NETWORK_CHECKS),
        "repos": results,
    }
    if args.only and out.is_file():
        # Merge a single-repo rerun into the existing document instead of truncating it.
        existing = json.loads(out.read_text())
        kept = [r for r in existing["repos"] if r["name"] != args.only]
        document["repos"] = sorted([*kept, *results], key=lambda r: r["name"])
    out.write_text(json.dumps(document, indent=2) + "\n")
    print(f"wrote {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
