"""Interaction agent helpers for prompt construction."""

import asyncio
import re
from html import escape, unescape
from pathlib import Path
from typing import Dict, List

from ...services.execution import get_agent_roster, get_execution_agent_logs
from ...services.work_lookup import WorkReference, find_open_work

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


_SHORTLIST_LIMIT = 5
_CONTEXT_REFERENCES = frozenset("it this that these those them one both same yes".split())
_HISTORY_ENTRY = re.compile(
    r"<(user_message|poke_reply|agent_message|conversation_summary)\b[^>]*>(.*?)</\1>", re.S
)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold()))


def _reference_terms(message: str, transcript: str) -> set[str]:
    if _words(message).isdisjoint(_CONTEXT_REFERENCES):
        return set()
    entries = _HISTORY_ENTRY.findall(transcript)
    return _words(unescape(entries[-1][1])) - _QUERY_STOP_WORDS if entries else set()


def _shortlist(names: list[str], message: str, previous: set[str], matches: list[dict[str, str]],
               references: list[WorkReference]) -> list[str]:
    # Keep the first three search matches visible alongside the first two record owners.
    owners = list(dict.fromkeys(item.owner for item in references if item.owner in names))
    matched = [m["agent_name"] for m in matches]
    selected = list(dict.fromkeys(owners[:2] + matched[:3] + owners[2:] + matched[3:]))[:_SHORTLIST_LIMIT]
    current = _words(message) - _QUERY_STOP_WORDS

    ranked = []
    for name in names:
        if name in selected:
            continue
        title = _words(name)
        hits = len(title & current)
        prior_hits = len(title & previous)
        if hits or prior_hits:
            ranked.append((-hits, -prior_hits, name))
    ranked.sort()
    selected.extend(row[-1] for row in ranked[:_SHORTLIST_LIMIT - len(selected)])
    return selected


def _load_agent_names() -> list[str]:
    roster = get_agent_roster()
    roster.load()
    return roster.get_agents()


async def prepare_user_message(latest_text: str, transcript: str) -> List[Dict[str, str]]:
    names = _load_agent_names()
    terms = [w for w in re.findall(r"[^\W_]+", latest_text.casefold()) if w not in _QUERY_STOP_WORDS]
    previous = _reference_terms(latest_text, transcript)
    matches = []
    if names and terms:
        store = get_execution_agent_logs()
        matches = await asyncio.to_thread(store.search_reports, names, " ".join(terms), prior_name_terms=previous)
    references, more = await asyncio.to_thread(find_open_work, latest_text, set(terms)) if terms else ([], False)
    return prepare_message_with_history(latest_text, transcript, agent_names=names, reports=matches,
                                        work_references=references, more_work_matches=more, prior_name_terms=previous)


# Build structured message with conversation history, active agents, and current turn
def prepare_message_with_history(
    latest_text: str,
    transcript: str,
    message_type: str = "user",
    *,
    agent_names: list[str] | None = None,
    reports: list[dict[str, str]] | None = None,
    work_references: list[WorkReference] | None = None,
    more_work_matches: bool = False,
    prior_name_terms: set[str] | None = None,
) -> List[Dict[str, str]]:
    """Compose a message that bundles history, roster, and the latest turn."""
    sections: List[str] = []

    sections.append(_render_conversation_history(transcript))
    names = _load_agent_names() if agent_names is None else agent_names
    if prior_name_terms is None:
        prior_name_terms = _reference_terms(latest_text, transcript)
    shortlist = _shortlist(names, latest_text, prior_name_terms, reports or [], work_references or [])
    counts = f'<roster total_saved="{len(names)}" shown="{len(shortlist)}" />'
    sections.append(f"<active_agents>\n{counts}\n{_render_active_agents(shortlist)}\n</active_agents>")
    excerpts = [match for match in (reports or [])[:3] if match["excerpt"]]
    if excerpts:
        lines = [
            f'<report agent="{escape(r["agent_name"])}" timestamp="{escape(r["timestamp"])}">'
            f'{escape(r["excerpt"])}</report>'
            for r in excerpts
        ]
        sections.append("<worker_reports>\n" + "\n".join(lines) + "\n</worker_reports>")
    if work_references:
        lines = [
            f'<{item.kind} id="{escape(item.identifier)}" owner="{escape(item.owner)}">'
            f'{escape(item.description)}</{item.kind}>'
            for item in work_references
        ]
        more = str(more_work_matches).lower()
        guidance = ("These records identify owners. For a requested change or fresh check, "
                    "dispatch to the matching owner. Use the approved-draft action for a confirmed draft. "
                    "If the user needs to choose between items, ask which one.")
        sections.append(f'<matching_open_work more_matches="{more}">\n{guidance}\n'
                        + "\n".join(lines) + "\n</matching_open_work>")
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
        return ""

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
