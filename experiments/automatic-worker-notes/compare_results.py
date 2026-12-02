"""Summarize the recorded routing trials without calling a model."""
import argparse
import json
from pathlib import Path

def compare(reference, candidate):
    for field in ("model", "fixture_sha256", "roster_builder_sha256"):
        if reference["settings"][field] != candidate["settings"][field]:
            raise ValueError(f"Unmatched benchmark setting: {field}")
    previous = {(r["case"], r["size"]): r for r in reference["trials"]}
    current = {(r["case"], r["size"]): r for r in candidate["trials"]}
    if set(previous) != set(current) or len(current) != 40:
        raise ValueError("Expected the same 40 case and roster-size combinations")

    for size in (10, 500):
        keys = [key for key in previous if key[1] == size]
        gained = [case for case, n in keys if not previous[case, n]["pass"] and current[case, n]["pass"]]
        lost = [case for case, n in keys if previous[case, n]["pass"] and not current[case, n]["pass"]]
        print(f"{size} workers: gained {gained}, lost {lost}")

    flagged = [r for (case, _), r in current.items() if case in ("paired-tokyo", "paired-kyoto")]
    print("Correct flagged-invoice handoffs:", sum(r["pass"] for r in flagged), "/", len(flagged))
    decoys = []
    wrong = []
    for key, row in current.items():
        extra = {n["agent"] for n in row["first_request"]["automatic_reports"]} - set(row["targets"])
        if row["targets"] and extra:
            decoys.append(key)
            if any(h["name"] in extra for h in row["handoffs"]):
                wrong.append(key)
    print("Turns with extra names in the reports:", len(decoys))
    print("Handoffs to these names:", wrong)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    compare(json.loads(args.reference.read_text()), json.loads(args.candidate.read_text()))
