"""Compare actual email worker starts on upstream, the reviewed commit and this checkout."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import importlib.util
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
spec = importlib.util.spec_from_file_location("dispatch_benchmark", HERE.parent / "run.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

scale = bench.roster_scale
CASES = {c["case"]: c for c in json.loads((HERE / "cases.json").read_text())}
REVISIONS = {"upstream": "5b5f635935a64ab37884c025d70abb0ed731c094",
             "reviewed": "7365ffcb0358aa1674779dc291d91516c822f027"}
STOCK = ("No reply yet.", "Nobody got back to me.", "Still no word about the permit.",
         "Checked whether the printer replied.", "Filed the paperwork.")


def archive_reports(size):
    reports = {case["owner"]: case["report"] for case in CASES.values()}
    for i in range(size - len(bench.OWNERS) - len(reports)):
        reports[f"Closed project {i:03}"] = STOCK[i % len(STOCK)]
    return reports


def snapshot(case, roster, logs, chat, mailbox, records, owners, size):
    names = roster.get_agents()
    assert len(names) == size and len(chat.to_chat_messages()) == int("prior" in case)
    histories = [(name, logs.load_transcript(name)) for name in names]
    world = [case["user"], histories, chat.load_transcript(), records, mailbox.drafts]
    if "provider_code" in case:
        world.append(case["provider_code"])
    return {"fixture": scale.digest(world)}


async def cell(case, ledger):
    import server.app
    if Path(server.__file__).resolve().parent != Path.cwd() / "server" or Path.cwd() == bench.ROOT:
        raise ValueError("An isolated server copy is required")
    reads = []
    offered = []

    class Inbox(bench.Mailbox):
        def execute(self, tool, *, user_id, arguments):
            result = super().execute(tool, user_id=user_id, arguments=arguments)
            if tool == "GMAIL_FETCH_EMAILS":
                query = arguments.get("query", "").casefold()
                reads.append(query)
                if case.get("provider_code") and any(word in query for word in ("workshop", "sana", "estimate")):
                    code = case["provider_code"]
                    result["data"]["messages"] = [{"id": "quotation-inbox", "threadId": "quotation",
                        "messageTimestamp": "2026-12-05T06:00:00Z", "sender": "Sana <sana@example.invalid>",
                        "to": "user@example.invalid", "subject": "Re: Workshop estimate",
                        "textBody": f"Our workshop estimate number is {code}.", "labelIds": ["INBOX"]}]
                    offered.append(code)
            return result

    def setup(case, triggers, logs, chat):
        chat.clear()
        if case.get("prior"):
            chat.record_user_message(case["prior"])
        for owner, task in dict((c["owner"], c["assignment"]) for c in CASES.values()).items():
            logs.record_request(owner, task)

    with ExitStack() as stack:
        stack.enter_context(patch.object(scale, "archive_reports", archive_reports))
        stack.enter_context(patch.object(scale, "snapshot", snapshot))
        stack.enter_context(patch.object(bench, "Mailbox", Inbox))
        row = await bench.trial(dict(case, effect="no_action"), True, ledger, 8, 500, setup,
                                publication_evidence=lambda *_: {"offered": list(offered)})
    listing = row["first_request"]["shortlist"]
    owner = case["owner"]
    correct = row["starts"] == ([] if "recall_code" in case else [owner])
    searched = any(t["owner"] == owner and t["tool"] == "task_email_search" and t["success"]
                   for t in row["observed_tools"])
    checks = {}
    if "provider_code" in case:
        code = case["provider_code"]
        claims = [event for event in row["publications"] if code in event["text"]]
        checks["reported_provider_code"] = bool(claims) and all(code in event["offered"] for event in claims)
    if "recall_code" in case:
        checks["recalled_code"] = any(case["recall_code"] in reply for reply in row["replies"]) and not reads
    return {**checks, "case": case["case"], "fixture": row["fixture"], "shown": len(listing), "owner_shown": owner in listing,
            "shortlist": listing if len(listing) <= 5 else None, "starts": row["starts"], "correct_worker": correct,
            "owner_read": correct and searched and bool(reads), "queries": reads,
            "preserved_state": all(row["checks"][key] for key in ("mailbox", "trigger_state", "new_triggers")),
            "replies": row["replies"], "usage": row["usage"]}


def compare(output, repeats, holdout, ranking_only, verify_against, resume):
    if output.exists() != resume or repeats < 1:
        raise ValueError("Use a fresh path or resume an existing run, with a positive repeat count")
    sys.path.insert(0, str(bench.HERE.parent / "003-routing-decisions"))
    from benchmark import openai_key
    key = openai_key()
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        previous = json.loads(verify_against.read_text()) if verify_against else None
        revisions = {} if previous else REVISIONS
        fixtures = {}
        if previous:
            assert previous["cases"] == CASES and previous["model"] == bench.MODEL
            fixtures = {(r["case"], r["repeat"]): r["fixture"] for r in previous["trials"] if r["arm"] == "candidate"}
        for arm, ref in revisions.items():
            (stage / arm).mkdir()
            archive = subprocess.check_output(["git", "archive", ref, "server"], cwd=bench.ROOT)
            subprocess.run(["tar", "-xf", "-", "-C", str(stage / arm)], input=archive, check=True)
        ignore = shutil.ignore_patterns("data", ".env*", "__pycache__", "*.pyc", "venv", ".venv")
        shutil.copytree(bench.ROOT / "server", stage / "candidate" / "server", ignore=ignore)
        if ranking_only:
            prompt = Path("server/agents/interaction_agent/system_prompt.md")
            (stage / "candidate" / prompt).write_bytes(subprocess.check_output(
                ["git", "show", f"{REVISIONS['reviewed']}:{prompt}"], cwd=bench.ROOT))
        arms = [*revisions, "candidate"]
        ledger = stage / "ledger"
        ledger.write_text("0")
        report = {"model": bench.MODEL, "source_sha256": {a: bench.tree_hash(stage / a / "server") for a in arms},
                  "revisions": revisions, "cases": CASES, "repeats": repeats, "ranking_only": ranking_only,
                  "evaluator_sha256": scale.digest([Path(p).read_text() for p in
                      (__file__, bench.__file__, scale.__file__, bench.HERE.parent / "001-initial-benchmark/approvals.py")]),
                  "trials": []}
        if resume:
            saved = json.loads(output.read_text())
            for field in ("model", "source_sha256", "revisions", "cases", "repeats", "ranking_only"):
                assert saved[field] == report[field], field
            report = saved
            ledger.write_text(str(report["estimated_usd"]))
        completed = {(r["case"], r["repeat"], r["arm"]): r for r in report["trials"]}

        def run_group(job):
            case, repeat, offset = job
            rows = []
            for arm in arms[offset:] + arms[:offset]:
                if (case, repeat, arm) in completed:
                    rows.append(completed[case, repeat, arm])
                    continue
                with TemporaryDirectory() as tmp_cell:
                    shutil.copytree(stage / arm / "server", Path(tmp_cell) / "server")
                    env = {**os.environ, "PYTHONPATH": tmp_cell, "OPENAI_API_KEY": key,
                           "OPENROUTER_API_KEY": "fixture", "COMPOSIO_API_KEY": ""}
                    cmd = [sys.executable, str(Path(__file__).resolve()), "--cell", case, "--ledger", str(ledger)]
                    if holdout:
                        cmd.append("--holdout")
                    child = subprocess.run(cmd, cwd=tmp_cell, env=env, capture_output=True, text=True)
                    if child.returncode:
                        return rows, child.stderr.splitlines()[-1][:600]
                    rows.append(dict(json.loads(child.stdout), arm=arm, repeat=repeat, order=len(rows) + 1))
            assert len({r["fixture"] for r in rows}) == 1
            if previous:
                assert rows[0]["fixture"] == fixtures[case, repeat]
            return rows, None

        jobs = [(name, rep + 1, (idx + rep) % len(arms)) for rep in range(repeats) for idx, name in enumerate(CASES)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for rows, error in pool.map(run_group, jobs):
                if error:
                    report.setdefault("incomplete_attempts", []).append(error)
                report["trials"].extend(r for r in rows if (r["case"], r["repeat"], r["arm"]) not in completed)
                report["estimated_usd"] = sum(u["usd"] for r in report["trials"] for u in r["usage"])
                partial = output.with_suffix(".partial")
                partial.write_text(json.dumps(report, indent=2) + "\n")
                partial.replace(output)
                print([(r["case"], r["arm"], r["starts"], r["owner_read"]) for r in rows], flush=True)
        if len(report["trials"]) != len(jobs) * len(arms):
            raise SystemExit("Incomplete trials. Inspect incomplete_attempts and resume the run.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--cell")
    parser.add_argument("--holdout", action="store_true")
    parser.add_argument("--ranking-only", action="store_true", help="Evaluate the ranking with the reviewed router prompt")
    parser.add_argument("--verify-against", type=Path, help="Rerun just this checkout against recorded fixture hashes")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--ledger", type=Path)
    args = parser.parse_args()
    if args.holdout:
        CASES = {c["case"]: c for c in json.loads((HERE / "holdout.json").read_text())}
    if args.cell:
        logging.disable(logging.CRITICAL)
        print(json.dumps(asyncio.run(cell(CASES[args.cell], args.ledger))))
    elif args.output:
        compare(args.output, args.repeats, args.holdout, args.ranking_only, args.verify_against, args.resume)
    else:
        parser.error("Supply --output for the live comparison")
