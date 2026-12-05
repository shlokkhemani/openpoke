"""Run the isolated worker-start experiment. No external worker tools are invoked."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = "151c81ca9598d33b2c0c5e3701cd0f9e982f9d6f"
STARTED = "I’m working on your request now."
FRESH_PATH = HERE.parent / "007-same-turn-dispatch/cases.json"
FRESH = json.loads(FRESH_PATH.read_text())
sys.path.insert(0, str(HERE.parent / "003-routing-decisions"))
import benchmark


def server_copy(dest, candidate):
    dest.mkdir()
    archive = subprocess.check_output(["git", "-C", ROOT, "archive", BASE, "server"])
    subprocess.run(["tar", "-xf", "-", "-C", dest], input=archive, check=True)
    if candidate:
        subprocess.run(["git", "apply", str(HERE / "candidate.patch")], cwd=dest, check=True)


def trial(case_id, candidate):
    from server.agents.execution_agent.agent import ExecutionAgent
    from server.agents.execution_agent.runtime import ExecutionAgentRuntime
    from server.agents.interaction_agent.tools import _EXECUTION_BATCH_MANAGER as manager
    from server.services.conversation.log import ConversationLog

    events = []
    record = ConversationLog.record_reply
    prepare = ExecutionAgent.build_system_prompt_with_history

    def recording(log, message):
        record(log, message)
        events.append({"event": "reply", "text": message})

    def preparing(agent):
        prompt = prepare(agent)
        events.append({"event": "worker_ready", "name": agent.name})
        return prompt

    fresh = next((c for c in FRESH["cases"] if c["id"] == case_id), None)
    case = fresh or next(c for c in benchmark.DATA["cases"] if c["id"] == case_id)
    with ExitStack() as stack:
        if fresh:
            spec = importlib.util.spec_from_file_location("previous_dispatch", HERE.parent / "007-same-turn-dispatch/run.py")
            previous = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(previous)
            original_grade = benchmark.grade
            stack.enter_context(patch.object(benchmark, "grade", lambda c,h,r: previous.fresh_grade(c,h,r,original_grade)))
            benchmark.DATA["agents"].update(FRESH["agents"])
        stack.enter_context(patch.object(ConversationLog, "record_reply", recording))
        stack.enter_context(patch.object(ExecutionAgent, "build_system_prompt_with_history", preparing))
        stack.enter_context(patch.object(ExecutionAgentRuntime, "_make_llm_call", AsyncMock(return_value={
            "choices": [{"message": {"role": "assistant", "content": "Fixture worker result."}}]})))
        stack.enter_context(patch.object(manager, "_dispatch_to_interaction_agent", AsyncMock()))
        row = asyncio.run(benchmark.trial(case, 500, True, "openai", worker_execute=manager.execute_agent))
    if events[0] != {"event": "reply", "text": case["prior"]}:
        raise ValueError("Could not separate the fixture history")
    events = events[1:]
    ready = [e["name"] for e in events if e["event"] == "worker_ready"]
    if sorted(ready) != sorted(h["name"] for h in row["handoffs"]):
        raise ValueError("Workers did not enter execution")
    if candidate:
        status = [i for i,e in enumerate(events) if e.get("text") == STARTED]
        if len(status) != int(bool(ready)) or (status and not any(
                e["event"] == "worker_ready" for e in events[:status[0]])):
            raise ValueError("Start status inconsistent with worker events")
    return {**row, "events": events, "arm": "candidate" if candidate else "control",
            "suite": "fresh" if fresh else "original"}


def child(source, arm, case, key):
    with TemporaryDirectory(prefix="openpoke-start-turn-") as tmp:
        shutil.copytree(source / "server", Path(tmp) / "server")
        env = {**os.environ, "PYTHONPATH": tmp, "OPENAI_API_KEY": key, "OPENROUTER_API_KEY": "unused",
               "COMPOSIO_API_KEY": ""}
        argv = [sys.executable, str(HERE / "run.py"), "--trial", case]
        if arm == "candidate":
            argv.append("--candidate")
        proc = subprocess.run(argv, cwd=tmp, env=env, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(f"{arm}/{case}: {proc.stderr[-1800:]}")
        return json.loads(proc.stdout)


def live(output):
    key = benchmark.openai_key()
    inputs = [HERE / "candidate.patch", HERE / "run.py", Path(benchmark.__file__), FRESH_PATH,
              HERE.parent / "007-same-turn-dispatch/run.py", benchmark.FIXTURE, benchmark.INITIAL / "run.py"]
    settings = {"base": BASE, "model": benchmark.MODELS["openai"], "provider": "openai",
                "sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}}
    report = {"settings": settings, "started_utc": datetime.now(timezone.utc).isoformat(), "trials": []}
    if output.exists():
        report = json.loads(output.read_text())
        if report["settings"] != settings:
            raise ValueError("Use a fresh output file")
    seen = {(r["arm"], r["case"]) for r in report["trials"]}
    cases = [c["id"] for c in benchmark.DATA["cases"] + FRESH["cases"]]
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=4) as pool:
        paths = {arm: Path(tmp) / arm for arm in ("control", "candidate")}
        for arm, path in paths.items():
            server_copy(path, arm == "candidate")
        for offset in range(0, len(cases), 4):
            for wave in range(2):
                jobs = []
                for i, case in enumerate(cases[offset:offset+4], offset):
                    arm = ("control", "candidate")[(i + wave) % 2]
                    if (arm, case) not in seen:
                        jobs.append(pool.submit(child, paths[arm], arm, case, key))
                failures = []
                for job in jobs:
                    try:
                        row = job.result()
                    except Exception as exc:
                        failures.append(str(exc))
                        continue
                    report["trials"].append(row)
                    pending = output.with_suffix(".tmp")
                    pending.write_text(json.dumps(report, indent=2) + "\n")
                    pending.replace(output)
                    print(len(report["trials"]), row["arm"], row["case"], row["pass"], flush=True)
                if failures:
                    raise RuntimeError("\n".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--live-output", type=Path)
    group.add_argument("--trial", help=argparse.SUPPRESS)
    group.add_argument("--offline", action="store_true")
    parser.add_argument("--candidate", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trial:
        logging.disable(logging.WARNING)
        print(json.dumps(trial(args.trial, args.candidate)))
    elif args.offline:
        for arm in ("control", "candidate"):
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / arm
                server_copy(path, arm == "candidate")
                subprocess.run([sys.executable, str(HERE / "test_events.py"), arm], check=True, cwd=path,
                               env={**os.environ, "PYTHONPATH": str(path), "OPENROUTER_API_KEY": "unused",
                                    "OPENAI_API_KEY": "", "COMPOSIO_API_KEY": ""})
    else:
        live(args.live_output)
