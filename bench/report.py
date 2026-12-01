"""Precision per check and overall, before -> after, from bench/results/ and the human labels.

    uv run python bench/report.py               # every version in bench/results/, oldest first
    uv run python bench/report.py 0.2.0 0.2.1   # just these

Precision = TP / (TP + FP). Only human-labelled findings count; "unsure" and unlabelled ones
are shown in their own column and excluded, so the number is never padded by a guess. A
check with no labelled findings shows "n/a", not 0% or 100%.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from packaging.version import Version


BENCH = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH))

from labels import is_relayed, key_of, load


def tally(document: dict, labels: dict) -> dict[str, Counter]:
    by_check: dict[str, Counter] = defaultdict(Counter)
    for repo in document["repos"]:
        for finding in repo["findings"]:
            if is_relayed(finding):
                by_check["relayed"]["findings"] += 1
                continue
            key = key_of({"repo": repo["name"], **finding})
            label = labels.get(key, {}).get("label", "unsure")
            for bucket in (finding["check"], "overall"):
                by_check[bucket]["findings"] += 1
                by_check[bucket][label] += 1
    return by_check


def precision(counts: Counter) -> str:
    labelled = counts["tp"] + counts["fp"]
    return f"{100 * counts['tp'] / labelled:.0f}%" if labelled else "n/a"


def main() -> int:
    documents = {
        doc["killscore_version"]: doc
        for doc in (json.loads(p.read_text()) for p in (BENCH / "results").glob("*.json"))
    }
    versions = sys.argv[1:] or sorted(documents, key=Version)
    missing = [v for v in versions if v not in documents]
    if missing:
        raise SystemExit(f"no results for {missing}; have {sorted(documents)}")

    labels = load()
    tallies = {v: tally(documents[v], labels) for v in versions}
    checks = sorted({c for t in tallies.values() for c in t if c not in ("overall", "relayed")})
    checks.append("overall")

    arrow = " → ".join(versions)
    print(f"| check | findings ({arrow}) | TP | FP | unsure | precision ({arrow}) |")
    print("|---|---|---|---|---|---|")
    for check in checks:
        cells = [tallies[v].get(check, Counter()) for v in versions]
        row = [
            " → ".join(str(c["findings"]) for c in cells),
            " → ".join(str(c["tp"]) for c in cells),
            " → ".join(str(c["fp"]) for c in cells),
            " → ".join(str(c["unsure"]) for c in cells),
            " → ".join(precision(c) for c in cells),
        ]
        name = f"**{check}**" if check == "overall" else f"`{check}`"
        print(f"| {name} | " + " | ".join(row) + " |")

    unlabelled = sum(1 for entry in labels.values() if entry.get("label", "unsure") == "unsure")
    network = sum(
        1 for doc in (documents[v] for v in versions)
        for repo in doc["repos"] for f in repo["findings"] if f["network"]
    )
    repos = documents[versions[-1]]["repos"]
    relayed = " → ".join(str(tallies[v].get("relayed", Counter())["findings"]) for v in versions)
    print()
    print(f"Not judged: {relayed} relayed linter finding(s) (`composed:*` at LOW, the linter's own "
          f"rule hits passed through) - the linter's verdict, not killscore's.")
    print(f"{len(repos)} repositories at pinned SHAs (bench/repos.toml). "
          f"{unlabelled} of {len(labels)} distinct findings are unlabelled and excluded from "
          f"precision. {network} finding(s) come from registry/GitHub-dependent checks "
          f"and can change between runs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
