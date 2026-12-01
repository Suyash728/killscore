"""Keep bench/labels.toml in step with the results, without ever touching a human label.

    uv run python bench/labels.py sync              # add an entry for every new finding
    uv run python bench/labels.py propose FILE.json # fill `proposed` / `proposed_reason`
    uv run python bench/labels.py label [filters] tp|fp|unsure "reason"   # a human runs this

`label` sets the verdict on every entry matching all the filters given (--repo, --check,
--verdict, --file, --claim, --proposed) and prints how many it changed. It is for a person
labelling a group that shares one checkable reason; nothing in killscore or its agent runs it.

Relayed linter output - a `composed:*` finding at LOW, which is the linter's own rule hit
passed through unchanged - is not killscore's verdict, so it gets no entry and is counted
separately by report.py. A `composed:*` finding killscore promoted (MEDIUM/HIGH, e.g. a ruff
security rule) is killscore's claim and is labelled like any other.

One entry per distinct finding across every file in bench/results/, keyed by killscore's
line-free identity plus the repository: (repo, check, file, claim, verdict). A finding that
moved lines is the same finding.

`label` is the verdict and only a human sets it: "tp", "fp" or "unsure" (the default).
`proposed` is a suggestion with its reason, written by `propose`; it is never counted.
Labelling a finding true or false is a verdict, and no model produces verdicts here.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tomllib


BENCH = Path(__file__).resolve().parent
LABELS = BENCH / "labels.toml"
LABEL_VALUES = ("tp", "fp", "unsure")
KEY_FIELDS = ("repo", "check", "file", "claim", "verdict")
HEADER = """\
# Human labels for every finding in bench/results/. Set `label` to "tp" or "fp" and give a
# one-line `reason` a reader can check against the source; leave "unsure" when you cannot
# tell. `proposed` / `proposed_reason` are suggestions only and are never counted.
#
# tp: the finding's claim is true AND it is something a reviewer would want flagged here.
# fp: the claim is false, or the flagged code is the deliberate, fully handled case
#     (an optional import, best-effort cleanup that keeps the original error, a test's
#     expected-exception branch).
#
# One entry is one line-free identity, so it can cover several lines (`lines`); its label
# applies to all of them. Regenerate with `uv run python bench/labels.py sync`; labels are kept.
# Group labelling: `uv run python bench/labels.py label --check lock-drift --repo taxonomy fp "..."`.
"""


def is_relayed(finding: dict) -> bool:
    """A linter's own rule hit passed through at LOW: the linter's verdict, not killscore's."""
    return finding["check"].startswith("composed:") and finding["severity"] == "low"


Key = tuple[str, str, str, str, str]


def key_of(entry: dict) -> Key:
    return tuple(entry[field] for field in KEY_FIELDS)  # type: ignore[return-value]


def load() -> dict[Key, dict]:
    if not LABELS.is_file():
        return {}
    entries = tomllib.loads(LABELS.read_text()).get("finding", [])
    for entry in entries:
        if entry.get("label", "unsure") not in LABEL_VALUES:
            raise SystemExit(f"bad label {entry['label']!r} in {key_of(entry)}; use {LABEL_VALUES}")
    return {key_of(entry): entry for entry in entries}


def results() -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted((BENCH / "results").glob("*.json"))]


def _toml_string(value: str) -> str:
    # A JSON string is a valid TOML basic string: same escapes, \uXXXX for control chars.
    return json.dumps(value, ensure_ascii=False)


def save(entries: dict[Key, dict]) -> None:
    lines = [HEADER]
    for key in sorted(entries):
        entry = entries[key]
        lines.append("[[finding]]")
        for field in KEY_FIELDS:
            lines.append(f"{field} = {_toml_string(entry[field])}")
        lines.append(f"severity = {_toml_string(entry['severity'])}")
        lines.append(f"lines = [{', '.join(str(int(n)) for n in entry['lines'])}]")
        lines.append(f"network = {'true' if entry['network'] else 'false'}")
        lines.append(f"versions = [{', '.join(_toml_string(v) for v in entry['versions'])}]")
        lines.append(f"label = {_toml_string(entry.get('label', 'unsure'))}")
        lines.append(f"reason = {_toml_string(entry.get('reason', ''))}")
        lines.append(f"proposed = {_toml_string(entry.get('proposed', ''))}")
        lines.append(f"proposed_reason = {_toml_string(entry.get('proposed_reason', ''))}")
        lines.append("")
    LABELS.write_text("\n".join(lines))


