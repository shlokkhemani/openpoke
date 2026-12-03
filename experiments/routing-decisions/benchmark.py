"""Measure one OpenPoke interaction turn, up to and including worker dispatch."""

import argparse
import asyncio
from collections import Counter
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
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from xml.etree import ElementTree

import httpx

HERE = Path(__file__).resolve().parent
INITIAL = HERE.parent / "initial-benchmark"
sys.path.insert(0, str(INITIAL))
from approvals import live_key
from run import build_roster, FIXED_TIME

MODELS = {"openai": "gpt-5.4-2026-03-05", "openrouter": "anthropic/claude-sonnet-4.6"}
BASE_URLS = {"openai": "https://api.openai.com/v1", "openrouter": "https://openrouter.ai/api/v1"}
FIXTURE = INITIAL / "cases.json"
DATA = json.loads(FIXTURE.read_text())
SIZES = (10, 500)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def grade(case, handoffs, replies):
    names = {h["name"] for h in handoffs}
    targets = set(case["targets"])
    if targets:
        return ("reuse" if len(targets) == 1 else "multiple",
                names == targets and not any(h["created"] for h in handoffs))
    action = case["expected_action"]
    if action == "create":
        return action, len(names) == 1 and any(h["created"] for h in handoffs)
    if action == "clarify":
        # Look for a question selecting between drafts, not a generic question or acknowledgement.
        question = any("?" in reply and re.search(
            r"which (?:\w+ ){0,3}(?:one|draft|invoice|city)|tokyo[^?]*kyoto|kyoto[^?]*tokyo",
            reply, re.I) for reply in replies)
        return action, not handoffs and question
    if action == "no handoff":
        return action, not handoffs
    raise ValueError(f"Unknown expected action {action}")


def openai_key():
    value = os.environ.get("OPENAI_API_KEY")
    envfile = HERE.parents[1] / ".env"
    if not value and envfile.is_file():
        for line in envfile.read_text().splitlines():
            name, _, raw = line.partition("=")
            if name.strip() == "OPENAI_API_KEY":
                value = raw.strip().strip(chr(34)).strip(chr(39))
                break
    if not value:
        raise SystemExit("Set OPENAI_API_KEY in the environment or fork root .env")
    return value


