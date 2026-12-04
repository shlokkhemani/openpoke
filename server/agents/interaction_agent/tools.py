"""Tool definitions for interaction agent."""

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Optional

from ...logging_config import logger
from ...services.conversation import get_conversation_log
from ...services.execution import get_agent_roster, get_execution_agent_logs
from ...services.gmail import drafts, get_active_gmail_user_id
from ..dispatch import current_turn
from ..execution_agent.batch_manager import execution_batch_manager as _EXECUTION_BATCH_MANAGER


@dataclass
class ToolResult:
    """Standardized payload returned by interaction-agent tools."""

    success: bool
    payload: Any = None
    user_message: Optional[str] = None
    recorded_reply: bool = False

# Tool schemas for OpenRouter
TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "search_worker_history",
            "description": "Find saved workers by facts in their past reports. Returns worker names and matching excerpts.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Distinctive keywords or an identifier from the earlier task."}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_message_to_agent",
            "description": "Start work now. Give the owning worker's exact name for a follow-up, or choose a new descriptive name for independent work. Workers can read connected services, prepare drafts, and schedule future actions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_name": {
                        "type": "string",
                        "description": "Human-readable agent name describing its purpose (e.g., 'Vercel Job Offer', 'Email to Sharanjeet'). This name will be used to identify and potentially reuse the agent."
                    },
                    "instructions": {"type": "string", "description": "Instructions for the agent to execute."},
                },
                "required": ["agent_name", "instructions"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_message_to_user",
            "description": "Reply from available evidence or ask for missing information. A progress update about work still to do keeps the turn open for dispatch.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["answer", "clarification", "acknowledgment", "progress"],
                             "description": "Use progress for an intended action, acknowledgment for a social reply, clarification for a missing user decision, and answer for a result already known."},
                    "message": {
                        "type": "string",
                        "description": "Plain-text message that will be shown to the user and recorded in the conversation log.",
                    },
                },
                "required": ["kind", "message"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_draft",
            "description": "Record an email draft so the user can review the exact text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "draft_id": {"type": "string", "description": "Gmail draft ID from the creation receipt."},
                    "to": {
                        "type": "string",
                        "description": "Recipient email for the draft.",
                    },
                    "subject": {
                        "type": "string",
                        "description": "Email subject for the draft.",
                    },
                    "body": {
                        "type": "string",
                        "description": "Email body content (plain text).",
                    },
                },
                "required": ["to", "subject", "body"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_approved_draft",
            "description": "Submit a draft the user explicitly approved to its original worker. Use the exact displayed draft ID. Ask if the choice is ambiguous.",
            "parameters": {"type": "object", "properties": {"draft_id": {"type": "string"}},
                           "required": ["draft_id"], "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_worker_status",
            "description": "Count saved workers and inspect jobs currently executing.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait",
            "description": "Wait silently when a message is already in conversation history to avoid duplicating responses. Adds a <wait> log entry that is not visible to the user.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {
                        "type": "string",
                        "description": "Brief explanation of why waiting (e.g., 'Message already sent', 'Draft already created').",
                    },
                },
                "required": ["reason"],
                "additionalProperties": False,
            },
        },
    },
]

# Create or reuse execution agent and dispatch instructions asynchronously
def send_message_to_agent(agent_name: str, instructions: str) -> ToolResult:
    """Submit any domain's work through the same execution boundary."""
    return _submit(agent_name, instructions)


_tasks: set[asyncio.Task] = set()


def _submit(agent_name: str, instructions: str, draft: Optional[drafts.Draft] = None) -> ToolResult:
    if not all(isinstance(value, str) and value.strip() for value in (agent_name, instructions)):
        return ToolResult(False, {"error": "Worker name and instructions must contain text."})
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return ToolResult(False, {"error": "No running event loop available"})

    roster = get_agent_roster()
    roster.load()
    existing_agents = set(roster.get_agents())
    is_new = agent_name not in existing_agents

    if is_new:
        roster.add_agent(agent_name)

    get_execution_agent_logs().record_request(agent_name, instructions)

    action = "Created" if is_new else "Reused"
    logger.info(f"{action} agent: {agent_name}")

    async def _execute_async() -> None:
        try:
            if draft is None:
                result = await _EXECUTION_BATCH_MANAGER.execute_agent(agent_name, instructions)
            else:
                result = await _EXECUTION_BATCH_MANAGER.execute_agent(agent_name, instructions, approved_draft=draft)
            status = "SUCCESS" if result.success else "FAILED"
            logger.info(f"Agent '{agent_name}' completed: {status}")
        except Exception as exc:  # pragma: no cover - defensive
            logger.error(f"Agent '{agent_name}' failed: {str(exc)}")

    task = loop.create_task(_execute_async())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)

    return ToolResult(
        success=True,
        payload={
            "status": "submitted",
            "agent_name": agent_name,
            "new_agent_created": is_new,
        },
    )


