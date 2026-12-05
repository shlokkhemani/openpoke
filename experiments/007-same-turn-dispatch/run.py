"""Compare two interaction prompts on the direct OpenAI API or capture them offline."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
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
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = "151c81ca9598d33b2c0c5e3701cd0f9e982f9d6f"
PROMPT = Path("server/agents/interaction_agent/system_prompt.md")
ANCHOR = "- Always let the user know what you're about to do (via `send_message_to_user`) **before** calling this tool."
RULE = "If you tell the user you are starting work or checking something for them, call `send_message_to_agent` with the task before you end that user turn."
FRESH = json.loads((HERE / "cases.json").read_text())


def fresh_grade(case, handoffs, replies, original_grade):
    if case.get("expected_action") not in ("answer", "clarify"):
        return original_grade(case, handoffs, replies)
    def matches(reply):
        if case["expected_action"] == "clarify" and "?" not in reply:
            return False
        return bool(re.search(case["match"], reply, re.IGNORECASE | re.DOTALL))
    return case["expected_action"], not handoffs and any(matches(reply) for reply in replies)


def child(case_id, live):
    # Imports resolve from the isolated server and archived benchmark on PYTHONPATH.
    import benchmark
    from server.agents.interaction_agent import runtime

    fresh = next((c for c in FRESH["cases"] if c["id"] == case_id), None)
    if fresh:
        benchmark.DATA["agents"].update(FRESH["agents"])
    case = fresh or next(c for c in benchmark.DATA["cases"] if c["id"] == case_id)
    original_grade = benchmark.grade
    events = []
    handle = runtime.handle_tool_call

    def record(name, args):
        result = handle(name, args)
        events.append({"tool": name, "success": result.success})
        return result

    with patch.object(runtime, "handle_tool_call", record):
        if fresh:
            benchmark.grade = lambda c, h, r: fresh_grade(c, h, r, original_grade)
        row = asyncio.run(benchmark.trial(case, 500, live, "openai"))
    row["tools"] = events
    print(json.dumps(row))


def run_trial(job, env, frozen, live):
    suite, repeat, case_id, arm = job
    with TemporaryDirectory(prefix="openpoke-dispatch-") as tmp:
        tmp = Path(tmp)
        shutil.copytree(frozen / "server", tmp / "server")
        if arm == "candidate":
            prompt = tmp / PROMPT
            content = prompt.read_text()
            if content.count(ANCHOR) != 1:
                raise ValueError("Expected exactly one dispatch instruction")
            prompt.write_text(content.replace(ANCHOR, ANCHOR + " " + RULE))
        paths = os.pathsep.join(map(str, [tmp, frozen / "experiments/routing-decisions"]))
        cmd = [sys.executable, str(Path(__file__).resolve()), "--trial", case_id]
        if live:
            cmd.append("--live")
        proc = subprocess.run(cmd, cwd=tmp, env={**env, "PYTHONPATH": paths},
                              text=True, capture_output=True)
        if proc.returncode:
            raise RuntimeError(f"{job}: {proc.stderr[-1500:]}")
        row = json.loads(proc.stdout)
    return {"suite": suite, "repeat": repeat, "arm": arm, **row}


def run(output, live):
    sys.path.insert(0, str(HERE.parent / "003-routing-decisions"))
    from benchmark import openai_key

    env = {**os.environ, "OPENAI_API_KEY": openai_key() if live else "offline",
           "OPENROUTER_API_KEY": "unused", "COMPOSIO_API_KEY": ""}
    settings = {"commit": BASE, "provider": "openai", "model": "gpt-5.4-2026-03-05",
                "size": 500, "live": live, "added_sentence": RULE,
                "fixture_sha256": hashlib.sha256((HERE / "cases.json").read_bytes()).hexdigest(),
                "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    report = {"settings": settings, "started_utc": datetime.now(timezone.utc).isoformat(), "trials": []}
    if output.exists():
        report = json.loads(output.read_text())
        if settings != report["settings"]:
            raise ValueError("Choose a fresh output path for these settings")
    seen = {(r["suite"], r["repeat"], r["case"], r["arm"]) for r in report["trials"]}
    with TemporaryDirectory(prefix="openpoke-dispatch-base-") as tmp, ThreadPoolExecutor(max_workers=4) as pool:
        frozen = Path(tmp)
        archive = subprocess.check_output(["git", "-C", str(ROOT), "archive", BASE, "server",
                                          "experiments/routing-decisions/benchmark.py", "experiments/initial-benchmark"])
        subprocess.run(["tar", "-xf", "-", "-C", tmp], input=archive, check=True)
        original = json.loads((frozen / "experiments/initial-benchmark/cases.json").read_text())
        for suite, cases, repeat in [("fresh", FRESH["cases"], 1), ("original", original["cases"], 1),
                                     ("fresh", FRESH["cases"], 2)]:
            for offset in range(0, len(cases), 4):
                for wave in (0, 1):
                    jobs = []
                    for i, case in enumerate(cases[offset:offset + 4], offset):
                        arm = ("control", "candidate")[(i + wave + repeat - 1) % 2]
                        job = (suite, repeat, case["id"], arm)
                        if job not in seen:
                            jobs.append(pool.submit(run_trial, job, env, frozen, live))
                    errors = []
                    for future in jobs:
                        try:
                            row = future.result()
                        except Exception as exc:
                            errors.append(str(exc))
                            continue
                        report["trials"].append(row)
                        pending = output.with_suffix(".tmp")
                        pending.write_text(json.dumps(report, indent=2) + "\n")
                        pending.replace(output)
                        print(len(report["trials"]), row["arm"], row["case"], row["pass"], flush=True)
                    if errors:
                        raise RuntimeError("\n".join(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--output", type=Path)
    group.add_argument("--trial", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trial:
        logging.disable(logging.WARNING)
        child(args.trial, args.live)
    else:
        run(args.output, args.live)
