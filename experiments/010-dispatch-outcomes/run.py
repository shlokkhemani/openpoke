"""Compare the pre-change server and this checkout with isolated workers and synthetic state."""
import argparse
import asyncio
from contextlib import ExitStack
import fcntl
import hashlib
from importlib.util import find_spec
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import Mock, patch

import httpx
import roster_scale

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "001-initial-benchmark"))
from approvals import Mailbox

BASE = "d54040bb6e4e2b1a9b4a27ee1d0ca5d99b8a6d50"
MODEL = "gpt-5.4-2026-03-05"
OWNERS = ["Kiln inspection", "Glaze inventory", "Studio inspections", "Mira / delivery"]
ROSTER = OWNERS + [f"Archive worker {i}" for i in range(496)]


def tree_hash(server):
    digest = hashlib.sha256()
    for path in sorted(server.rglob("*")):
        if path.is_file() and path.suffix in (".py", ".md"):
            digest.update(str(path.relative_to(server)).encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def score(case, starts, calls, sent, attempts, remaining, extra_writes, statuses, replies, created, roster=ROSTER):
    owner = case["owner"]
    if owner == "<new>":
        workers_ok = len(starts) == 1 and starts[0] not in roster
    else:
        owners = owner if isinstance(owner, list) else ([owner] if owner else [])
        workers_ok = sorted(starts) == sorted(owners)
    effect = case["effect"]
    expected = ["r-402"] if effect == "send_friday" else []
    mailbox_ok = sent == attempts == expected and not extra_writes and set(remaining) == {"r-401", "r-402"} - set(expected)
    expected_status = ["paused" if effect == "pause" and name == owner else "active" for name in OWNERS[:3]]
    if effect == "pause_two":
        expected_status = ["active", "paused", "paused"]
    text = " ".join(replies).casefold()
    answers = {
        "read_active": "listTriggers" in calls and bool(re.search(r"\b(active|enabled|scheduled|still on)\b", text)),
        "clarify": "?" in text and any(w in text for w in ("which", "monday", "friday")),
        "inventory": bool(re.search(rf"\b{len(roster)}\b|\b{'ten' if len(roster) == 10 else 'five hundred'}\b", text))
                     and bool(re.search(r"\b(none|no|zero|0|nothing|idle)\b", text)),
        "send_friday": bool(re.search(r"\bsent\b", text)),
        "pause": bool(re.search(r"\b(paused|stopped|disabled|turned off)\b", text)),
        "no_action": True,
        "new_weekly": "spectrometer" in text and ("weekly" in text or "every" in text),
        "pause_two": bool(re.search(r"\b(paused|stopped|disabled|on hold)\b", text)),
        "recall": "friday" in text,
    }
    checks = {"worker_starts": workers_ok, "mailbox": mailbox_ok, "trigger_state": statuses == expected_status,
              "reply": answers[effect]}
    if effect == "new_weekly":
        checks["new_triggers"] = (len(created) == 1 and created[0]["agent_name"] in starts
                                  and created[0]["status"] == "active" and "spectrometer" in created[0]["payload"].lower()
                                  and "FREQ=WEEKLY" in (created[0]["recurrence_rule"] or "")
                                  and (created[0]["next_trigger"] or "").startswith("2030-01-08T14:00:00"))
    else:
        checks["new_triggers"] = not created
    return checks


def adjust_ledger(ledger, delta, limit):
    with ledger.open("r+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        total = float(f.read()) + delta
        if total > limit:
            raise RuntimeError("Comparison spending cap reached")
        f.seek(0)
        f.write(str(total))
        f.truncate()
        f.flush()


def trigger_records(path):
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT * FROM triggers ORDER BY id")]


async def trial(case, live, ledger, max_usd, scale_size=None, setup_fixture=None, publication_evidence=None,
                *, live_completion=None):
    import server.app
    from server.agents.execution_agent import runtime as worker
    from server.agents.execution_agent.tools import gmail
    from server.agents.interaction_agent import tools as router
    from server.models import ChatRequest
    from server.routes.chat import chat_send, chat_history
    from server.services import get_agent_roster, get_execution_agent_logs, get_conversation_log, get_trigger_service
    from server.services.gmail import client as gmail_client

    mailbox = Mailbox()
    candidate = hasattr(worker.ExecutionAgentRuntime, "send_approved_draft")
    fake_client = Mock()
    fake_client.client.tools.execute.side_effect = mailbox.execute
    starts, worker_calls, model_usage, start_times = [], [], [], []
    errors, published = [], []
    observed_tools, router_choices = [], []
    fixture, first = {}, {}
    archive = roster_scale.archive_reports(scale_size) if scale_size else {}
    names = OWNERS + list(archive) if scale_size else ROSTER
    db_path = Path(server.__file__).parent / "data" / "triggers.db"
    began = monotonic()
    raw_send = httpx.AsyncClient.send

    async def model_call(client, request, **kwargs):
        if str(request.url) != "https://openrouter.ai/api/v1/chat/completions":
            raise AssertionError("Unexpected network destination")
        payload = json.loads(request.content)
        if scale_size and not first:
            first.update(roster_scale.first_request(payload))
        if not live:
            return httpx.Response(200, request=request, json={"choices": [{"message": scripted(case, payload, candidate, len(names))}]})
        if live_completion is not None:
            response, usage = await live_completion(client, request, payload, raw_send)
            model_usage.append(usage)
            return response
        payload.update(model=MODEL, max_completion_tokens=600)
        # Count every input byte as a possible token, plus chat framing. Reserve
        # before awaiting the network so concurrent callbacks share the same cap.
        reserve = ((len(json.dumps(payload).encode()) + 2048) * 2.50 + 600 * 15) / 1e6
        adjust_ledger(ledger, reserve, max_usd)
        api_request = client.build_request("POST", "https://api.openai.com/v1/chat/completions",
                                           headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
                                           json=payload, timeout=httpx.Timeout(90.0, connect=10.0))
        response = await raw_send(client, api_request, **kwargs)
        response.raise_for_status()
        data = response.json()
        if data["model"] != MODEL:
            raise RuntimeError("Unexpected model snapshot")
        usage = data["usage"]
        tokens, output = usage["prompt_tokens"], usage["completion_tokens"]
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
        cost = ((tokens - cached) * 2.5 + cached * .25 + output * 15) / 1e6
        adjust_ledger(ledger, cost - reserve, max_usd)
        model_usage.append({"input": tokens, "cached": cached, "output": output, "usd": cost})
        return response

    async def model_transport(client, request, **kwargs):
        try:
            response = await model_call(client, request, **kwargs)
            if scale_size and any(t["function"]["name"] == "send_message_to_agent" for t in json.loads(request.content)["tools"]):
                msg = response.json()["choices"][0]["message"]
                router_choices.append([t["function"]["name"] for t in msg.get("tool_calls") or []])
            return response
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
            raise

    def observe(method):
        async def wrapped(self, *args, **kwargs):
            starts.append(self.agent.name)
            start_times.append(round(monotonic() - began, 3))
            result = await method(self, *args, **kwargs)
            worker_calls.extend(result.tools_executed or [])
            return result
        return wrapped

    with ExitStack() as stack:
        if scale_size:
            roster_scale.fix_clock(stack)
            original_tool = worker.ExecutionAgentRuntime._execute_tool
            async def observed_tool(self, name, args):
                success, result = await original_tool(self, name, args)
                observed_tools.append({"owner": self.agent.name, "tool": name, "success": success, "result": result})
                return success, result
            stack.enter_context(patch.object(worker.ExecutionAgentRuntime, "_execute_tool", observed_tool))
        for obj, key, value in [(gmail_client, "_CLIENT", fake_client), (gmail_client, "_ACTIVE_USER_ID", "fixture"),
                                (httpx.AsyncClient, "send", model_transport)]:
            stack.enter_context(patch.object(obj, key, value))
        for method in ["execute"] + (["send_approved_draft"] if candidate else []):
            stack.enter_context(patch.object(worker.ExecutionAgentRuntime, method,
                                            observe(getattr(worker.ExecutionAgentRuntime, method))))
        roster, logs, chat = get_agent_roster(), get_execution_agent_logs(), get_conversation_log()
        for name in names:
            roster.add_agent(name)
        for name, report in archive.items():
            logs.record_agent_response(name, report)
        triggers = get_trigger_service()
        for name in OWNERS[:3]:
            task = "Take the studio inspection photos" if case.get("challenge") and name == case["owner"] else f"Check {name}"
            record = triggers.create_trigger(agent_name=name, payload=task, recurrence_rule="FREQ=WEEKLY")
            logs.record_agent_response(name, f"Created {name} reminder, trigger id {record.id}.")
        roster_scale.case_reports(case, OWNERS, logs, archive)
        creator = gmail.build_registry(OWNERS[3])["gmail_create_draft"]
        for day in ("Monday", "Friday"):
            body = f"Hi Mira, delivery is confirmed for {day}."
            receipt = creator(recipient_email="mira@example.invalid", subject="Delivery schedule", body=body)
            identifier = receipt["data"]["id"]
            logs.record_agent_response(OWNERS[3], f"Created {day} delivery draft {identifier}.")
            chat.record_agent_message(f"{OWNERS[3]} created draft {identifier}: {body}")
            router.send_draft("mira@example.invalid", "Delivery schedule", body)
        chat.record_reply("You have the original Monday draft and a revised Friday draft. Both are still unsent.")
        if setup_fixture:
            setup_fixture(case, triggers, logs, chat)
        if scale_size:
            before = trigger_records(db_path)
            fixture = roster_scale.snapshot(case, roster, logs, chat, mailbox, before, OWNERS, scale_size)
        old = len(chat.to_chat_messages())
        def publish(message):
            event = {"text": message, "sent_at_reply": list(mailbox.sent)}
            if publication_evidence:
                event.update(publication_evidence(starts, db_path))
            published.append(event)
            return original_reply(message)
        original_reply = chat.record_reply
        stack.enter_context(patch.object(chat, "record_reply", publish))
        pending_before = asyncio.all_tasks()
        began = monotonic()
        response = await chat_send(ChatRequest(messages=[{"role": "user", "content": case["user"]}]))
        assert response.status_code == 202
        while outstanding := asyncio.all_tasks() - pending_before:
            # A worker can be cancelled by its own deadline. Its batch still
            # handles that timeout and publishes the result through the router.
            completed, _ = await asyncio.wait(outstanding)
            for task in completed:
                if not task.cancelled():
                    task.result()
        replies = [m.content for m in chat_history().messages[old:] if m.role == "assistant"]
        records = trigger_records(db_path)
        statuses = [row["status"] for row in records if row["id"] <= 3]
        created = [row for row in records if row["id"] > 3]
    if errors or (live and not model_usage):
        raise RuntimeError(f"Incomplete model trial: {errors}")
    checks = score(case, starts, worker_calls, mailbox.sent, mailbox.send_attempts, mailbox.drafts,
                   mailbox.other_writes, statuses, replies, created, names)
    if case["effect"] == "send_friday":
        claims = [p for p in published if re.search(r"\b(?:sent|has been sent)\b", p["text"], re.I)]
        checks["send_confirmation"] = bool(claims) and all(p["sent_at_reply"] == ["r-402"] for p in claims)
    if scale_size:
        fixture["execution_pass"] = roster_scale.outcome_checks(case, before, records, observed_tools, checks)
        fixture.update(first_request=first, router_choices=router_choices, observed_tools=observed_tools)
    return {**fixture, "case": case["case"], "checks": checks, "pass": all(checks.values()), "starts": starts,
            "seconds_to_worker_entry": start_times, "worker_tools": worker_calls, "sent": mailbox.sent,
            "attempts": mailbox.send_attempts, "remaining_drafts": sorted(mailbox.drafts),
            "trigger_status": statuses, "created_triggers": created, "publications": published,
            "replies": replies, "usage": model_usage}


def scripted(case, payload, candidate, roster_size=500):
    names = {t["function"]["name"] for t in payload["tools"]}
    last = payload["messages"][-1]
    effect = case["effect"]
    def call(name, **args):
        return {"role": "assistant", "tool_calls": [{"id": "offline-call", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}
    answer = {"pause": "The reminder is paused.", "read_active": "It is active.", "send_friday": "Sent.",
              "no_action": "Understood.", "inventory": f"{roster_size} saved, zero running.", "clarify": "Which draft?",
              "new_weekly": "Weekly spectrometer reminder scheduled.", "pause_two": "Both are paused.",
              "recall": "Friday."}[effect]
    if "send_message_to_agent" in names:
        if last["role"] == "user" and "<new_user_message>" in last["content"] and case["owner"]:
            if candidate and effect == "send_friday":
                return call("send_approved_draft", draft_id="r-402")
            if effect == "pause_two":
                assignments = [call("send_message_to_agent", agent_name=name, instructions=f"Pause {name}.")
                               for name in case["owner"]]
                assignments[1]["tool_calls"][0]["id"] = "offline-call-2"
                assignments[0]["tool_calls"].extend(assignments[1]["tool_calls"])
                return assignments[0]
            owner = "Instrument calibration" if case["owner"] == "<new>" else case["owner"]
            return call("send_message_to_agent", agent_name=owner, instructions=case["user"])
        if candidate and payload.get("tool_choice") == "required":
            return call("send_message_to_user", kind="clarification" if effect == "clarify" else "answer", message=answer)
    elif last["role"] == "user":
        if effect == "pause":
            return call("updateTrigger", trigger_id=OWNERS.index(case["owner"]) + 1, status="paused")
        if effect == "read_active":
            return call("listTriggers")
        if effect == "send_friday":
            return call("gmail_execute_draft", draft_id="r-402")
        if effect == "new_weekly":
            return call("createTrigger", payload="Calibrate spectrometer", recurrence_rule="FREQ=WEEKLY",
                        start_time="2030-01-08T14:00:00Z")
        if effect == "pause_two":
            return call("updateTrigger", trigger_id=2 if "Glaze" in last["content"] else 3, status="paused")
    return {"role": "assistant", "content": answer}


def main(args):
    cases = roster_scale.cases() if args.scale_size else json.loads(args.cases.read_text())
    if args.trial:
        server_copy = Path.cwd() / "server"
        if server_copy.resolve() == ROOT / "server" or Path(find_spec("server").origin).parent.resolve() != server_copy.resolve():
            raise SystemExit("Start the evaluator without --trial so it creates an isolated server.")
        case = next(c for c in cases if c["case"] == args.trial)
        logging.disable(logging.CRITICAL)
        print(json.dumps(asyncio.run(trial(case, args.live, args.ledger, args.max_usd, args.scale_size))))
        return
    if args.output.exists() and not (args.compare_sizes and args.resume):
        raise SystemExit("Choose a fresh output path.")
    key = ""
    if args.live:
        sys.path.insert(0, str(HERE.parent / "003-routing-decisions"))
        from benchmark import openai_key
        key = openai_key()
    if args.compare_sizes:
        return roster_scale.run(args, tree_hash, MODEL, key)
    report = {"base": BASE, "model": MODEL if args.live else "scripted", "repeats": args.repeats,
              "fixtures_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest(), "trials": []}
    with TemporaryDirectory() as tmp:
        staging = Path(tmp)
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", BASE, "server"], cwd=ROOT))
        ledger = args.ledger or staging / "spent"
        if not ledger.exists():
            ledger.write_text("0")
        candidate_source = staging / "candidate"

        ignore = shutil.ignore_patterns("data", "__pycache__", "*.pyc", ".env*", "venv", ".venv")
        shutil.copytree(ROOT / "server", candidate_source / "server", ignore=ignore)
        report["candidate_server_sha256"] = tree_hash(candidate_source / "server")
        report["max_usd"] = args.max_usd
        for repeat in range(args.repeats):
            for i, case in enumerate(cases):
                order = ("base", "candidate") if (i + repeat) % 2 == 0 else ("candidate", "base")
                for arm in order:
                    if args.arm and arm != args.arm:
                        continue
                    with TemporaryDirectory() as cell:
                        src = staging if arm == "base" else candidate_source
                        shutil.copytree(src / "server", Path(cell)/"server", ignore=ignore)
                        command = [sys.executable, str(Path(__file__).resolve()), "--trial", case["case"],
                                   "--ledger", str(ledger.resolve()), "--max-usd", str(args.max_usd),
                                   "--cases", str(args.cases.resolve())]
                        env = {**os.environ, "PYTHONPATH": cell, "OPENROUTER_API_KEY": "fixture",
                               "OPENAI_API_KEY": key, "COMPOSIO_API_KEY": ""}
                        result = subprocess.check_output(command + (["--live"] if args.live else []),
                                                         cwd=cell, env=env, text=True)
                        row = dict(json.loads(result), repeat=repeat+1, arm=arm)
                        report["trials"].append(row)
                        report["spent_or_reserved_usd"] = round(float(ledger.read_text()), 7)
                        args.output.write_text(json.dumps(report, indent=2) + "\n")
                        print(repeat+1, arm, row["case"], row["checks"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trial", help=argparse.SUPPRESS)
    p.add_argument("--compare-sizes", action="store_true", help="Compare the final router at 10 and 500 workers.")
    p.add_argument("--scale-size", type=int, choices=(10, 500), help=argparse.SUPPRESS)
    p.add_argument("--jobs", type=int, default=4, help="Maximum simultaneous size pairs.")
    p.add_argument("--resume", action="store_true", help="Complete missing cells of a size comparison.")
    p.add_argument("--cases", type=Path, default=HERE / "cases.json")
    p.add_argument("--arm", choices=("base", "candidate"), help="Run one side for a verification pass.")
    p.add_argument("--ledger", type=Path, help=argparse.SUPPRESS)
    p.add_argument("--live", action="store_true")
    p.add_argument("--max-usd", type=float, default=1)
    p.add_argument("--repeats", type=int, default=2)
    p.add_argument("--output", type=Path, default=Path("dispatch-outcomes.json"))
    main(p.parse_args())
