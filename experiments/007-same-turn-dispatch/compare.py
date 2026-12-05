"""Validate the paired experiment and print its scores and usage."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from run import FRESH, HERE


def compare(path):
    data = json.loads(path.read_text())
    rows = data["trials"]
    refs = {r["case"]: r["first_request"] for r in
            json.loads((HERE.parent / "006-worker-shortlist/openai.json").read_text())["trials"]
            if r["size"] == 500}
    fresh = {c["id"] for c in FRESH["cases"]}
    expected = {(suite, repeat, case, arm)
                for suite, repeat, cases in [("original", 1, refs), ("fresh", 1, fresh), ("fresh", 2, fresh)]
                for case in cases for arm in ("control", "candidate")}
    by_id = {(r["suite"], r["repeat"], r["case"], r["arm"]): r for r in rows}
    if set(by_id) != expected or len(rows) != len(expected):
        raise ValueError("Incomplete or duplicate paired turns")
    scores = defaultdict(list)
    usage = defaultdict(Counter)
    for (suite, repeat, case, arm), row in by_id.items():
        first = row["first_request"]
        control = by_id[suite, repeat, case, "control"]["first_request"]
        if first["roster_names"] != control["roster_names"] or first["automatic_reports"] != control["automatic_reports"]:
            raise ValueError(f"Mismatched shortlist or notes: {case}")
        if not set(row["targets"]).issubset(first["roster_names"]) or first["visible_names"] > 5:
            raise ValueError(f"Target or shortlist size mismatch: {case}")
        if suite == "original" and control != refs[case]:
            raise ValueError(f"Control differs from the earlier 500-worker run: {case}")
        if suite == "fresh" and first != by_id[suite, 1, case, arm]["first_request"]:
            raise ValueError(f"Repeat input changed: {case}/{arm}")
        if arm == "candidate" and first["sha256"] == control["sha256"]:
            raise ValueError(f"Missing prompt change: {case}")
        if not data["settings"]["live"]:
            continue
        dispatches = sum(t["tool"] == "send_message_to_agent" and t["success"] for t in row["tools"])
        if dispatches != len(row["handoffs"]):
            raise ValueError(f"Worker submissions differ from tool trace: {case}")
        if not row["calls"] or any(c["provider"] != "openai" or c["model"] != data["settings"]["model"]
                                   for c in row["calls"]):
            raise ValueError(f"Unexpected provider or model: {case}")
        for call in row["calls"]:
            usage[arm].update({k: call[k] for k in ("input_tokens", "output_tokens", "cost_usd")})
            usage[arm]["calls"] += 1
        scores[suite, arm, row["category"] if suite == "fresh" else "all"].append(row["pass"])
    print(f"Verified {len(rows)} turns")
    for key, values in sorted(scores.items()):
        print(*key, f"{sum(values)}/{len(values)}")
    for arm, counts in sorted(usage.items()):
        print(arm, dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    compare(parser.parse_args().report)
