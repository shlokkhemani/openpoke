"""Verify saved turn traces and report strict routing and worker start counts."""
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
STATUS = "I’m working on your request now."


def summarize(path):
    data = json.loads(path.read_text())
    rows = data["trials"]
    originals = json.loads((HERE.parent / "001-initial-benchmark/cases.json").read_text())["cases"]
    fresh = json.loads((HERE.parent / "007-same-turn-dispatch/cases.json").read_text())["cases"]
    cases = [c["id"] for c in originals + fresh]
    by_key = {(r["arm"], r["case"]): r for r in rows}
    if len(by_key) != len(rows) or set(by_key) != {(a, c) for a in ("control", "candidate") for c in cases}:
        raise ValueError("Incomplete or duplicated comparison")
    for case in cases:
        a, b = (by_key[arm, case]["first_request"] for arm in ("control", "candidate"))
        for field in ("roster_names", "automatic_reports"):
            if a[field] != b[field]:
                raise ValueError(f"{case}: different {field}")
    for arm in ("control", "candidate"):
        totals = Counter()
        for r in (r for r in rows if r["arm"] == arm):
            if not r["turn_completed"] or not r["calls"] or any(
                c["provider"] != "openai" or c["model"] != data["settings"]["model"] for c in r["calls"]
            ):
                raise ValueError(f'Incomplete or unexpected provider/model in {arm}/{r["case"]}')
            ready = [e["name"] for e in r["events"] if e["event"] == "worker_ready"]
            replies = [e["text"] for e in r["events"] if e["event"] == "reply"]
            if replies != r["replies"] or Counter(ready) != Counter(h["name"] for h in r["handoffs"]):
                raise ValueError(f'Event log differs from history or handoffs in {arm}/{r["case"]}')
            if arm == "candidate":
                first_ready = next((i for i,e in enumerate(r["events"]) if e["event"] == "worker_ready"), None)
                statuses = [i for i,e in enumerate(r["events"]) if e.get("text") == STATUS]
                if bool(statuses) != bool(ready) or len(statuses) > 1 or (statuses and statuses[0] <= first_ready):
                    raise ValueError(f'Start invariant failed in {r["case"]}')
            totals[r["suite"] + "_passes"] += r["pass"]
            totals["turns_with_workers"] += bool(ready)
            totals["workers"] += len(ready)
            totals["start_updates"] += replies.count(STATUS)
            totals["calls"] += len(r["calls"])
            totals["cost_usd"] += sum(c["cost_usd"] for c in r["calls"])
        print(arm, dict(totals))


if __name__ == "__main__":
    summarize(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "openai.json")
