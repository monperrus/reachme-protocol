"""Automatic answers to `reachme unlock KEY` messages.

A message is answered only when its sender's account and its key belong to the same known person.
Anything else is reported, so that the owner can compare the code with the person and run
`reachme grant`.
"""

from __future__ import annotations

import re
import subprocess
from typing import Any

from pyrage import x25519

from . import _seal
from ._card import Json, Problem, is_public_key

REQUEST = re.compile(r"\breachme unlock (age1[a-z0-9]+)\b")


def request_key(message: Any) -> str | None:
    """The key in a private message that asks for a link, else None."""
    if not isinstance(message, dict) or message.get("kind") != "dm":
        return None
    to_myself = message.get("peer_id") == message.get("from_id")
    if message.get("out") and not to_myself:
        return None
    found = REQUEST.search(str(message.get("text", "")))
    return found[1] if found and is_public_key(found[1]) else None


def name_of(message: Json) -> str:
    return f"{message['peer_id']}/{message['message_id']}"


def answers(
    card: Json, routes: _seal.Routes, messages: list[Any], via: str, owner: x25519.Identity
) -> tuple[list[Json], list[Json]]:
    """What to reply, and the requests of people who are not known."""
    replies: list[Json] = []
    pending: list[Json] = []
    for m in messages:
        if not (key := request_key(m)):
            continue
        account = f"{via}:{m['from_id']}"
        theirs = [r for r in routes if r["key"] == key and r.get("account") == account]
        where = {"to": m["peer_id"], "message_id": m["message_id"]}
        problem = "unknown person or key"
        if theirs:
            try:
                text = _seal.make_link(card, theirs, key, via, owner)
                replies.append({**where, "text": text})
                continue
            except _seal.NothingToOpen as e:
                problem = str(e)
        about = {"from": m.get("from"), "account": account, "key": key, "problem": problem}
        pending.append({**where, **about, "code": _seal.code(key)})
    return replies, pending


def send(command: list[str], reply: Json) -> None:
    """Run the command that sends one reply; it gets the text on standard input."""
    filled = [
        a.replace("{to}", str(reply["to"])).replace("{message_id}", str(reply["message_id"]))
        for a in command
    ]
    try:
        done = subprocess.run(filled, input=reply["text"], text=True, capture_output=True)
    except OSError as e:
        raise Problem(f"not sent: {e}") from e
    if done.returncode:
        raise Problem(f"not sent to {reply['to']}: {done.stderr.strip()[-300:] or done.returncode}")