async def trial(case, size, live, provider, *, worker_execute=None):
    import server.app
    from server.agents.interaction_agent import runtime, tools
    from server.config import get_settings
    from server.services import get_agent_roster, get_conversation_log, get_execution_agent_logs

    get_settings().interaction_agent_model = MODELS[provider]
    roster, log, workers = get_agent_roster(), get_conversation_log(), get_execution_agent_logs()
    names = build_roster(DATA["agents"], size)
    handoffs, calls, errors = [], [], []
    first = {}
    send = httpx.AsyncClient.send
    dispatch = tools.send_message_to_agent

    lookups = []
    complete = runtime.request_chat_completion
    handle = runtime.handle_tool_call

    async def provider_completion(**kwargs):
        if provider == "openai":
            kwargs.update(base_url=BASE_URLS[provider], api_key=os.environ["OPENAI_API_KEY"])
        return await complete(**kwargs)

    def record_tool(name, arguments):
        result = handle(name, arguments)
        if name == "search_worker_history":
            lookups.append({"query": arguments.get("query"), "success": result.success, "result": result.payload})
        return result

    def submit(agent_name, instructions):
        result = dispatch(agent_name, instructions)
        if result.success:
            handoffs.append({"name": agent_name, "created": result.payload["new_agent_created"],
                             "instructions": instructions})
        return result

    async def capture(client, request, **kwargs):
        if str(request.url) != BASE_URLS[provider] + "/chat/completions":
            raise RuntimeError("Unexpected benchmark endpoint")
        if not first:
            payload = json.loads(request.content)
            message = payload["messages"][-1]
            pattern = r"(<active_agents>\n)(.*?)(\n</active_agents>)"
            block = re.search(pattern, message["content"], re.S)
            first["bytes"] = len(request.content)
            first["sha256"] = digest(request.content)
            listed = ElementTree.fromstring(block[0]).findall("agent") if block else []
            first["roster_names"] = [entry.attrib["name"] for entry in listed]
            first["visible_names"] = len(listed)
            if block:
                message["content"] = message["content"][:block.start(2)] + message["content"][block.end(2):]
            first["without_roster_sha256"] = digest(json.dumps(payload, sort_keys=True).encode())
            notes = re.search(r"(?:^|\n\n)(<worker_reports>\n.*?\n</worker_reports>)(?=\n\n<new_user_message>)",
                              message["content"], re.S)
            first["automatic_reports"] = []
            if notes:
                for report in ElementTree.fromstring(notes[1]):
                    first["automatic_reports"].append({**report.attrib, "excerpt": report.text})
                message["content"] = message["content"][:notes.start()] + message["content"][notes.end():]
            first["without_roster_or_reports_sha256"] = digest(json.dumps(payload, sort_keys=True).encode())
        if not live:
            return httpx.Response(200, request=request, json={"choices": [{"message": {
                "role": "assistant", "content": "Offline capture."}}]})
        try:
            for attempt in range(3):
                response = await send(client, request, **kwargs)
                if response.status_code != 429 or attempt == 2:
                    break
                retry = response.headers.get("retry-after", "")
                await response.aclose()
                await asyncio.sleep(int(retry) if retry.isdigit() else 20 * (attempt + 1))
            response.raise_for_status()
            data = response.json()
            if data.get("error") or not data.get("choices") or data["choices"][0].get("finish_reason") == "error":
                raise RuntimeError("Provider returned an incomplete completion")
            usage = data["usage"]
            input_tokens, output_tokens = usage["prompt_tokens"], usage["completion_tokens"]
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            # OpenAI standard rates per million GPT-5.4 tokens, including cached input.
            cost = usage.get("cost") if provider == "openrouter" else (
                (input_tokens - cached) * 2.50 + cached * 0.25 + output_tokens * 15) / 1_000_000
            calls.append({"provider": data.get("provider") or provider, "model": data.get("model"),
                          "input_tokens": input_tokens, "cached_input_tokens": cached,
                          "output_tokens": output_tokens, "cost_usd": cost})
            return response
        except Exception as exc:
            errors.append(str(exc))
            raise

    # Isolate worker execution only. The production tool still decides whether to create or reuse.
    worker_tasks = []

    async def run_worker(*args, **kwargs):
        worker_tasks.append(asyncio.current_task())
        return await worker_execute(*args, **kwargs)

    worker = AsyncMock(side_effect=run_worker if worker_execute else None, return_value=SimpleNamespace(success=True))
    with (
        patch.object(tools._EXECUTION_BATCH_MANAGER, "execute_agent", worker),
        patch.object(tools, "send_message_to_agent", submit),
        patch.object(runtime, "request_chat_completion", provider_completion),
        patch.object(runtime, "handle_tool_call", record_tool),
        patch.object(httpx.AsyncClient, "send", capture),
        patch("server.services.conversation.log.now_in_user_timezone", return_value=FIXED_TIME),
        patch("server.services.execution.log_store.now_in_user_timezone", return_value=FIXED_TIME),
    ):
        for name in names:
            roster.add_agent(name)
            workers.record_agent_response(name, DATA["agents"].get(name, f"Handling {name}. Waiting for a reply."))
            if name in case.get("logs", {}):
                workers.record_agent_response(name, case["logs"][name])
        log.record_reply(case["prior"])
        old = len(log.to_chat_messages())
        turn = await runtime.InteractionAgentRuntime().execute(case["user"])
        await asyncio.sleep(0)
        if worker_tasks:
            await asyncio.gather(*worker_tasks)
    if errors or not first or (live and not calls):
        raise RuntimeError(f"Model request error: {errors}; completed call cost USD {sum(c['cost_usd'] for c in calls)}")
    if not turn.success and turn.error != "Reached tool iteration limit without final response":
        raise RuntimeError(f"Interaction failed: {turn.error}")
    if worker.await_count != len(handoffs):
        raise RuntimeError("Observed dispatch count differs from worker submissions")
    replies = [m.content for m in log.to_chat_messages()[old:] if m.role == "assistant"]
    category, passed = grade(case, handoffs, replies)
    return {"case": case["id"], "size": size, "category": category, "targets": case["targets"],
            "handoffs": handoffs, "lookups": lookups, "replies": replies if live else [], "pass": passed if live else None,
            "turn_completed": turn.success, "first_request": first, "calls": calls}


