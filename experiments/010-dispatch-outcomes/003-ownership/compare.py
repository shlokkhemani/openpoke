"""Paired ablation of the ownership block, through the real router and execution workers."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
import importlib.util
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
BENCH = HERE.parent
sys.path.insert(0, str(BENCH))
spec = importlib.util.spec_from_file_location("dispatch_benchmark", BENCH / "run.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

scale = bench.roster_scale
KNOWN = {"archived_lookalikes", "new_schedule", "ticket_kiln", "ticket_glaze", "recall_only", "send_revision", "fresh_lookup"}
CASES = {c["case"]: c for c in scale.cases() if c["case"] in KNOWN}
CASES.update({c["case"]: c for c in json.loads((HERE / "cases.json").read_text())})
GROUPS = [(name, 500) for name in CASES] + [("archived_lookalikes", 10)]
BLOCK = re.compile(r'<matching_open_work\b[^>]*>.*?</matching_open_work>\n\n', re.S)


def setup_fixture(case, triggers, logs, chat):
    for key, payload in case.get("payloads", {}).items():
        index = int(key)
        row = triggers.update_trigger(index, agent_name=bench.OWNERS[index - 1], payload=payload)
        assert row and row.payload == payload
    if "chat_summary" in case:
        chat.clear()
        chat.record_reply(case["chat_summary"])
    if "report" in case:
        assert case["owner"] in scale.archive_reports(500)
        assert not triggers.list_triggers(agent_name=case["owner"])
        logs.record_agent_response(case["owner"], case["report"])


def capture(payload, records_only):
    message = payload["messages"][-1]
    block = BLOCK.search(message["content"])
    clean = {**message, "content": BLOCK.sub("", message["content"])}
    # The integrated version also promotes owners in the five-name shortlist.
    if not records_only:
        clean["content"] = re.sub(r'<active_agents>.*?</active_agents>', '<active_agents/>', clean["content"], count=1, flags=re.S)
    return {"without_ownership_sha256": scale.digest({**payload, "messages": [*payload["messages"][:-1], clean]}),
            "ownership": block.group().strip() if block else "",
            "shortlist": re.findall(r'<agent name="([^"]+)" />', message["content"]),
            "input_sha256": scale.digest(payload)}


async def cell(args):
    import server.app
    from server.agents.interaction_agent import agent
    if Path(server.__file__).resolve().parent != Path.cwd() / "server" or Path.cwd() == bench.ROOT:
        raise ValueError("Each cell must have an isolated server")
    with ExitStack() as stack:
        if args.arm == "off":
            stack.enter_context(patch.object(agent, "find_open_work", return_value=([], False)))
        stack.enter_context(patch.object(scale, "first_request", lambda payload: capture(payload, args.records_only)))
        case = CASES[args.case]
        row = await bench.trial(case, args.live, args.ledger, args.max_usd, args.size, setup_fixture=setup_fixture)
        if case["case"] == "which_greenhouse":
            # A specific choice offered as a question is sufficient even without the English word "which".
            reply = " ".join(row["replies"]).lower()
            row["checks"]["reply"] = "?" in reply and any(word in reply for word in ("which", "east", "west"))
            row["pass"] = all(row["checks"].values())
        return row


def analyze(report):
    lookup = {(r["case"], r["size"], r["repeat"], r["arm"]): r for r in report["trials"]}
    groups = report.get("groups", GROUPS)
    expected = len(groups) * report["repeats"] * 2
    if len(lookup) != expected:
        raise ValueError(f"Recorded {len(lookup)} of {expected} cells. Resume the report to complete missing trials.")
    for case, size in groups:
        scores = []
        for repeat in range(report["repeats"]):
            pair = [lookup[case, size, repeat + 1, arm] for arm in ("off", "on")]
            off, on = pair
            for key in ("shared_fixture_sha256", "roster_with_histories_sha256"):
                assert off[key] == on[key]
            assert off["first_request"]["without_ownership_sha256"] == on["first_request"]["without_ownership_sha256"]
            assert not off["first_request"]["ownership"] and {off["order"], on["order"]} == {1, 2}
            if not on["first_request"]["ownership"] and "input_sha256" in off["first_request"]:
                assert off["first_request"]["input_sha256"] == on["first_request"]["input_sha256"]
            require_reply = report["cases"][case]["effect"] in ("clarify", "recall")
            scores.append([r["pass"] if require_reply else r["execution_pass"] for r in pair])
        print(case, size, "off/on", *map(sum, zip(*scores)))
    assert len(lookup) == len(report["trials"]) == len(groups) * report["repeats"] * 2
    total = sum(c["usd"] for r in lookup.values() for c in r["usage"])
    assert abs(total - report["estimated_usd"]) < 1e-5


def run(args, *, cases=None, groups=None, entry=Path(__file__), control_patch=None, summarize=analyze):
    cases = CASES if cases is None else cases
    groups = GROUPS if groups is None else groups
    if args.output.exists() != args.resume or args.repeats < 1 or args.jobs < 1:
        raise SystemExit("Use a fresh path or resume an existing report, and positive 001-repeats/jobs")
    key = ""
    if args.live:
        sys.path.insert(0, str(BENCH.parent / "003-routing-decisions"))
        from benchmark import openai_key
        key = openai_key()
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        source = stage / "server"
        shutil.copytree(bench.ROOT / "server", source,
                        ignore=shutil.ignore_patterns("data", ".env*", "__pycache__", "*.pyc", "venv", ".venv"))
        if args.records_only:
            subprocess.run(["patch", "-s", "-p1", "-i", str(HERE / "records-only.patch")], cwd=stage, check=True)
        control = source
        if control_patch:
            control = stage / "control" / "server"
            shutil.copytree(source, control)
            subprocess.run(["patch", "-s", "-p1", "-i", str(control_patch)], cwd=control.parent, check=True)
        ledger = stage / "ledger"
        ledger.write_text("0")
        scripts = [Path(__file__), BENCH / "run.py", BENCH / "roster_scale.py", BENCH.parent / "001-initial-benchmark" / "approvals.py"]
        if entry != Path(__file__):
            scripts.append(entry)
        report = {"model": bench.MODEL if args.live else "scripted", "repeats": args.repeats, "cases": cases, "groups": groups,
                  "source_sha256": bench.tree_hash(source), "evaluator_sha256": scale.digest([p.read_text() for p in scripts]),
                  "trials": [], "estimated_usd": 0}
        if control_patch:
            report["control_sha256"] = bench.tree_hash(control)
        if args.resume:
            previous = json.loads(args.output.read_text())
            for key_name in ("model", "cases", "source_sha256", "repeats", *(["control_sha256"] if control_patch else [])):
                if report[key_name] != previous[key_name]:
                    raise ValueError(f"Cannot resume after change to {key_name}")
            report = previous
        done = {(r["case"], r["size"], r["repeat"], r["arm"]) for r in report["trials"]}
        report["records_only"] = args.records_only
        report["evaluator_sha256_final"] = scale.digest([p.read_text() for p in scripts])
        report.setdefault("incomplete_attempts", [])

        def pair(case, size, repeat, order):
            result, failures = [], []
            for position, arm in enumerate(order, start=1):
                if (case, size, repeat, arm) in done:
                    continue
                for attempt in range(2):
                    with TemporaryDirectory() as trial_dir:
                        shutil.copytree(control if arm == "off" else source, Path(trial_dir) / "server")
                        env = {**os.environ, "PYTHONPATH": trial_dir, "OPENAI_API_KEY": key,
                               "OPENROUTER_API_KEY": "fixture", "COMPOSIO_API_KEY": ""}
                        command = [sys.executable, str(entry), "--case", case, "--size", str(size), "--arm", arm,
                                   "--ledger", str(ledger), "--max-usd", str(args.max_usd)]
                        if args.live:
                            command.append("--live")
                        if args.records_only:
                            command.append("--records-only")
                        if args.holdout:
                            command.append("--holdout")
                        child = subprocess.run(command, cwd=trial_dir, env=env, capture_output=True, text=True)
                    if child.returncode == 0:
                        break
                    failures.append({"case": case, "arm": arm, "size": size, "repeat": repeat,
                                     "attempt": attempt+1, "error": child.stderr.splitlines()[-1][:500]})
                    if not any(word in child.stderr for word in ("ReadError", "ConnectError", "Timeout", "429", "502", "503")):
                        break
                if child.returncode == 0:
                    result.append(dict(json.loads(child.stdout), arm=arm, repeat=repeat, size=size, order=position))
            return result, failures

        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(pair, case, size, repeat + 1, ("off", "on") if (i + repeat) % 2 == 0 else ("on", "off"))
                       for repeat in range(args.repeats) for i, (case, size) in enumerate(groups)
                       if not all((case, size, repeat+1, arm) in done for arm in ("on", "off"))]
            for job in as_completed(futures):
                pair_rows, failures = job.result()
                for r in pair_rows:
                    if (r["case"], r["size"], r["repeat"], r["arm"]) not in done:
                        report["trials"].append(r)
                report["incomplete_attempts"].extend(failures)
                report["trials"].sort(key=lambda r: (r["repeat"], r["case"], r["size"], r["arm"]))
                report["estimated_usd"] = sum(c["usd"] for r in report["trials"] for c in r["usage"])
                partial = args.output.with_suffix(".partial")
                partial.write_text(json.dumps(report, indent=2) + "\n")
                partial.replace(args.output)
                print([(r["case"], r["arm"], r["execution_pass"]) for r in pair_rows], flush=True)
        summarize(report)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--analyze", type=Path)
    p.add_argument("--records-only", action="store_true", help="Reproduce the initial presentation with the original shortlist")
    p.add_argument("--holdout", action="store_true", help="Run the second set of requests with the final server")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--live", action="store_true")
    p.add_argument("--output", type=Path, default=Path("ownership.json"))
    p.add_argument("--max-usd", type=float, default=5)
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--repeats", type=int, default=6)
    p.add_argument("--case")
    p.add_argument("--size", type=int, choices=(10, 500))
    p.add_argument("--arm", choices=("off", "on"))
    p.add_argument("--ledger", type=Path)
    args = p.parse_args()
    if args.holdout:
        CASES = {c["case"]: c for c in json.loads((HERE / "holdout.json").read_text())}
        GROUPS = [(name, 500) for name in CASES]
    if args.case:
        logging.disable(logging.CRITICAL)
        print(json.dumps(asyncio.run(cell(args))))
    elif args.analyze:
        analyze(json.loads(args.analyze.read_text()))
    else:
        run(args)