# Send immediate message to user and record in conversation history
def send_message_to_user(message: str, kind: Optional[str] = None) -> ToolResult:
    """Record a user-visible reply in the conversation log."""
    if not isinstance(message, str) or not message.strip():
        return ToolResult(False, {"error": "A reply must contain text."})
    if kind == "progress":
        return ToolResult(True, {"status": "awaiting_dispatch",
                                 "next": "Submit the worker assignment now. The runtime will announce its start."})
    log = get_conversation_log()
    log.record_reply(message)

    return ToolResult(
        success=True,
        payload={"status": "delivered"},
        user_message=message,
        recorded_reply=True,
    )


# Format and record email draft for user review
def send_draft(
    to: str,
    subject: str,
    body: str,
    draft_id: Optional[str] = None,
) -> ToolResult:
    """Record a draft update in the conversation log for the interaction agent."""
    log = get_conversation_log()

    account = get_active_gmail_user_id()
    draft = drafts.find(account, draft_id) if draft_id else None
    if account and not draft_id:
        draft = drafts.match_content(account, to, subject, body)
    if draft_id and draft is None:
        return ToolResult(False, {"error": "Unknown draft ID. Verify the creation receipt."})
    if draft:
        if draft.state not in ("created", "shown"):
            return ToolResult(False, {"error": "That draft is no longer available for approval."})
        to, subject, body = draft.recipient, draft.subject, draft.body
    details = f"{draft.review_details}\n" if draft and draft.review_details else ""
    message = f"To: {to}\n{details}Subject: {subject}\n\n{body}"
    log.record_reply(message)
    if draft:
        log.record_agent_message(f"Displayed Gmail draft {draft.draft_id} from {draft.owner}: {subject} to {to}")
        drafts.transition(draft, "created", "shown")
    logger.info(f"Draft recorded for: {to}")

    return ToolResult(
        success=True,
        payload={
            "status": "draft_recorded",
            "to": to,
            "subject": subject,
        },
        recorded_reply=True,
    )


# Record silent wait state to avoid duplicate responses
def wait(reason: str) -> ToolResult:
    """Wait silently and add a wait log entry that is not visible to the user."""
    log = get_conversation_log()
    
    # Record a dedicated wait entry so the UI knows to ignore it
    log.record_wait(reason)
    

    return ToolResult(
        success=True,
        payload={
            "status": "waiting",
            "reason": reason,
        },
        recorded_reply=True,
    )


# Return predefined tool schemas for LLM function calling
def get_tool_schemas():
    """Return OpenAI-compatible tool schemas."""
    return TOOL_SCHEMAS


# Route tool calls to appropriate handlers with argument validation and error handling
def handle_tool_call(name: str, arguments: Any) -> ToolResult:
    """Handle tool calls from interaction agent."""
    try:
        if isinstance(arguments, str):
            args = json.loads(arguments) if arguments.strip() else {}
        elif isinstance(arguments, dict):
            args = arguments
        else:
            return ToolResult(success=False, payload={"error": "Invalid arguments format"})

        if name == "search_worker_history":
            query = args.get("query")
            if not isinstance(query, str) or not query.strip():
                return ToolResult(success=False, payload={"error": "Provide search terms."})
            names = get_agent_roster().get_agents()
            matches = get_execution_agent_logs().search_reports(names, query)
            return ToolResult(success=True, payload={"matches": matches})
        if name == "get_worker_status":
            roster = get_agent_roster()
            roster.load()
            pending = _EXECUTION_BATCH_MANAGER.get_pending_executions()
            return ToolResult(True, {"saved": len(roster.get_agents()), "running_jobs": len(pending),
                                     "workers": [p["agent_name"] for p in pending[:10]]})
        if name == "send_approved_draft":
            turn = current_turn.get()
            if turn is None or turn.superseded:
                return ToolResult(False, {"error": "Approval must come from the current user turn."})
            draft = drafts.find(get_active_gmail_user_id(), args.get("draft_id"))
            if not draft or draft.state != "shown":
                return ToolResult(False, {"error": "This draft is not awaiting approval. Check its status before sending."})
            return _submit(draft.owner, f"Send the approved draft {draft.draft_id}.", draft)
        if name == "send_message_to_agent":
            return send_message_to_agent(**args)
        if name == "send_message_to_user":
            return send_message_to_user(**args)
        if name == "send_draft":
            return send_draft(**args)
        if name == "wait":
            return wait(**args)

        logger.warning("unexpected tool", extra={"tool": name})
        return ToolResult(success=False, payload={"error": f"Unknown tool: {name}"})
    except json.JSONDecodeError:
        return ToolResult(success=False, payload={"error": "Invalid JSON"})
    except TypeError as exc:
        return ToolResult(success=False, payload={"error": f"Missing required arguments: {exc}"})
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("tool call failed", extra={"tool": name, "error": str(exc)})
        return ToolResult(success=False, payload={"error": "Failed to execute"})
