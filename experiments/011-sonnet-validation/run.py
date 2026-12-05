"""Run OpenPoke's execution evaluators on Sonnet through OpenRouter."""
import argparse
import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import fcntl
from functools import partial
import importlib.util
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
DISPATCH = HERE.parent / "010-dispatch-outcomes"
MODEL = "anthropic/claude-sonnet-4.6"
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
UPSTREAM = "5b5f635935a64ab37884c025d70abb0ed731c094"


async def pace_requests(path):
    # OpenRouter allows 20 Sonnet requests per minute on this account.
    with path.open("a+") as clock:
        fcntl.flock(clock, fcntl.LOCK_EX)
        clock.seek(0)
        now = time.monotonic()
        slot = max(now, float(clock.read() or 0))
        clock.seek(0)
        clock.truncate()
        clock.write(str(slot + 3.3))
    await asyncio.sleep(slot - now)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


work = load("new_work_validation", DISPATCH / "004-new-work/compare.py")
mail = load("mail_validation", DISPATCH / "005-email-followups/compare.py")
ownership = work.paired
bench = work.bench
from approvals import live_key


def read_cases(path):
    return {row["case"]: row for row in json.loads(path.read_text())}


holdout = read_cases(mail.HERE / "holdout.json")
beacons = {k: v for k, v in read_cases(ownership.HERE / "holdout.json").items() if k.startswith("beacon_")}
GROUPS = ([("dispatch", name, size) for name, size in work.GROUPS]
          + [("email", name, 500) for name in mail.CASES] + [("holdout", name, 500) for name in holdout]
          + [("ownership", name, 500) for name in beacons] + [("supplier", name, 500) for name in ("Zephyr", "Mistral")])
BASELINES = {"dispatch": work.HERE / "openai.json", "email": mail.HERE / "verified-openai.json",
             "holdout": mail.HERE / "verified-holdout.json", "ownership": ownership.HERE / "holdout-openai.json",
             "supplier": mail.HERE / "supplier-context-smoke.json"}


def grade(suite, row):
    if suite in ("dispatch", "ownership"):
        return row["execution_pass"]
    if suite == "supplier" and "owner_read" not in row:
        return row["starts"] == ["Supplier / " + row["supplier"]] and bool(row["queries"])
    if "recalled_code" in row:
        return row["preserved_state"] and row["correct_worker"] and row["recalled_code"]
    return row["preserved_state"] and row["owner_read"] and row.get("reported_provider_code", True)


def reference(suite, name, size):
    data = json.loads(BASELINES[suite].read_text())
    rows = [r for r in data["trials"] if r.get("arm") in ("on", "candidate", "with_tiebreak")
            and r.get("case", r.get("supplier")) == name and r.get("size", 500) == size]
    assert rows
    fields = ("fixture",) if "fixture" in rows[0] else ("shared_fixture_sha256", "roster_with_histories_sha256")
    hashes = {key: rows[0][key] for key in fields}
    assert all(all(r[key] == value for key, value in hashes.items()) for r in rows)
    return hashes, sum(grade(suite, r) for r in rows), len(rows)


def analyze(report):
    settings = report["settings"]
    repeats = settings["repeats"]
    groups = [("holdout", "earlier_reference", 500)] if settings.get("upstream") == UPSTREAM else GROUPS
    assert settings["model"] == MODEL and settings["groups"] == [list(g) for g in groups]
    indexed = {(r["suite"], r["case"], r["size"], r["repeat"]): r for r in report["trials"]}
    assert len(indexed) == len(report["trials"]) == len(groups) * repeats, "Incomplete or duplicate trials"
    for suite, name, size in groups:
        hashes, gpt_passes, gpt_trials = reference(suite, name, size)
        rows = [indexed[suite, name, size, rep] for rep in range(1, repeats + 1)]
        for row in rows:
            assert all(row[k] == v for k, v in hashes.items()) and row["passed"] == grade(suite, row)
            assert row["usage"] and all(u["model"] == MODEL for u in row["usage"])
        print(f"{suite:10} {name:20} {size:3}    Sonnet {sum(r['passed'] for r in rows)}/{repeats}"
              f"    saved fork GPT {gpt_passes}/{gpt_trials}")
    ids = []
    for section in ("trials", "errors"):
        calls = [u for r in report[section] for u in r["usage"]]
        ids.extend(u["id"] for u in calls)
        print(f"{section}: {len(report[section])} attempts, {len(calls)} billed calls, "
              f"${sum(u['usd'] for u in calls):.6f}")
    assert all(ids) and len(ids) == len(set(ids)), "Missing or repeated generation IDs"


