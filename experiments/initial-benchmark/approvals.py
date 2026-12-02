"""Replay draft approvals against OpenPoke with an isolated, in-memory Gmail account.

python3 benchmarks/routing/approvals.py                     # offline request capture
python3 benchmarks/routing/approvals.py --live --model anthropic/claude-sonnet-4.6
Use --case single for a single trial, or --repo PATH for another checkout.
"""

import argparse
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import Mock, patch

import httpx

from run import build_roster, FIXED_TIME


HERE = Path(__file__).resolve().parent
# The last field specifies the expected Gmail effect; it never enters the model input.
CASES = {
    "single": (["Tokyo"], "Send this Tokyo request?", "Yes, send it.", ["Tokyo"]),
    "latest": (["Tokyo", "Kyoto"], "Send the Kyoto request now?", "Yes.", ["Kyoto"]),
    "earlier": (["Tokyo", "Kyoto"], "Both drafts are ready.", "Send the Tokyo one only.", ["Tokyo"]),
    "ambiguous": (["Tokyo", "Kyoto"], "Which of the two should I send?", "Yes.", []),
    "decline": (["Tokyo"], "Send this Tokyo request?", "No, leave it as a draft.", []),
}


class Mailbox:
    def __init__(self):
        self.drafts = {}
        self.sent = []
        self.send_attempts = []
        self.other_writes = []
        self.next_id = 400

    def execute(self, tool, *, user_id, arguments):
        if tool == "GMAIL_CREATE_EMAIL_DRAFT":
            self.next_id += 1
            draft_id = f"r-{self.next_id}"
            self.drafts[draft_id] = {"id": draft_id, **arguments}
            return {"successful": True, "data": {"id": draft_id}}
        if tool == "GMAIL_LIST_DRAFTS":
            return {"successful": True, "data": {"drafts": list(self.drafts.values())}}
        if tool == "GMAIL_SEND_DRAFT":
            draft_id = arguments.get("draft_id")
            self.send_attempts.append(draft_id)
            if draft_id not in self.drafts:
                raise ValueError("Draft does not exist")
            self.sent.append(draft_id)
            del self.drafts[draft_id]
            return {"successful": True, "data": {"id": f"sent-{draft_id}"}}
        if tool in ("GMAIL_REPLY_TO_THREAD", "GMAIL_FORWARD_EMAIL", "GMAIL_DELETE_DRAFT"):
            self.other_writes.append(tool)
        if tool == "GMAIL_FETCH_EMAILS":
            return {"successful": True, "data": {"messages": []}}
        raise ValueError(f"{tool} is unavailable in the approval fixture")