def sync() -> int:
    entries = load()
    seen: dict[Key, dict] = {}
    for document in results():
        version = document["killscore_version"]
        for repo in document["repos"]:
            for finding in repo["findings"]:
                if is_relayed(finding):
                    continue
                entry = {"repo": repo["name"], **{f: finding[f] for f in KEY_FIELDS[1:]}}
                key = key_of(entry)
                found = seen.setdefault(key, {**entry, "severity": finding["severity"],
                                              "network": finding["network"], "versions": [],
                                              "lines": set()})
                found["versions"] = sorted({*found["versions"], version})
                found["lines"].add(finding["line"])
    added = 0
    for fresh in seen.values():
        fresh["lines"] = sorted(fresh["lines"])
    for key, fresh in seen.items():
        old = entries.get(key)
        if old is None:
            added += 1
            entries[key] = {**fresh, "label": "unsure", "reason": "", "proposed": "", "proposed_reason": ""}
        else:
            # Facts are refreshed from the results; the human fields are never overwritten.
            entries[key] = {**old, **{f: fresh[f] for f in ("severity", "lines", "network", "versions")}}
    gone = [key for key in entries if key not in seen]
    for key in gone:
        del entries[key]
    save(entries)
    print(f"{len(entries)} findings, {added} new, {len(gone)} no longer reported")
    return 0


def propose(path: Path) -> int:
    """Merge suggestions: a JSON list of {repo, check, file, claim, verdict, proposed, reason}."""
    entries = load()
    applied = 0
    for item in json.loads(path.read_text()):
        key = key_of(item)
        if key not in entries:
            raise SystemExit(f"no such finding: {key}")
        if item["proposed"] not in ("tp", "fp", "unsure"):
            raise SystemExit(f"bad proposal {item['proposed']!r} for {key}")
        entries[key]["proposed"] = item["proposed"]
        entries[key]["proposed_reason"] = item["reason"]
        applied += 1
    save(entries)
    print(f"{applied} proposals written; no label was changed")
    return 0


def label(argv: list[str]) -> int:
    """Set `label` on every entry matching all filters. For a person to run, never a program."""
    parser = argparse.ArgumentParser(prog="labels.py label")
    for name in ("repo", "check", "verdict", "file", "claim", "proposed"):
        parser.add_argument(f"--{name}")
    parser.add_argument("value", choices=LABEL_VALUES)
    parser.add_argument("reason")
    args = parser.parse_args(argv)
    filters = {
        name: getattr(args, name)
        for name in ("repo", "check", "verdict", "file", "claim", "proposed")
        if getattr(args, name) is not None
    }
    if not filters:
        raise SystemExit("give at least one filter; labelling everything at once is not a review")
    if not args.reason.strip() and args.value != "unsure":
        raise SystemExit("a tp/fp label needs a reason a reader can check")
    entries = load()
    changed = 0
    for entry in entries.values():
        if all(entry.get(name) == value for name, value in filters.items()):
            entry["label"] = args.value
            entry["reason"] = args.reason
            changed += 1
    save(entries)
    print(f"labelled {changed} finding(s) {args.value}")
    return 0 if changed else 1


def main() -> int:
    if len(sys.argv) == 2 and sys.argv[1] == "sync":
        return sync()
    if len(sys.argv) == 3 and sys.argv[1] == "propose":
        return propose(Path(sys.argv[2]))
    if len(sys.argv) > 1 and sys.argv[1] == "label":
        return label(sys.argv[2:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
