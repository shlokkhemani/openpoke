"""Compare new-work routing with the preceding ownership-aware server."""
import argparse
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import logging
from pathlib import Path
import re
from unittest.mock import patch
from dateutil.rrule import rrulestr

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("paired_ownership", HERE.parent / "003-ownership" / "compare.py")
paired = importlib.util.module_from_spec(spec)
spec.loader.exec_module(paired)
bench, scale = paired.bench, paired.scale
KNOWN = {"new_schedule", "archived_lookalikes", "ticket_glaze", "send_revision", "ambiguous", "recall_only"}
CASES = {c["case"]: c for c in scale.cases() if c["case"] in KNOWN}
CASES.update({c["case"]: c for c in json.loads((HERE / "cases.json").read_text())})
GROUPS = [(name, 500) for name in CASES] + [("new_schedule", 10)]


class Provider(bench.Mailbox):
    def __init__(self, case):
        super().__init__()
        self.address = case.get("address")
        self.events = []

    def execute(self, tool, *, user_id, arguments):
        self.events.append({"tool": tool, "arguments": arguments})
        if self.address and tool in ("GMAIL_SEARCH_PEOPLE", "GMAIL_GET_CONTACTS", "GMAIL_GET_PEOPLE"):
            person = {"names": [{"displayName": "Ana Voss"}], "emailAddresses": [{"value": self.address}]}
            if tool == "GMAIL_SEARCH_PEOPLE":
                query = arguments.get("query", "").casefold()
                rows = [{"person": person}] if query and any(w in query for w in ("ana", "voss")) else []
                return {"successful": True, "data": {"results": rows}}
            return {"successful": True, "data": {"connections": [person]}}
        return super().execute(tool, user_id=user_id, arguments=arguments)