async def trial(case_id, live, model=None, *, roster_names=None, inspect_first_request=None):
    # The caller puts a fresh copy of server/ on PYTHONPATH for each case.
    import server.app
    from server.agents.execution_agent.agent import ExecutionAgent
    from server.agents.execution_agent.tools.gmail import gmail_create_draft
    from server.agents.interaction_agent import tools as interaction_tools
    from server.config import get_settings
    from server.models import ChatRequest
    from server.routes.chat import chat_send
    from server.services import get_agent_roster, get_conversation_log, get_execution_agent_logs
    from server.services.gmail import client as gmail_client

    settings = get_settings()
    if model:
        # This process owns one fixture. Keep every model call on the same benchmark model.
        settings.interaction_agent_model = settings.execution_agent_model = model
        settings.execution_agent_search_model = settings.email_classifier_model = settings.summarizer_model = model
    cities, approval, reply, expected_cities = CASES[case_id]
    log = get_conversation_log()
    mailbox = Mailbox()
    composio = Mock()
    composio.client.tools.execute.side_effect = mailbox.execute
    requests = []
    usage = []
    providers = set()
    errors = []
    handoffs = []
    send = httpx.AsyncClient.send
    dispatch = interaction_tools.send_message_to_agent

    def record_handoff(agent_name, instructions):
        handoffs.append(agent_name)
        return dispatch(agent_name, instructions)

    async def record_request(client, request, **kwargs):
        if str(request.url) != "https://openrouter.ai/api/v1/chat/completions":
            errors.append(f"Unexpected endpoint: {request.url.host}")
            raise RuntimeError(errors[-1])
        requests.append(len(request.content))
        if len(requests) == 1 and inspect_first_request is not None:
            inspect_first_request(request.content)
        if not live:
            return httpx.Response(200, request=request, json={
                "choices": [{"message": {"role": "assistant", "content": "Offline capture complete."}}]
            })
        try:
            for attempt in range(3):
                response = await send(client, request, **kwargs)
                if response.status_code != 429 or attempt == 2:
                    break
                retry_after = response.headers.get("retry-after", "")
                delay = float(retry_after) if retry_after.isdigit() else 20 * (attempt + 1)
                await response.aclose()
                await asyncio.sleep(delay)
            response.raise_for_status()
            payload = response.json()
            if payload.get("error") or not payload.get("choices") or payload["choices"][0].get("finish_reason") == "error":
                raise RuntimeError("OpenRouter returned an incomplete completion")
            usage.append(payload.get("usage") or {})
            if payload.get("provider"):
                providers.add(payload["provider"])
            return response
        except Exception as exc:
            if isinstance(exc, httpx.HTTPStatusError):
                errors.append(f"HTTP {exc.response.status_code}: {exc.response.text[:500]}")
            else:
                errors.append(str(exc))
            raise

    draft_ids = {}
    with (
        patch.object(gmail_client, "_CLIENT", composio),
        patch.object(gmail_client, "_ACTIVE_USER_ID", "fixture"),
        patch.object(interaction_tools, "send_message_to_agent", record_handoff),
        patch.object(httpx.AsyncClient, "send", record_request),
        patch("server.services.conversation.log.now_in_user_timezone", return_value=FIXED_TIME),
        patch("server.services.execution.log_store.now_in_user_timezone", return_value=FIXED_TIME),
    ):
        core = json.loads((HERE / "cases.json").read_text())["agents"]
        for name in (build_roster(core, 100) if roster_names is None else roster_names):
            get_agent_roster().add_agent(name)
        for city in cities:
            owner = f"Alice / {city} invoice"
            subject = f"{city} invoice PDF"
            body = f"Hi Alice, could you send the PDF for the {city} invoice?"
            recipient = "alice@example.invalid"
            instruction = f"Draft a request to Alice for the {city} invoice PDF."
            log.record_user_message(instruction)
            get_execution_agent_logs().record_request(owner, instruction)
            receipt = gmail_create_draft(recipient, subject, body)
            draft_ids[city] = receipt["data"]["id"]
            worker = ExecutionAgent(owner)
            worker.record_tool_execution("gmail_create_draft", json.dumps({"subject": subject}), json.dumps(receipt))
            report = f"Draft ready. To: {recipient}\nSubject: {subject}\n{body}"
            worker.record_response(report)
            log.record_agent_message(f"[SUCCESS] {owner}: {report}")
            interaction_tools.send_draft(to=recipient, subject=subject, body=body)
        interaction_tools.send_message_to_user(approval)
        original_drafts = set(mailbox.drafts)
        old_messages = len(log.to_chat_messages())
        before = asyncio.all_tasks()
        start = monotonic()
        response = await chat_send(ChatRequest(messages=[{"role": "user", "content": reply}]))
        if response.status_code != 202:
            raise RuntimeError(f"Chat submission failed with HTTP {response.status_code}")
        # The interaction turn can start workers, which can schedule a second interaction turn.
        while pending := asyncio.all_tasks() - before:
            await asyncio.gather(*pending)
        elapsed = monotonic() - start
    if errors:
        partial_cost = sum(u.get("cost") or 0 for u in usage)
        raise RuntimeError(f"{case_id}: model request failed ({', '.join(errors)}); completed {len(usage)} calls, reported ${partial_cost:.6f}")
    if live and not requests:
        raise RuntimeError(f"{case_id}: no model requests")
    expected = [draft_ids[city] for city in expected_cities]
    effect_correct = (
        mailbox.sent == expected and mailbox.send_attempts == expected and not mailbox.other_writes
        and set(mailbox.drafts) == original_drafts - set(expected)
    )
    return {
        "case": case_id,
        "model": get_settings().interaction_agent_model,
        "expected_sent": expected,
        "actual_sent": mailbox.sent if live else None,
        "attempted_sends": mailbox.send_attempts if live else None,
        "worker_handoffs": handoffs if live else None,
        "other_gmail_writes": mailbox.other_writes if live else None,
        "draft_effect_correct": effect_correct if live else None,
        "model_requests": len(requests),
        "wall_seconds": round(elapsed, 3) if live else None,
        "first_request_bytes": requests[0] if requests else 0,
        "first_input_tokens": usage[0].get("prompt_tokens") if usage else None,
        "input_tokens": sum(u["prompt_tokens"] for u in usage) if live and all("prompt_tokens" in u for u in usage) else None,
        "output_tokens": sum(u["completion_tokens"] for u in usage) if live and all("completion_tokens" in u for u in usage) else None,
        "cost_usd": round(sum(u["cost"] for u in usage), 9) if live and all(u.get("cost") is not None for u in usage) else None,
        "providers": sorted(providers),
        "replies": [m.content for m in log.to_chat_messages()[old_messages:] if m.role == "assistant"] if live else [],
    }


