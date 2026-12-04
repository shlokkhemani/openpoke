"""Provider-issued draft identities and the exact content offered for approval."""
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import sqlite3

_DB = Path(__file__).resolve().parents[2] / "data" / "drafts.sqlite3"


@dataclass(frozen=True)
class Draft:
    account: str
    draft_id: str
    owner: str
    recipient: str
    subject: str
    body: str
    state: str
    review_details: str


def _connect():
    _DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(_DB, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS drafts (
        account TEXT, draft_id TEXT, owner TEXT, recipient TEXT, subject TEXT, body TEXT,
        state TEXT NOT NULL, review_details TEXT NOT NULL, PRIMARY KEY (account, draft_id))""")
    return db


def remember(account, draft_id, owner, recipient, subject, body, review_details=""):
    with closing(_connect()) as db:
        db.execute("INSERT OR IGNORE INTO drafts VALUES (?, ?, ?, ?, ?, ?, 'created', ?)",
                   (account, draft_id, owner, recipient, subject, body, review_details))


def find(account, draft_id) -> Draft | None:
    if not account or not draft_id:
        return None
    with closing(_connect()) as db:
        row = db.execute("SELECT * FROM drafts WHERE account=? AND draft_id=?",
                         (account, draft_id)).fetchone()
    return Draft(**row) if row else None


def iter_shown_drafts(account):
    """Only expose draft text previously displayed for the connected account."""
    if account:
        with closing(_connect()) as db:
            yield from db.execute(
                "SELECT draft_id, owner, recipient, subject, body FROM drafts WHERE account=? AND state='shown'",
                (account,),
            )


def match_content(account, recipient, subject, body) -> Draft | None:
    with closing(_connect()) as db:
        rows = db.execute("""SELECT * FROM drafts WHERE account=? AND recipient=? AND subject=?
            AND body=? AND state IN ('created','shown') LIMIT 2""",
            (account, recipient, subject, body)).fetchall()
    return Draft(**rows[0]) if len(rows) == 1 else None


def transition(draft: Draft, expected: str, state: str) -> bool:
    with closing(_connect()) as db:
        return db.execute("UPDATE drafts SET state=? WHERE account=? AND draft_id=? AND state=?",
                          (state, draft.account, draft.draft_id, expected)).rowcount == 1


def clear():
    with closing(_connect()) as db:
        db.execute("DELETE FROM drafts")


def receipt_id(result):
    """Composio versions wrap Gmail's draft/message resource differently."""
    if not isinstance(result, dict):
        return None
    value = result
    while isinstance(value, dict):
        if value.get("error") or value.get("successful") is False or value.get("success") is False:
            return None
        nested = value.get("data") or value.get("response_data")
        if not isinstance(nested, dict):
            identifier = value.get("id")
            return identifier if isinstance(identifier, str) and identifier.strip() else None
        value = nested
