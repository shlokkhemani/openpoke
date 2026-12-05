"""Offline first-request benchmark. Run with the backend dependencies installed.

python3 benchmarks/routing/run.py > /tmp/routing-after.json
Pass --repo PATH to measure another OpenPoke checkout with the same fixtures.
"""

import argparse
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
from statistics import mean
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx


FIXTURE = Path(__file__).with_name("cases.json")
SIZES = (0, 10, 100, 500)
FIXED_TIME = "2026-01-01 12:00:00"


def ordering(name):
    return hashlib.sha256(("openpoke-routing-v1:" + name).encode()).hexdigest()


def build_roster(core, size):
    if size == 0:
        return []
    people = "Alex Charlie Dev Erin Farah Gio Hana Inez Jonah Kai".split()
    cities = "Osaka Tokyo Kyoto Berlin Cairo Lisbon Paris Seoul Vienna".split()
    topics = "receipts dates itinerary invitation renewal budget".split()
    distractors = [f"{person} / {city} {topic}"
                   for person in people for city in cities for topic in topics]
    extras = sorted(distractors, key=ordering)[:size - len(core)]
    roster = sorted([*core, *extras], key=ordering)
    if len(set(roster)) != size:
        raise ValueError("Fixture cannot supply the requested number of unique agents")
    return roster


def capture_reply(payload):
    message = {"role": "assistant", "content": "Offline capture complete."}
    if payload.get("tool_choice") == "required":
        message = {"role": "assistant", "tool_calls": [{"id": "capture", "type": "function",
                   "function": {"name": "send_message_to_user", "arguments": json.dumps(
                       {"kind": "answer", "message": "Offline capture complete."})}}]}
    return {"choices": [{"message": message}]}


async def measure(fixtures):
    # Import through the app's regular entry point in the isolated checkout.
    import server.app
    from server.agents.interaction_agent.runtime import InteractionAgentRuntime
    from server.services import get_agent_roster, get_conversation_log, get_execution_agent_logs

    roster = get_agent_roster()
    log = get_conversation_log()
    worker_logs = get_execution_agent_logs()
    bodies = []

    def intercept(request):
        if request.url.path != "/api/v1/chat/completions":
            raise ValueError(f"Unexpected request path: {request.url.path}")
        bodies.append(request.content)
        # Stop at the first decision point. This reply is never scored.
        return httpx.Response(200, json=capture_reply(json.loads(request.content)))

    client_class = httpx.AsyncClient
    transport = httpx.MockTransport(intercept)
    summary = []
    empty_sizes = {}
    with (
        patch.object(httpx, "AsyncClient", side_effect=lambda **kw: client_class(transport=transport, **kw)),
        patch("server.services.conversation.log.now_in_user_timezone", return_value=FIXED_TIME),
        patch("server.services.execution.log_store.now_in_user_timezone", return_value=FIXED_TIME),
    ):
        for size in SIZES:
            names = build_roster(fixtures["agents"], size)
            roster.clear()
            for name in names:
                roster.add_agent(name)
            rows = []
            pairs = {}
            for case in fixtures["cases"]:
                log.clear()
                worker_logs.clear_all()
                for name in names:
                    prior_work = fixtures["agents"].get(name, f"Handling {name}. Waiting for a reply.")
                    worker_logs.record_agent_response(name, prior_work)
                    if name in case.get("logs", {}):
                        worker_logs.record_agent_response(name, case["logs"][name])
                log.record_reply(case["prior"])
                bodies.clear()
                result = await InteractionAgentRuntime().execute(case["user"])
                if not result.success or len(bodies) != 1:
                    raise RuntimeError(f"{case['id']}: expected one captured first request; {result.error}")
                body = bodies[0]
                size_bytes = len(body)
                if size == 0:
                    empty_sizes[case["id"]] = size_bytes
                messages = json.loads(body)["messages"]
                visible_text = "\n".join(message["content"] for message in messages)
                visible = {name for name in names if name in visible_text}
                targets = set(case["targets"])
                rows.append({
                    "bytes": size_bytes,
                    "extra_bytes": size_bytes - empty_sizes[case["id"]],
                    "visible": len(visible),
                    "covered": targets.issubset(visible) if targets else None,
                })
                if "pair" in case:
                    pairs.setdefault(case["pair"], []).append(body)
            covered = [row["covered"] for row in rows if row["covered"] is not None]
            summary.append({
                "saved_agents": size,
                "mean_first_request_bytes": round(mean(row["bytes"] for row in rows), 1),
                "mean_extra_bytes_vs_empty": round(mean(row["extra_bytes"] for row in rows), 1),
                "mean_roster_names_visible": mean(row["visible"] for row in rows),
                "reuse_cases_with_all_target_names_visible": sum(covered),
                "reuse_cases": len(covered),
                "paired_cases_have_identical_first_request": {
                    pair: len(set(requests)) == 1 for pair, requests in pairs.items()
                },
            })
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    repo = parser.parse_args().repo.resolve()
    fixture_bytes = FIXTURE.read_bytes()
    commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    changes = subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain", "--", "server"], text=True)
    with TemporaryDirectory(prefix="openpoke-routing-") as temp:
        # Service singletons use paths relative to server/. Copy only source so their
        # import-time setup and fixture resets never read or modify personal data.
        shutil.copytree(repo / "server", Path(temp) / "server",
                        ignore=shutil.ignore_patterns("data", "venv", ".venv", "__pycache__", ".env*"))
        sys.path.insert(0, temp)
        os.environ["OPENROUTER_API_KEY"] = "offline-fixture"
        logging.disable(logging.INFO)
        fixtures = json.loads(fixture_bytes)
        measurements = asyncio.run(measure(fixtures))
    print(json.dumps({
        "commit": commit,
        "server_has_local_changes": bool(changes.strip()),
        "cases_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
        "cases_per_size": len(fixtures["cases"]),
        "measurement": "First OpenRouter JSON request body, captured locally before model inference",
        "live_routing_accuracy": None,
        "sizes": measurements,
    }, indent=2))


if __name__ == "__main__":
    main()
