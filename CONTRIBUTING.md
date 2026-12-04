# Contributing

## Setup

```sh
uv sync                                       # every extra, through the dev group
npm install --prefix killscore/checks/node    # optional: the TypeScript checks and their tests
```

Python 3.12. There is no `requirements.txt`; `uv.lock` is the source of truth.

## The gate

A change is ready when both pass:

```sh
uv run ruff check .
uv run pytest -q
```

The suite is offline and hermetic. A TypeScript test declares `@pytest.mark.ts_morph` and
skips with the reason when node or the helper is missing; never `pytest.skip` on a check's
`result.skipped`, because that also hides a helper that is installed but broken. Do not run
`ruff format` as part of a change: the repository has never been formatted with it, and the
diff would swamp yours.

Every subprocess call takes an explicit timeout. No model call may sit in a path that
decides a finding, a score, a severity or an exit code.

## Adding or loosening a check: guard first

A check with a false positive is worse than no check, so a new check ships with three things:

1. **Firing fixtures**: the smallest code that should be reported, with the evidence the
   finding must carry (a source line, a resolved version, a registry answer).
2. **Silence fixtures**: the deliberate, fully handled look-alikes that must *not* be
   reported. Write these first; `tests/test_import_effects.py` and
   `tests/test_call_signature.py` lead with them.
3. **A field-test run**: run the benchmark (below) and report what the check found on the
   eleven pinned repositories, with the false positives you saw.

Loosening an existing guard follows the same rule: add the silence test that the looser
version would break before you change the code.

## The field-test benchmark

```sh
uv run python bench/run.py       # audit the repositories pinned in bench/repos.toml
uv run python bench/labels.py sync
uv run python bench/report.py    # precision per check, before -> after
```

`bench/run.py` fetches each repository at its pinned SHA into `~/.cache/killscore-bench/`
and runs `killscore audit --all` with a controlled PATH (git, node, uv, a pinned ruff), so a
result differs between machines only where a registry or GitHub answered differently.

### Labelling findings

Each distinct finding has one entry in `bench/labels.toml`, keyed without line numbers. The
file header defines the criterion:

- `tp`: the claim is true and it is something a reviewer would want flagged here.
- `fp`: the claim is false, or the code is the deliberate, fully handled case.
- `unsure`: the default. It is excluded from precision and counted separately.

Label a group that shares one checkable reason:

```sh
uv run python bench/labels.py label --repo taxonomy --check lock-drift fp "pnpm v6: specs are top-level"
```

A label is a human verdict. `proposed` / `proposed_reason` hold suggestions and are never
counted; no script, model or agent sets `label`.

## Branches and pull requests

One change per branch, opened against `master`. Agent-generated tests are never applied to a
real repository automatically: `harden` and `baseline` print a diff for a person to review.