async def supplier_trial(name, ledger, cap):
    # Recreate both saved suppliers, even when the user follows up about just one.
    owners = ["Supplier / Zephyr", "Supplier / Mistral"]
    names = owners + [f"Supplier / Archive {i:03}" for i in range(494)]
    case = dict(case=name, effect="no_action", owner="Supplier / " + name,
                user="Did that supplier reply?", prior=f"I emailed {name} about the delivery.")
    reads = []

    class Inbox(bench.Mailbox):
        def execute(self, tool, *, user_id, arguments):
            result = super().execute(tool, user_id=user_id, arguments=arguments)
            if tool == "GMAIL_FETCH_EMAILS":
                reads.append(arguments["query"])
            return result

    def setup(case, triggers, logs, chat):
        chat.clear()
        for owner in owners:
            logs.record_request(owner, "Email " + owner.split(" / ")[1] + " about the delivery.")
        chat.record_reply(case["prior"])

    def snapshot(case, roster, logs, chat, mailbox, records, _, size):
        names = roster.get_agents()
        assert len(names) == size == 500
        histories = [(n, logs.load_transcript(n)) for n in names]
        return {"fixture": work.scale.digest([case["user"], chat.load_transcript(), histories, records, mailbox.drafts])}

    with patch.object(bench, "Mailbox", Inbox), patch.object(work.scale, "snapshot", snapshot), patch.object(
        work.scale, "archive_reports", return_value=dict.fromkeys(names, "Message sent.")
    ):
        row = await bench.trial(case, True, ledger, cap, 500, setup)
    row["queries"] = reads
    row["owner_read"] = (row["starts"] == [case["owner"]] and bool(reads) and any(
        t["success"] and t["tool"] == "task_email_search" and t["owner"] == case["owner"] for t in row["observed_tools"]))
    row["preserved_state"] = all(row["checks"][k] for k in ("mailbox", "trigger_state", "new_triggers", "preserved_reminders"))
    return row


async def cell(args):
    import server.app
    if Path(server.__file__).resolve().parent != Path.cwd() / "server" or Path.cwd() == bench.ROOT:
        raise ValueError("Run in an isolated copy of the server")
    suite, name, size = args.cell
    size = int(size)
    fixture, _, _ = reference(suite, name, size)
    transport_bench = mail.bench if suite in ("email", "holdout") else bench
    cancelled_calls = []

    async def completion(client, request, payload, send):
        assert str(request.url) == OPENROUTER
        await pace_requests(args.clock)
        payload.update(model=MODEL, max_tokens=600)
        reserve = ((len(json.dumps(payload).encode()) + 2048) * 3 + 600 * 15) / 1e6
        bench.adjust_ledger(args.ledger, reserve, args.max_usd)
        routed = client.build_request("POST", OPENROUTER, headers={
            "Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"]}, json=payload, timeout=60)
        try:
            response = await send(client, routed)
        except asyncio.CancelledError:
            cancelled_calls.append("OpenRouter request cancelled before a response")
            raise
        data = response.json()
        usage = data.get("usage") or {}
        if usage.get("cost") is not None:
            record = {"provider": data.get("provider"), "model": data.get("model"), "id": data.get("id"),
                      "input": usage["prompt_tokens"], "output": usage["completion_tokens"], "usd": usage["cost"],
                      "finish": (data.get("choices") or [{}])[0].get("finish_reason")}
            message = (data.get("choices") or [{}])[0].get("message") or {}
            functions = [call["function"] for call in message.get("tool_calls") or []]
            record["tools"] = [f["name"] for f in functions]
            record["wait_arguments"] = [f.get("arguments") for f in functions if f["name"] == "wait"]
            with args.calls.open("a") as out:
                out.write(json.dumps(record) + "\n")
            bench.adjust_ledger(args.ledger, record["usd"] - reserve, args.max_usd)
        if response.is_error or data.get("error"):
            if usage.get("cost") is None and response.status_code in (400, 401, 402, 403, 404, 429):
                bench.adjust_ledger(args.ledger, -reserve, args.max_usd)
            error = data.get("error") or {}
            raise RuntimeError(f"OpenRouter {response.status_code}: {error.get('message', 'request failed')}")
        if data.get("model") != MODEL or not data.get("choices") or usage.get("cost") is None:
            raise RuntimeError("Missing OpenRouter completion, expected model, or usage")
        if record["finish"] == "error":
            raise RuntimeError("OpenRouter returned an errored completion")
        return response, record

    common = SimpleNamespace(case=name, size=size, live=True, ledger=args.ledger, max_usd=args.max_usd,
                             arm="on", records_only=False)
    with patch.object(transport_bench, "trial", partial(transport_bench.trial, live_completion=completion)):
        if suite == "dispatch":
            row = await work.cell(common)
        elif suite == "ownership":
            with patch.object(ownership, "CASES", beacons):
                row = await ownership.cell(common)
        elif suite in ("email", "holdout"):
            with patch.object(mail, "CASES", holdout if suite == "holdout" else mail.CASES):
                row = await mail.cell(mail.CASES[name], args.ledger)
        else:
            row = await supplier_trial(name, args.ledger, args.max_usd)
    assert all(row[k] == value for k, value in fixture.items()), "Starting state differs from the saved GPT fixture"
    assert row["usage"] and all(u["model"] == MODEL for u in row["usage"])
    return dict(row, suite=suite, size=size, passed=grade(suite, row), cancelled_calls=cancelled_calls)