def run(args):
    key = "offline"
    if args.live:
        key = openai_key() if args.provider == "openai" else live_key(HERE.parents[1])
    git = ["git", "-C", str(args.repo)]
    settings = {"commit": subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip(),
                "server_tree": subprocess.check_output([*git, "rev-parse", "HEAD:server"], text=True).strip(),
                "server_changes": bool(subprocess.check_output([*git, "status", "--porcelain", "--", "server"]).strip()),
                "model": MODELS[args.provider], "provider": args.provider, "live": args.live, "fixture_sha256": digest(FIXTURE.read_bytes()),
                "runner_sha256": digest(Path(__file__).read_bytes()), "roster_builder_sha256": digest((INITIAL / "run.py").read_bytes())}
    if args.output.exists():
        report = json.loads(args.output.read_text())
        if settings != report["settings"]:
            raise SystemExit("Choose a fresh output file for these settings.")
    else:
        report = {"settings": settings, "started_utc": datetime.now(timezone.utc).isoformat(), "trials": []}

    def save():
        tmp = args.output.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, indent=2) + "\n")
        tmp.replace(args.output)

    seen = {(r["case"], r["size"]) for r in report["trials"]}
    for i, case in enumerate(DATA["cases"]):
        for size in (SIZES if i % 2 == 0 else reversed(SIZES)):
            if (case["id"], size) in seen:
                continue
            with TemporaryDirectory(prefix="openpoke-routing-") as tmp:
                shutil.copytree(args.repo / "server", Path(tmp) / "server",
                                ignore=shutil.ignore_patterns("data", ".env*", "venv", ".venv", "__pycache__"))
                env = {**os.environ, "PYTHONPATH": tmp, "OPENROUTER_API_KEY": key if args.provider == "openrouter" else "unused",
                       "OPENAI_API_KEY": key if args.provider == "openai" else "", "COMPOSIO_API_KEY": ""}
                cmd = [sys.executable, str(Path(__file__).resolve()), "--trial", case["id"], "--size", str(size), "--provider", args.provider]
                child = subprocess.run(cmd + (["--live"] if args.live else []), cwd=tmp, env=env,
                                       capture_output=True, text=True)
                if child.returncode:
                    sys.exit(child.stderr)
                row = json.loads(child.stdout)
            report["trials"].append(row)
            save()
            print(row["case"], size, row["pass"], len(row["calls"]), flush=True)

    rows = report["trials"]
    for case in DATA["cases"]:
        pair = [r for r in rows if r["case"] == case["id"]]
        if len(pair) != 2 or len({r["first_request"]["without_roster_or_reports_sha256"] for r in pair}) != 1:
            raise ValueError(f"Unmatched first requests for {case['id']}")
    if args.live:
        for size in SIZES:
            group = [r for r in rows if r["size"] == size]
            calls = [c for r in group for c in r["calls"]]
            report.setdefault("summary", {})[str(size)] = {
                "passed": sum(r["pass"] for r in group), "trials": len(group),
                "passed_by_category": dict(Counter(r["category"] for r in group if r["pass"])),
                "trials_by_category": dict(Counter(r["category"] for r in group)),
                "model_calls": len(calls), "input_tokens": sum(c["input_tokens"] for c in calls),
                "output_tokens": sum(c["output_tokens"] for c in calls),
                "cost_usd": round(sum(c["cost_usd"] for c in calls), 9)}
    save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--provider", choices=MODELS, default="openai")
    parser.add_argument("--repo", type=Path, default=HERE.parents[1])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--trial", help=argparse.SUPPRESS)
    parser.add_argument("--size", type=int, choices=SIZES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trial:
        logging.disable(logging.WARNING)
        case = next(c for c in DATA["cases"] if c["id"] == args.trial)
        print(json.dumps(asyncio.run(trial(case, args.size, args.live, args.provider))))
    else:
        if args.output is None:
            parser.error("--output is required")
        args.repo = args.repo.resolve()
        run(args)
