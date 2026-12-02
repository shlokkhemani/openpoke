"""Interaction agent helpers for prompt construction."""

import asyncio
import re
from html import escape
from pathlib import Path
from typing import Dict, List

from ...services.execution import get_agent_roster, get_execution_agent_logs

_prompt_path = Path(__file__).parent / "system_prompt.md"
SYSTEM_PROMPT = _prompt_path.read_text(encoding="utf-8").strip()


# Load and return the pre-defined system prompt from markdown file
def build_system_prompt() -> str:
    """Return the static system prompt for the interaction agent."""
    return SYSTEM_PROMPT


# Avoid searching on common grammatical words alone.
_QUERY_STOP_WORDS = frozenset(
    "a an and are as at be by for from i in is it its me my of on or our that the them "
    "these this those to up us was we were with you your".split()
)


def _load_agent_names() -> list[str]:
    roster = get_agent_roster()
    roster.load()
    return roster.get_agents()


async def prepare_user_message(latest_text: str, transcript: str) -> List[Dict[str, str]]:
    names = _load_agent_names()
    terms = [w for w in re.findall(r"[^\W_]+", latest_text.casefold()) if w not in _QUERY_STOP_WORDS]
    reports = []
    if names and terms:
        store = get_execution_agent_logs()
        matches = await asyncio.to_thread(store.search_reports, names, " ".join(terms))
        reports = matches[:3]
    return prepare_message_with_history(latest_text, transcript, agent_names=names, reports=reports)


# Build structured message with conversation history, active agents, and current turn
def prepare_message_with_history(
    latest_text: str,
    transcript: str,
    message_type: str = "user",
    *,
    agent_names: list[str] | None = None,
    reports: list[dict[str, str]] | None = None,
) -> List[Dict[str, str]]:
    """Compose a message that bundles history, roster, and the latest turn."""
    sections: List[str] = []

    sections.append(_render_conversation_history(transcript))
    names = _load_agent_names() if agent_names is None else agent_names
    sections.append(f"<active_agents>\n{_render_active_agents(names)}\n</active_agents>")
    if reports:
        lines = [
            f'<report agent="{escape(r["agent_name"])}" timestamp="{escape(r["timestamp"])}">'
            f'{escape(r["excerpt"])}</report>'
            for r in reports
        ]
        sections.append("<worker_reports>\n" + "\n".join(lines) + "\n</worker_reports>")
    sections.append(_render_current_turn(latest_text, message_type))

    content = "\n\n".join(sections)
    return [{"role": "user", "content": content}]


# Format conversation transcript into XML tags for LLM context
def _render_conversation_history(transcript: str) -> str:
    history = transcript.strip()
    if not history:
        history = "None"
    return f"<conversation_history>\n{history}\n</conversation_history>"


# Format currently active execution agents into XML tags for LLM awareness
def _render_active_agents(agents: list[str]) -> str:
    if not agents:
        return "None"

    rendered: List[str] = []
    for agent_name in agents:
        name = escape(agent_name or "agent", quote=True)
        rendered.append(f'<agent name="{name}" />')

    return "\n".join(rendered)


# Wrap the current message in appropriate XML tags based on sender type
def _render_current_turn(latest_text: str, message_type: str) -> str:
    tag = "new_agent_message" if message_type == "agent" else "new_user_message"
    body = latest_text.strip()
    return f"<{tag}>\n{body}\n</{tag}>"
