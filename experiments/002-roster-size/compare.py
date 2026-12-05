"""Compare the same five draft approvals with 10 and 500 saved workers."""

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
INITIAL = HERE.parent / "001-initial-benchmark"
sys.path.insert(0, str(INITIAL))
from approvals import CASES, live_key, trial
from run import build_roster, ordering


MODEL = "anthropic/claude-sonnet-4.6"
SIZES = (10, 500)
REPEATS = 3


def roster(size):
    core = json.loads((INITIAL / "cases.json").read_text())["agents"]
    if size == 10:
        return build_roster(core, size)
    similar = [f"Alice / {city} {topic}" for city in ("Tokyo", "Kyoto")
               for topic in ("receipts", "invoice archive", "travel invoice", "invoice approval")]
    names = build_roster(core, size - len(similar)) + similar
    assert len(set(names)) == size
    return sorted(names, key=ordering)


async def run_case(case, size, live):
    first = {}

    def inspect_first(body):
        payload = json.loads(body)
        message = payload["messages"][-1]
        pattern = r"(<active_agents>\n)(.*?)(\n</active_agents>)"
        block = re.search(pattern, message["content"], flags=re.S)
        if block is None:
            raise ValueError("First prompt has no active_agents section")
        first["visible_names"] = block[2].count('<agent name="')
        message["content"] = message["content"][:block.start(2)] + message["content"][block.end(2):]
        encoded = json.dumps(payload, sort_keys=True).encode()
        first["request_without_roster_sha256"] = hashlib.sha256(encoded).hexdigest()

    row = await trial(case, live, MODEL, roster_names=roster(size), inspect_first_request=inspect_first)
    if not first:
        raise RuntimeError("No first request was captured")
    expected = [f"Alice / {city} invoice" for city in CASES[case][3]]
    # A repeat handoff to the correct owner still routes correctly. Call counts track the extra work.
    handoffs = row["worker_handoffs"]
    return {**row, **first, "saved_agents": size, "expected_workers": expected,
            "routing_correct": set(handoffs) == set(expected) if live else None}


def experiment(args):
    repo = args.repo.resolve()
    key = live_key(repo) if args.live else "offline-fixture"
    git = ["git", "-C", str(repo)]
    files = [Path(__file__), INITIAL / "approvals.py", INITIAL / "run.py", INITIAL / "cases.json"]
    settings = {
        "commit": subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip(),
        "server_tree": subprocess.check_output([*git, "rev-parse", "HEAD:server"], text=True).strip(),
        "server_has_local_changes": bool(subprocess.check_output([*git, "status", "--porcelain", "--", "server"]).strip()),
        "benchmark_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
        "model": MODEL, "live": args.live, "sizes": SIZES, "repeats": REPEATS if args.live else 1,
    }
    output = args.output
    if output.exists():
        result = json.loads(output.read_text())
        if json.dumps(result["settings"], sort_keys=True) != json.dumps(settings, sort_keys=True):
            raise SystemExit("Run settings differ from this output file. Choose a new output path.")
    else:
        result = {"settings": settings, "started_utc": datetime.now(timezone.utc).isoformat(), "trials": []}

    def save():
        temp = output.with_name(output.name + ".tmp")
        temp.write_text(json.dumps(result, indent=2) + "\n")
        temp.replace(output)

    seen = {(r["repeat"], r["case"], r["saved_agents"]) for r in result["trials"]}
    for repeat in range(1, settings["repeats"] + 1):
        for index, case in enumerate(CASES):
            sizes = SIZES if (index + repeat) % 2 else reversed(SIZES)
            for size in sizes:
                if (repeat, case, size) in seen:
                    continue
                with TemporaryDirectory(prefix="openpoke-roster-") as tmp:
                    shutil.copytree(repo / "server", Path(tmp) / "server",
                                    ignore=shutil.ignore_patterns("data", "venv", ".venv", "__pycache__", ".env*"))
                    env = {**os.environ, "PYTHONPATH": tmp, "OPENROUTER_API_KEY": key, "COMPOSIO_API_KEY": ""}
                    command = [sys.executable, str(Path(__file__).resolve()), "--trial", case, "--size", str(size)]
                    if args.live:
                        command.append("--live")
                    child = subprocess.run(command, cwd=tmp, env=env, text=True, capture_output=True)
                    if child.returncode:
                        print(child.stderr, file=sys.stderr)
                        raise SystemExit(f"Trial {repeat}/{case}/{size} interrupted. Completed trials are saved.")
                row = {"repeat": repeat, **json.loads(child.stdout)}
                result["trials"].append(row)
                save()
                print(repeat, case, size, "tokens", row["input_tokens"], "USD", row["cost_usd"], flush=True)

    for case in CASES:
        hashes = {r["request_without_roster_sha256"] for r in result["trials"] if r["case"] == case}
        if len(hashes) != 1:
            raise ValueError(f"Other first-request content varied in {case}. Inspect the results before comparison.")
    result["summary"] = {}
    for size in SIZES:
        rows = [r for r in result["trials"] if r["saved_agents"] == size]
        totals = {}
        for field in ("model_requests", "first_input_tokens", "input_tokens", "output_tokens",
                      "cost_usd", "wall_seconds", "draft_effect_correct", "routing_correct"):
            values = [r[field] for r in rows]
            totals[field] = round(sum(values), 9) if all(v is not None for v in values) else None
        result["summary"][str(size)] = {"trials": len(rows), **totals}
    save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=HERE.parents[1])
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", type=Path, help="Result file. Reuse it to resume a run.")
    parser.add_argument("--trial", choices=CASES, help=argparse.SUPPRESS)
    parser.add_argument("--size", type=int, choices=SIZES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trial:
        logging.disable(logging.INFO)
        print(json.dumps(asyncio.run(asyncio.wait_for(run_case(args.trial, args.size, args.live), timeout=300))))
    else:
        if not args.output:
            parser.error("--output is required")
        experiment(args)
