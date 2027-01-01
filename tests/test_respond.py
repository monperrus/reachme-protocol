"""The automatic answers: only a known account with its own known key gets one, and only once."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from .conftest import NUMBER, USERNAME, World

FRIEND = 1001


def message(key: str, n: int = 1, sender: int = FRIEND, **other: Any) -> dict[str, Any]:
    """One message as `tg.py --json inbox` prints it."""
    base = {"from": "Friend", "from_id": sender, "out": False, "peer_id": sender, "kind": "dm"}
    return {**base, "message_id": n, "text": f"reachme unlock {key}", **other}


@pytest.fixture
def ready(sealed: World) -> World:
    sealed.run(
        *("grant", str(sealed.card), "--routes", str(sealed.routes), "--name", "friend"),
        *("--circle", "family-friends", "--key", sealed.pub("friend"), "--identity", "-"),
        *("--account", f"telegram:{FRIEND}"),
        stdin=str(sealed.ids["owner"]),
    )
    return sealed


def respond(w: World, *messages: dict[str, Any], extra: tuple[str, ...] = (), code: int = 0) -> Any:
    inbox = w.card.parent / "inbox.json"
    inbox.write_text(json.dumps(messages))
    out = w.run(
        *("respond", str(w.card), "--routes", str(w.routes), "--via", "telegram"),
        *("--inbox", str(inbox), "--state", str(w.card.parent / "state.json"), "--identity", "-"),
        *extra,
        stdin=str(w.ids["owner"]),
        code=code,
    )
    return json.loads(out) if out and not code else out


def test_known_person_gets_a_link_that_opens_and_shows_nothing(ready: World) -> None:
    got = respond(ready, message(ready.pub("friend")))
    assert got["pending"] == []
    [reply] = got["replies"]
    assert (reply["to"], reply["message_id"]) == (FRIEND, 1)
    assert NUMBER not in json.dumps(got) and USERNAME not in json.dumps(got)
    args = ("open-link", str(ready.card), reply["text"], "--json", "--identity", "-")
    assert NUMBER in ready.run(*args, stdin=str(ready.ids["friend"]))


@pytest.mark.parametrize(
    ("who", "sender"),
    [("stranger", FRIEND), ("friend", 2002), ("stranger", 2002), ("colleague", FRIEND)],
    ids=["known account, new key", "known key, other account", "both new", "key of another person"],
)
def test_anyone_else_is_only_reported(ready: World, who: str, sender: int) -> None:
    got = respond(ready, message(ready.pub(who), sender=sender))
    assert got["replies"] == []
    [asked] = got["pending"]
    assert asked["code"] == ready.run("code", ready.pub(who)).strip()
    assert (asked["account"], asked["key"]) == (f"telegram:{sender}", ready.pub(who))


@pytest.mark.parametrize(
    "other",
    [
        {"kind": "group"},
        {"out": True, "from_id": 9},
        {"text": "hello"},
        {"text": "reachme unlock age1bad"},
    ],
    ids=["group", "my own message", "ordinary message", "broken key"],
)
def test_other_messages_are_ignored_silently(ready: World, other: dict[str, Any]) -> None:
    assert respond(ready, message(ready.pub("friend"), **other)) == ""


def test_each_message_is_handled_once(ready: World) -> None:
    first = message(ready.pub("friend"))
    assert respond(ready, first)
    assert respond(ready, first) == ""
    assert len(respond(ready, first, message(ready.pub("friend"), n=2))["replies"]) == 1


def test_revoked_person_is_only_reported(ready: World) -> None:
    ready.run(
        *("revoke", str(ready.card), "--routes", str(ready.routes), "--name", "friend"),
        *("--identity", "-"),
        stdin=str(ready.ids["owner"]),
    )
    assert respond(ready, message(ready.pub("friend")))["replies"] == []


def test_send_command_gets_the_text_and_a_failure_is_retried(ready: World, tmp_path: Path) -> None:
    sent = tmp_path / "sent"
    script = "import sys; open(sys.argv[1], 'a').write(sys.argv[2] + ' ' + sys.stdin.read())"
    asked = message(ready.pub("friend"))
    failing = ("--send", sys.executable, "-c", "raise SystemExit(3)")
    assert "not sent" in respond(ready, asked, extra=failing, code=1)
    working = ("--send", sys.executable, "-c", script, str(sent), "{to}/{message_id}")
    assert respond(ready, asked, extra=working) == ""
    assert sent.read_text().startswith("1001/1 https://example.org/unlock.html#r=")


def test_person_without_a_telegram_field_does_not_block_the_others(ready: World) -> None:
    ready.run(
        *("grant", str(ready.card), "--routes", str(ready.routes), "--name", "stranger"),
        *("--circle", "nothing-here", "--key", ready.pub("stranger"), "--identity", "-"),
        *("--account", "telegram:2002"),
        stdin=str(ready.ids["owner"]),
    )
    blocked = message(ready.pub("stranger"), n=5, sender=2002)
    got = respond(ready, blocked, message(ready.pub("friend")))
    assert [r["to"] for r in got["replies"]] == [FRIEND]
    assert "no field" in got["pending"][0]["problem"]


def test_chat_with_oneself_works_for_trying_it_out(ready: World) -> None:
    assert respond(ready, message(ready.pub("friend"), out=True))["replies"]
