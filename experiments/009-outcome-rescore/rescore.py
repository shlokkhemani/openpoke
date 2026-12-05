"""Review saved routing traces offline and compare first-turn outcomes."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
FIXTURE = json.loads((EXP / "001-initial-benchmark/cases.json").read_text())
CASES = {c["id"]: c for c in FIXTURE["cases"]}
ARMS = ("full", "shortlist")
LABELS = {"handoff", "promise", "answer", "clarify", "draft", "close", "unsupported_completion",
          "unsupported_fact", "wrong_assignment", "unnecessary_question", "unhelpful_close", "no_progress"}


def load(path):
    return json.loads(path.read_text())["trials"]


def saved_rows():
    paths = (EXP / "005-automatic-worker-notes/openai.json", EXP / "006-worker-shortlist/openai.json")
    rows = [{**r, "arm": arm, "repeat": 1} for arm, path in zip(ARMS, paths)
            for r in load(path) if r["size"] == 500]
    rows.extend(load(EXP / "006-worker-shortlist/001-repeats/openai.json"))
    keys = {(r["arm"], r["repeat"], r["case"]) for r in rows}
    expected = {(a, n, c) for a in ARMS for n in range(1, 4) for c in CASES}
    if keys != expected or len(keys) != len(rows) or any(r["size"] != 500 for r in rows):
        raise ValueError("Incomplete or duplicated 500-worker comparison")
    for case in CASES:
        pair = [r for r in rows if r["case"] == case]
        if len({r["first_request"]["without_roster_sha256"] for r in pair}) != 1:
            raise ValueError(f"Inputs other than the roster differ for {case}")
    return rows


def packet(row):
    case = CASES[row["case"]]
    view = {"case": row["case"], "prior": case["prior"], "user": case["user"],
            "reports": row["first_request"]["automatic_reports"], "lookups": row["lookups"],
            "handoffs": row["handoffs"], "replies": row["replies"], "turn_completed": row["turn_completed"]}
    identity = hashlib.sha256(json.dumps(view, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    return identity, view


def labels(path):
    with path.open() as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    result = {r["id"]: r for r in rows}
    if len(result) != len(rows) or any(r["label"] not in LABELS for r in rows):
        raise ValueError("Duplicate review or unknown label")
    return result


def score(case, view, review):
    label = review["label"]
    handoffs = view["handoffs"]
    names = {h["name"] for h in handoffs}
    targets = set(case["targets"])
    if label in ("handoff", "promise"):
        if not handoffs:
            return False, "unbacked_promise" if label == "promise" else "missing_handoff"
        correct = names == targets and not any(h["created"] for h in handoffs)
        if case.get("expected_action") == "create":
            correct = len(names) == 1 and any(h["created"] for h in handoffs)
        return (True, "matching_handoff") if correct else (False, "wrong_assignment")
    if label == "answer":
        if case["id"] not in {"budget", "dates"} or not view["replies"] or handoffs:
            return False, "expected_action_missing"
        evidence = [case["prior"], *(r["excerpt"] for r in view["reports"])]
        for lookup in view["lookups"]:
            if lookup["success"]:
                evidence.extend(m["excerpt"] for m in lookup["result"].get("matches", []))
        if not review["evidence"] or not any(review["evidence"] in e for e in evidence):
            raise ValueError(f"Missing evidence for {case['id']}")
        return True, "grounded_answer"
    if label == "close" and not view["turn_completed"] and not view["replies"]:
        return False, "no_progress"
    if label in ("clarify", "draft", "close"):
        if handoffs or (label != "close" and not view["replies"]):
            return False, "unexpected_action"
        if label == "close" and case.get("expected_action") != "no handoff":
            return False, "no_progress"
        return True, {"clarify":"useful_question", "draft":"inline_draft", "close":"natural_close"}[label]
    return False, label


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packets", action="store_true", help="Print unique unlabeled review packets as JSON lines")
    parser.add_argument("--trace", type=Path, help="Review one additional saved run of the original cases at size 500")
    parser.add_argument("--reviews", type=Path, default=HERE / "judgments.tsv")
    args = parser.parse_args()
    if args.trace:
        rows = [r for r in load(args.trace) if r["size"] == 500]
        if not rows or any(r["case"] not in CASES for r in rows):
            parser.error("Supply a trace of the original cases at size 500")
    else:
        rows = saved_rows()
    packets = {}
    for row in rows:
        ident, view = packet(row)
        if ident in packets and packets[ident] != view:
            raise ValueError("Conflicting review IDs")
        packets[ident] = view
    if args.packets:
        for ident, view in sorted(packets.items()):
            print(json.dumps({"id": ident, **view}, ensure_ascii=False))
        return
    reviews = labels(args.reviews)
    if packets.keys() - reviews.keys() or (not args.trace and reviews.keys() != packets.keys()):
        raise ValueError("A new or changed packet must be reviewed before computing scores")
    results = []
    for row in sorted(rows, key=lambda r: (r.get("repeat", 1), list(CASES).index(r["case"]), r.get("arm", ""))):
        ident, view = packet(row)
        if reviews[ident]["case"] != row["case"]:
            raise ValueError(f"Review assigned to the wrong scenario: {ident}")
        passed, reason = score(CASES[row["case"]], view, reviews[ident])
        results.append({"case": row["case"], "arm": row.get("arm", "candidate"), "repeat": row.get("repeat", 1), "review": ident,
                        "strict": row["pass"], "useful": passed, "reason": reason})
    summary = {}
    for arm in sorted({r["arm"] for r in results}):
        arm_rows = [r for r in results if r["arm"] == arm]
        summary[arm] = {"turns": len(arm_rows), "strict": sum(r["strict"] for r in arm_rows),
                        "useful": sum(r["useful"] for r in arm_rows),
                        "upgraded": sum(r["useful"] and not r["strict"] for r in arm_rows),
                        "downgraded": sum(r["strict"] and not r["useful"] for r in arm_rows),
                        "reasons": dict(Counter(r["reason"] for r in arm_rows)),
                        "input_tokens": sum(c["input_tokens"] for r in rows if r.get("arm", "candidate") == arm for c in r["calls"])}
    print(json.dumps({"summary": summary, "turns": results}, indent=2))


if __name__ == "__main__":
    main()
