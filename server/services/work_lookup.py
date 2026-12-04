"""Find owners of matching reminders and displayed drafts using their existing records."""

from dataclasses import dataclass
from heapq import nsmallest
import re
import sqlite3

from ..logging_config import logger
from .gmail import drafts, get_active_gmail_user_id
from .triggers import get_trigger_service

_WORDS = re.compile(r"[^\W_]+")
_REMINDER_ID = re.compile(r"\b(?:reminder|trigger)\s*(?:id\s*)?[#:]?\s*(\d+)\b", re.I)
_LIMIT = 4


@dataclass(frozen=True)
class WorkReference:
    kind: str
    identifier: str
    owner: str
    description: str

    def excerpt(self, terms: set[str]) -> str:
        if len(self.description) <= 180:
            return self.description
        # Preserve evidence for a match even when it occurs late in a draft.
        parts = (self.description[i:i + 176] for i in range(0, len(self.description), 146))
        best = max(parts, key=lambda part: len(terms.intersection(_WORDS.findall(part.casefold()))))
        return f"…{best}…"


def _records():
    # A failed optional lookup must still allow the other store and report history to serve the turn.
    try:
        for identifier, owner, payload in get_trigger_service().iter_open_reminders():
            yield WorkReference("reminder", str(identifier), owner, payload)
    except sqlite3.Error:
        logger.exception("Could not read reminder ownership")
    try:
        for identifier, owner, recipient, subject, body in drafts.iter_shown_drafts(get_active_gmail_user_id()):
            yield WorkReference("draft", identifier, owner, f"{subject} — {recipient} — {body}")
    except sqlite3.Error:
        logger.exception("Could not read displayed draft ownership")


def find_open_work(message: str, terms: set[str]) -> tuple[list[WorkReference], bool]:
    reminder_ids = set(_REMINDER_ID.findall(message))

    def candidates():
        for item in _records():
            if item.kind == "reminder":
                exact = item.identifier in reminder_ids
            else:
                exact = bool(re.search(r"(?<![\w-])" + re.escape(item.identifier) + r"(?![\w-])", message))
            hits = terms.intersection(_WORDS.findall(f"{item.owner} {item.description}".casefold()))
            if exact or hits:
                rank = (-int(exact), -len(hits), item.kind, item.identifier)
                yield rank, item

    best = nsmallest(_LIMIT + 1, candidates(), key=lambda pair: pair[0])
    references = [WorkReference(item.kind, item.identifier, item.owner, item.excerpt(terms))
                  for _, item in best[:_LIMIT]]
    return references, len(best) > _LIMIT