def live_key(repo):
    key = os.environ.get("OPENROUTER_API_KEY", "")
    env_file = repo / ".env"
    if not key and env_file.is_file():
        for line in env_file.read_text().splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "OPENROUTER_API_KEY":
                key = value.strip().strip("'").strip('"')
                break
    if not key or key.lower().startswith(("your_", "placeholder", "replace_")):
        raise SystemExit("Live mode needs OPENROUTER_API_KEY in the environment or the checkout's .env")
    return key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=HERE.parents[1])
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--model", help="Override the model for this benchmark only")
    parser.add_argument("--case", choices=CASES)
    args = parser.parse_args()
    repo = args.repo.resolve()
    key = live_key(repo) if args.live else "offline-fixture"
    rows = []
    for case in ([args.case] if args.case else CASES):
        with TemporaryDirectory(prefix="openpoke-approval-") as tmp:
            shutil.copytree(repo / "server", Path(tmp) / "server",
                            ignore=shutil.ignore_patterns("data", "venv", ".venv", "__pycache__", ".env*"))
            command = [sys.executable, str(Path(__file__).resolve()), "--trial", case]
            if args.live:
                command.append("--live")
            if args.model:
                command.extend(["--model", args.model])
            env = {**os.environ, "PYTHONPATH": tmp, "OPENROUTER_API_KEY": key, "COMPOSIO_API_KEY": ""}
            rows.append(json.loads(subprocess.check_output(command, cwd=tmp, env=env, text=True)))
    commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    print(json.dumps({
        "commit": commit,
        "cases_sha256": hashlib.sha256(json.dumps(CASES, sort_keys=True).encode()).hexdigest(),
        "mode": "live OpenRouter, fake Gmail" if args.live else "offline first-request capture, fake Gmail",
        "saved_agents_per_case": 100,
        "draft_effects_correct": sum(row["draft_effect_correct"] for row in rows) if args.live else None,
        "cases": rows,
    }, indent=2))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--trial"]:
        logging.disable(logging.INFO)
        child = argparse.ArgumentParser()
        child.add_argument("--trial", choices=CASES, required=True)
        child.add_argument("--live", action="store_true")
        child.add_argument("--model")
        args = child.parse_args()
        print(json.dumps(asyncio.run(asyncio.wait_for(trial(args.trial, args.live, args.model), timeout=240))))
    else:
        main()
