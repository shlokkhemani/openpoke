"""Originating chat turn shared with the worker tasks it submits."""
from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import uuid4

from ..services.conversation import get_conversation_log


@dataclass
class DispatchTurn:
    id: str = field(default_factory=lambda: uuid4().hex)
    started: bool = False
    superseded: bool = False

    def worker_started(self) -> None:
        # Tasks from the same turn share an event loop. No await between test and update.
        if not self.started:
            get_conversation_log().record_reply("I’m working on your request now.")
            self.started = True


current_turn: ContextVar[DispatchTurn | None] = ContextVar("dispatch_turn", default=None)


# OpenPoke serves one shared conversation. A newer user turn can withdraw a
# pending approval until the provider call begins.
_latest_user_turn: DispatchTurn | None = None


def begin_user_turn() -> DispatchTurn:
    global _latest_user_turn
    if _latest_user_turn is not None:
        _latest_user_turn.superseded = True
    _latest_user_turn = DispatchTurn()
    return _latest_user_turn
