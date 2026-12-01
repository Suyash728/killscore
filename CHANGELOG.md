# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Exit codes (`0` clean, `1` medium,
`2` high, `3` operational error) are part of the public interface.

## [0.2.1] - unreleased

The first release published to PyPI. Install with `uvx killscore audit .`.

### Added

- `audit --changed-since REF` reports only findings in files changed since
  `merge-base(REF, HEAD)`, plus uncommitted and untracked files. Checks still run on the
  whole repository. The scope is stated in the text, JSON and SARIF output; a bad ref, a
  directory outside git, or a shallow clone without the base exits `3`. It is also available
  as the MCP `killscore_audit(changed_since=...)` argument and the Action's `changed-since` input.
- Optional extras: `[agent]` (`harden`, `baseline`, `deps --explain`), `[tui]`, `[mcp]` and
  `[all]`. A command whose extra is missing exits `3` with the exact install command.
- A release workflow that publishes with PyPI trusted publishing, and a floating `v0` tag for
  the GitHub Action.

### Changed

- The base install is four packages (typer, rich, pyyaml, packaging), down from eleven, so
  the pre-commit hook no longer installs the agent SDK, Textual, MCP or a web server.
- Error messages print on one unwrapped line, so a long hint can be copied.

### Removed

- The read-only web UI (`killscore ui`) and its FastAPI, Jinja2 and Uvicorn dependencies.
  `killscore tui` is the one interface.
- The vestigial `apps/api` package, which only re-exported `killscore.mutation`.
- `demo-repos/` and `docs/`. Their recorded mutmut output and `pricing.py` moved to
  `tests/fixtures/mutmut/`.

### Fixed

- A field test on 11 public repositories (requests, flask, httpx, rich, llm, openai-python,
  anthropic-sdk-python, zod, hono, express, shadcn-ui/taxonomy) found that all 13 HIGH
  findings were false, as were 100+ MEDIUMs from two parser bugs. All were fixed, each pinned
  by silence and firing tests:
  - `fail-open`: an implicit-`None` env default is reported only inside a URL f-string
    (12 false HIGHs on the OpenAI and Anthropic SDKs). Credential names are never URLs. A later
    `is None` / `!= ""` / `not x` / `x or ...` anywhere in scope counts as a guard.
    `gate-fails-open` needs a question-shaped name.
  - `lock-drift`: uv.lock may lock one package at several versions. pnpm v6 single-project
    lockfiles are read from the top level (taxonomy reported all 100 dependencies missing).
  - `composed`: ruff security rules are `S` + digits; `SIM`/`SLF` are style, not security.
  - `slopsquat`: typo-adjacency scores 0 at 1M+ monthly downloads.
  - `import-effects`: a script that nothing imports is skipped with a note.
- `slopsquat` no longer scores a project's reference to itself (`all = ["app[a,b]"]`) as a
  dependency. An unpublished project 404'd and read as a HIGH.
- The test suite is hermetic: it passes on a machine without the ts-morph helper, or with
  unrelated linters on `PATH` (previously 4 failures).

## [0.2.0] - 2026-11-20

Renamed from TrustLayer. Tagged on GitHub only; never published to PyPI.

### Added

- Checks: `test-tautology`, `lock-drift`, `gha-refs`; npm packages in `deps`.
- `[tool.killscore] exclude`, inline `# killscore: ignore[check]`, `--baseline`, `--fail-on`.
- SARIF 2.1.0 output, a pre-commit hook, a GitHub Action, and a stdio MCP server.
- Wheel packaging with bundled data, and `killscore setup-node` for the TypeScript helper.
- Coverage measured by running the suite, never read from a stale `.coverage` file.
- Capability probing for Ollama models before any agent work is spent.

### Fixed

- 8 of 9 HIGH findings from a field test on sibling repositories were false. Guards were
  added to `env-default-degrades-url`, import-alias resolution in `api-resolution`, and
  TypeScript asset imports.

[0.2.1]: https://github.com/Suyash728/killscore/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Suyash728/killscore/releases/tag/v0.2.0