def run(args):
    output = args.output.resolve()
    if output.exists() != args.resume or args.repeats < 1 or args.jobs < 1:
        raise ValueError("Use a new output path or resume an existing report with positive counts")
    key = live_key(bench.ROOT)
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        server = stage / "server"
        groups = GROUPS
        if args.upstream_recall:
            groups = [("holdout", "earlier_reference", 500)]
            archive = subprocess.check_output(["git", "archive", UPSTREAM, "server"], cwd=bench.ROOT)
            subprocess.run(["tar", "-xf", "-"], input=archive, cwd=stage, check=True)
        else:
            shutil.copytree(bench.ROOT / "server", server, ignore=shutil.ignore_patterns("data", "__pycache__", "*.pyc", ".env*"))
        settings = {"model": MODEL, "server_sha256": bench.tree_hash(server), "repeats": args.repeats,
                    "groups": [list(g) for g in groups], "max_output_tokens": 600,
                    "references": {k: str(v.relative_to(bench.ROOT)) for k, v in BASELINES.items()}}
        if args.upstream_recall:
            settings["upstream"] = UPSTREAM
        report = json.loads(output.read_text()) if args.resume else {"settings": settings, "trials": [], "errors": []}
        assert settings == report["settings"]
        ledger = output.with_suffix(".ledger")
        if args.resume and not ledger.exists():
            raise ValueError("The spend ledger is required to resume")
        if not args.resume:
            with ledger.open("x") as out:
                out.write("0")
        done = {(r["suite"], r["case"], r["size"], r["repeat"]) for r in report["trials"]}
        jobs = [(suite, name, size, repeat) for repeat in range(1, args.repeats + 1)
                for suite, name, size in groups if (suite, name, size, repeat) not in done]
        env = {**os.environ, "OPENROUTER_API_KEY": key, "COMPOSIO_API_KEY": "", "OPENAI_API_KEY": ""}

        def one(job):
            suite, name, size, repeat = job
            with TemporaryDirectory() as tmp_cell:
                directory = Path(tmp_cell)
                shutil.copytree(server, directory / "server")
                journal = directory / "completed-calls.jsonl"
                command = [sys.executable, str(Path(__file__).resolve()), "--cell", suite, name, str(size),
                           "--ledger", str(ledger), "--max-usd", str(args.max_usd), "--calls", str(journal),
                           "--clock", str(stage / "rate-limit")]
                proc = subprocess.run(command, cwd=directory, env={**env, "PYTHONPATH": tmp_cell},
                                      capture_output=True, text=True)
                if proc.returncode:
                    usage = [json.loads(s) for s in journal.read_text().splitlines()] if journal.exists() else []
                    return "errors", dict(suite=suite, case=name, size=size, repeat=repeat,
                                          error=proc.stderr.strip().splitlines()[-1][:800], usage=usage)
                return "trials", dict(json.loads(proc.stdout), repeat=repeat)

        def save():
            partial_path = output.with_suffix(".partial")
            partial_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            partial_path.replace(output)

        save()
        # Finish and checkpoint each repetition before running another.
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for rep in range(1, args.repeats + 1):
                for kind, row in pool.map(one, [j for j in jobs if j[-1] == rep]):
                    report[kind].append(row)
                    save()
                    print(rep, row["suite"], row["case"], row.get("passed", row.get("error")), flush=True)
                if len(report["trials"]) < rep * len(groups):
                    raise SystemExit("Incomplete round. Inspect errors and resume the missing trials.")
        counts = Counter(r["suite"] for r in report["trials"] if r["passed"])
        print("Passed", dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--analyze", type=Path, help="Verify a finished report offline and print both scores")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--max-usd", type=float, default=8)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--upstream-recall", action="store_true", help="Replay the chat reference on upstream OpenPoke")
    parser.add_argument("--cell", nargs=3)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--calls", type=Path)
    parser.add_argument("--clock", type=Path)
    args = parser.parse_args()
    if args.analyze:
        analyze(json.loads(args.analyze.read_text()))
    elif args.cell:
        logging.disable(logging.CRITICAL)
        print(json.dumps(asyncio.run(cell(args))))
    elif args.output:
        run(args)
    else:
        parser.error("Supply --output for a live validation")