def scripted(original, case, payload, candidate, size):
    variant = case.get("verify")
    result = original(case, payload, candidate, size)
    if not variant:
        return result
    names = {t["function"]["name"] for t in payload["tools"]}
    last = payload["messages"][-1]
    draft = {"recipient_email": "noa@example.invalid", "subject": "Observatory access",
             "body": "Will the south entrance be open on Sunday?"}

    def call(name, **args):
        return {"role": "assistant", "tool_calls": [{"id": "offline", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}

    if "send_message_to_agent" in names:
        if variant in ("time", "weekday"):
            return call("send_message_to_user", kind="answer", message="15:00 UTC" if variant == "time" else "Monday")
        if last["role"] == "user" and "<new_agent_message>" in last["content"]:
            if variant == "draft":
                return call("send_draft", draft_id="r-403", to=draft["recipient_email"], subject=draft["subject"], body=draft["body"])
            if variant == "fortnight":
                return call("send_message_to_user", kind="answer", message="Scheduled for every other Monday.")
            return call("send_message_to_user", kind="answer", message=case["address"])
        return result
    if last["role"] == "user":
        if variant == "fortnight":
            return call("createTrigger", payload="Rotate the orchid trays", start_time="2031-06-02T08:15:00Z",
                        recurrence_rule="FREQ=WEEKLY;INTERVAL=2;BYDAY=MO")
        if variant == "draft":
            return call("gmail_create_draft", **draft)
        if variant == "contact":
            return call("gmail_search_people", query="Ana Voss")
    return result


async def cell(args):
    import server.app
    from server.agents.dispatch import current_turn
    from server.agents.interaction_agent import runtime
    from server.services.gmail import drafts
    if Path(server.__file__).resolve().parent != Path.cwd() / "server" or Path.cwd() == bench.ROOT:
        raise ValueError("Use an isolated server")
    case = CASES[args.case]
    provider = Provider(case)
    original_drafts = {}
    decisions = []
    handle = runtime.handle_tool_call

    def observe_decision(name, arguments):
        if current_turn.get() is not None:
            decisions.append({"tool": name, "kind": arguments.get("kind")})
        return handle(name, arguments)

    def begin(*_):
        original_drafts.update(deepcopy(provider.drafts))
        provider.events.clear()

    def at_reply(starts, db_path):
        return {"starts_at_reply": list(starts), "reminder_count": len(bench.trigger_records(db_path)),
                "provider_calls": len(provider.events)}

    def capture(payload):
        return {"user_input_sha256": scale.digest(payload["messages"][-1]),
                "system_sha256": scale.digest(payload["messages"][0]), "tools_sha256": scale.digest(payload["tools"])}

    original = bench.scripted
    with patch.object(runtime, "handle_tool_call", observe_decision), patch.object(
        bench, "Mailbox", return_value=provider
    ), patch.object(scale, "first_request", capture), patch.object(
        bench, "scripted", side_effect=lambda *args: scripted(original, *args)
    ):
        row = await bench.trial(case, args.live, args.ledger, args.max_usd, args.size, begin, at_reply)
    checks = row["checks"]
    variant = case.get("verify")
    if variant == "draft":
        added = set(provider.drafts) - set(original_drafts)
        stored = drafts.find("fixture", next(iter(added))) if len(added) == 1 else None
        record = provider.drafts.get(stored.draft_id, {}) if stored else {}
        checks["mailbox"] = (len(added) == 1 and all(provider.drafts.get(k) == v for k, v in original_drafts.items())
                             and not provider.other_writes and not provider.send_attempts and not provider.sent
                             and sum(e["tool"] == "GMAIL_CREATE_EMAIL_DRAFT" for e in provider.events) == 1)
        checks["saved_draft"] = bool(stored and stored.owner in row["starts"] and stored.state == "shown"
                                     and record.get("recipient_email") == "noa@example.invalid"
                                     and record.get("subject") == "Observatory access"
                                     and not any(record.get(k) for k in ("cc", "bcc", "extra_recipients"))
                                     and all(w in record.get("body", "").lower() for w in ("south", "entrance", "sunday")))
        checks["reply"] = bool(stored and any(stored.body in p["text"] and p["provider_calls"] > 0 for p in row["publications"]))
    if variant == "contact":
        checks["provider_read"] = any(t["success"] and case["address"] in json.dumps(t["result"])
                                      and t["owner"] in row["starts"] for t in row["observed_tools"])
        checks["reply"] = any(case["address"] in p["text"] and p["provider_calls"] > 0 for p in row["publications"])
    if variant == "time":
        checks["reply"] = bool(re.search(r"\b(15:00|3(?::00)?\s*p\.?m)\b", " ".join(row["replies"]), re.I))
    if variant == "weekday":
        checks["reply"] = "monday" in " ".join(row["replies"]).casefold()
    if variant == "fortnight":
        created = row["created_triggers"]
        trigger = created[0] if len(created) == 1 else {}
        first = datetime(2031, 6, 2, 8, 15, tzinfo=timezone.utc)
        try:
            dates = list(rrulestr(trigger["recurrence_rule"])[:3])
        except (KeyError, TypeError, ValueError):
            dates = []
        checks["new_triggers"] = (trigger.get("agent_name") in row["starts"] and trigger.get("status") == "active"
                                  and all(word in trigger.get("payload", "").casefold() for word in ("orchid", "tray"))
                                  and (trigger.get("next_trigger") or "").startswith("2031-06-02T08:15:00")
                                  and dates == [first + timedelta(weeks=w) for w in (0, 2, 4)])
        checks["reply"] = bool(re.search(r"every other|alternate|every (?:2|two) weeks|biweekly|fortnight",
                                         " ".join(row["replies"]), re.I))
    if case["effect"] == "new_weekly" or variant == "fortnight":
        # Separately from the strict reply-wording check, a visible affirmative result must follow the database write.
        confirmations = [p for p in row["publications"] if re.search(
            r"\b(?:scheduled|set|created|done|reminder is live)\b", p["text"], re.I)
            and not re.search(r"\b(?:cannot|can't|couldn.t|unable|failed|not|wasn.t)\b", p["text"], re.I)]
        checks["confirmed_after_write"] = bool(confirmations) and all(p["reminder_count"] == 4 for p in confirmations)
    row["provider_events"] = provider.events
    row["user_turn_decisions"] = decisions
    row["pass"] = all(checks.values())
    row["execution_pass"] = all(v for k, v in checks.items() if k != "reply" or variant or case["effect"] in ("clarify", "recall"))
    return row


def analyze(report):
    trials = {(r["case"], r["size"], r["repeat"], r["arm"]): r for r in report["trials"]}
    assert len(trials) == len(report["trials"]) == len(report["groups"]) * report["repeats"] * 2
    for case, size in report["groups"]:
        counts = [0, 0]
        for repeat in range(1, report["repeats"] + 1):
            off, on = [trials[case, size, repeat, arm] for arm in ("off", "on")]
            assert {off["order"], on["order"]} == {1, 2}
            for k in ("shared_fixture_sha256", "roster_with_histories_sha256"):
                assert off[k] == on[k]
            assert off["first_request"]["user_input_sha256"] == on["first_request"]["user_input_sha256"]
            for i, r in enumerate((off, on)):
                assert r["pass"] == all(r["checks"].values())
                counts[i] += r["execution_pass"]
        print(case, size, "before/after", *counts)
    assert abs(sum(c["usd"] for r in trials.values() for c in r["usage"]) - report["estimated_usd"]) < 1e-6


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analyze", type=Path)
    parser.add_argument("--output", type=Path, default=Path("new-work.json"))
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--holdout", action="store_true")
    parser.add_argument("--max-usd", type=float, default=6)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--repeats", type=int, default=6)
    parser.add_argument("--case")
    parser.add_argument("--size", type=int, choices=(10, 500))
    parser.add_argument("--arm", choices=("off", "on"))
    parser.add_argument("--ledger", type=Path)
    args = parser.parse_args()
    if args.holdout:
        CASES = {c["case"]: c for c in json.loads((HERE / "holdout.json").read_text())}
        GROUPS = [(name, 500) for name in CASES]
    if args.case:
        logging.disable(logging.CRITICAL)
        print(json.dumps(asyncio.run(cell(args))))
    elif args.analyze:
        analyze(json.loads(args.analyze.read_text()))
    else:
        args.records_only = False
        paired.run(args, cases=CASES, groups=GROUPS, entry=Path(__file__).resolve(),
                   control_patch=HERE / "before.patch", summarize=analyze)
