"""Compare shortlist coverage, routing outcomes and measured usage. No API calls."""
import argparse
import json
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent


def compare(control, candidate):
    for k in ("model", "provider", "fixture_sha256", "roster_builder_sha256"):
        if control["settings"][k] != candidate["settings"][k]:
            raise ValueError(f"Unmatched setting: {k}")
    results = []
    for size in (10, 500):
        base = {r["case"]: r for r in control["trials"] if r["size"] == size}
        rows = [r for r in candidate["trials"] if r["size"] == size]
        if len(rows) != 20 or set(base) != {r["case"] for r in rows}:
            raise ValueError(f"Incomplete comparison at roster size {size}")
        for r in rows:
            a = r["first_request"]
            b = base[r["case"]]["first_request"]
            if a["without_roster_sha256"] != b["without_roster_sha256"]:
                raise ValueError(f"More than the roster changed in {r['case']}")
            if a["visible_names"] > 5 or not set(n["agent"] for n in a["automatic_reports"]) <= set(a["roster_names"]):
                raise ValueError(f"Prompt exceeds the shortlist in {r['case']}")
        directed = [r for r in rows if r["targets"]]
        area = {
            "saved_workers": size,
            "mean_names_shown": mean(r["first_request"]["visible_names"] for r in rows),
            "all_targets_in_shortlist": sum(set(r["targets"]) <= set(r["first_request"]["roster_names"]) for r in directed),
            "targeted_trials": len(directed),
            "gained_cases": [r["case"] for r in rows if r["pass"] and not base[r["case"]]["pass"]],
            "lost_cases": [r["case"] for r in rows if not r["pass"] and base[r["case"]]["pass"]],
        }
        for label, arm in [("control", list(base.values())), ("shortlist", rows)]:
            calls = [c for r in arm for c in r["calls"]]
            area[label] = {
                "passed": sum(r["pass"] for r in arm),
                "mean_first_input_tokens": mean(r["calls"][0]["input_tokens"] for r in arm),
                "total_input_tokens": sum(c["input_tokens"] for c in calls),
                "model_calls": len(calls),
                "explicit_history_lookups": sum(len(r["lookups"]) for r in arm),
                "cost_usd_estimate": round(sum(c["cost_usd"] for c in calls), 8),
            }
        results.append(area)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, nargs="?", default=HERE / "openai.json")
    parser.add_argument("--control", type=Path, default=HERE.parent / "005-automatic-worker-notes/openai.json")
    args = parser.parse_args()
    print(json.dumps(compare(json.loads(args.control.read_text()), json.loads(args.candidate.read_text())), indent=2))
