"""Run the same schedule request through the unmodified upstream server."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from compare import CASES, bench, scale

UPSTREAM = "5b5f635935a64ab37884c025d70abb0ed731c094"


def snapshot(case, roster, logs, chat, mailbox, records, owners, size):
    # The original server predates stored approval receipts. Observe the state it actually has.
    names = roster.get_agents()
    assert len(names) == size and len(records) == 3 and len(mailbox.drafts) == 2
    return {"roster_with_histories_sha256": scale.digest({name: logs.load_transcript(name) for name in names}),
            "world_sha256": scale.digest([case["user"], chat.load_transcript(), mailbox.drafts, records])}


def run(args):
    if args.output.exists() != args.resume or args.repeats <= 0:
        raise ValueError("Use a fresh path or resume an existing run, with positive repeats")
    sys.path.insert(0, str(bench.HERE.parent / "003-routing-decisions"))
    from benchmark import openai_key
    key = openai_key() if args.live else ""
    report = {"commit": UPSTREAM, "model": bench.MODEL if args.live else "scripted", "case": CASES["new_schedule"],
              "script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(), "trials": [], "repeats": args.repeats,
              "estimated_usd": 0, "incomplete_attempts": []}
    if args.resume:
        previous = json.loads(args.output.read_text())
        for field in ("commit", "model", "case", "repeats"):
            assert report[field] == previous[field]
        report = previous
    done = {row["repeat"] for row in report["trials"]}
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        archive = subprocess.check_output(["git", "archive", UPSTREAM, "server"], cwd=bench.ROOT)
        subprocess.run(["tar", "-xf", "-", "-C", tmp], input=archive, check=True)
        ledger = stage / "ledger"
        ledger.write_text("0")

        def one(repeat):
            with TemporaryDirectory() as cell:
                shutil.copytree(stage / "server", Path(cell) / "server")
                command = [sys.executable, str(Path(__file__).resolve()), "--cell", "--ledger", str(ledger),
                           "--max-usd", str(args.max_usd)]
                env = {**os.environ, "PYTHONPATH": cell, "OPENAI_API_KEY": key, "OPENROUTER_API_KEY": "fixture",
                       "COMPOSIO_API_KEY": ""}
                if args.live:
                    command.append("--live")
                result = subprocess.run(command, cwd=cell, env=env, text=True, capture_output=True)
                if result.returncode:
                    raise RuntimeError(result.stderr.splitlines()[-1][:800])
                return dict(json.loads(result.stdout), repeat=repeat)

        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {pool.submit(one, r): r for r in range(1, args.repeats + 1) if r not in done}
            for future in as_completed(futures):
                try:
                    row = future.result()
                    report["trials"].append(row)
                    report["trials"].sort(key=lambda r: r["repeat"])
                    report["estimated_usd"] += sum(c["usd"] for c in row["usage"])
                    print(row["repeat"], row["execution_pass"], flush=True)
                except RuntimeError as exc:
                    report["incomplete_attempts"].append({"repeat": futures[future], "error": str(exc)})
                    print(exc, flush=True)
                partial = args.output.with_suffix(".partial")
                partial.write_text(json.dumps(report, indent=2) + "\n")
                partial.replace(args.output)
    rows = report["trials"]
    if len(rows) != args.repeats:
        raise SystemExit("Incomplete upstream run. Resume after inspecting the recorded error.")
    assert len({r["world_sha256"] for r in rows}) == 1
    assert len({r["roster_with_histories_sha256"] for r in rows}) == 1
    print("Upstream completed the schedule", sum(t["execution_pass"] for t in rows), "/", len(rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", action="store_true")
    p.add_argument("--repeats", type=int, default=6)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--max-usd", type=float, default=8)
    p.add_argument("--output", type=Path, default=Path("upstream.json"))
    p.add_argument("--cell", action="store_true")
    p.add_argument("--ledger", type=Path)
    args = p.parse_args()
    if args.cell:
        import server.app
        if Path(server.__file__).resolve().parent != Path.cwd() / "server" or Path.cwd() == bench.ROOT:
            raise ValueError("Isolated server required")
        logging.disable(logging.CRITICAL)
        with ExitStack() as stack:
            stack.enter_context(patch.object(scale, "snapshot", snapshot))
            print(json.dumps(asyncio.run(bench.trial(CASES["new_schedule"], args.live, args.ledger, args.max_usd, 500))))
    else:
        run(args)
