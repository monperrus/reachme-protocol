"""Google Contacts as the list of people, against a fake People API."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from reachme import _google

from .conftest import NUMBER, World
from .test_respond import message

OTHER = {"key": "Shoe size", "value": "38"}


class FakeGoogle:
    def __init__(self) -> None:
        self.people = [
            self.person(n, name) for n, name in enumerate(("Ada", "Bob", "Twin", "Twin"))
        ]
        self.writes = 0

    @staticmethod
    def person(n: int, name: str) -> dict[str, Any]:
        return {
            "resourceName": f"people/c{n}",
            "etag": "e0",
            "metadata": {"sources": [{"type": "CONTACT", "id": str(n), "etag": "e0"}]},
            "names": [{"displayName": name, "metadata": {"primary": True}}],
            "userDefined": [dict(OTHER)],
        }

    def request(self, method: str, url: str, body: Any, token: str) -> Any:
        assert token == "access"
        if method == "GET":
            half = 2 if "pageToken" in url else 0
            page = {"connections": copy.deepcopy(self.people[half : half + 2])}
            return page if half else {**page, "nextPageToken": "more"}
        assert method == "PATCH" and url.endswith(":updateContact?updatePersonFields=userDefined")
        [p] = [p for p in self.people if f"/{p['resourceName']}:" in url]
        assert body["etag"] == p["etag"] and body["metadata"]["sources"]
        self.writes += 1
        p["userDefined"], p["etag"] = copy.deepcopy(body["userDefined"]), f"e{self.writes}"
        return copy.deepcopy(p)


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    fake = FakeGoogle()
    monkeypatch.setattr(_google, "_request", fake.request)
    monkeypatch.setattr(_google, "_access_token", lambda: "access")
    return fake


def grant(w: World, who: str, name: str, *extra: str, code: int = 0) -> str:
    return w.run(
        *("grant", str(w.card), "--routes", "google", "--name", name, "--circle", "family-friends"),
        *("--key", w.pub(who), "--identity", "-", *extra),
        stdin=str(w.ids["owner"]),
        code=code,
    )


def seal(w: World) -> None:
    w.run(
        *("seal", str(w.card), "phones/mobile/number", "--circle", "family-friends"),
        *("--unlock", "passkey", "--unlock", "telegram", "--hint", "h", "--routes", "google"),
        stdin=NUMBER,
    )


def opens(w: World, who: str) -> bool:
    out = w.run("unseal", str(w.card), "--json", "--identity", "-", stdin=str(w.ids[who]))
    return NUMBER in out


def test_grant_writes_one_contact_and_keeps_its_other_fields(
    world: World, google: FakeGoogle
) -> None:
    seal(world)
    grant(world, "friend", "Ada", "--account", "telegram:1001")
    assert opens(world, "friend")
    assert google.writes == 1
    mine, other = google.people[0]["userDefined"], google.people[1]["userDefined"]
    assert mine[0] == OTHER and other == [OTHER]
    assert mine[1]["key"] == "reachme"
    assert world.pub("friend") in mine[1]["value"] and "telegram:1001" in mine[1]["value"]
    assert NUMBER not in json.dumps(google.people)


def test_responder_reads_people_from_google(world: World, google: FakeGoogle) -> None:
    seal(world)
    grant(world, "friend", "Ada", "--account", "telegram:1001")
    inbox = world.card.parent / "inbox.json"
    inbox.write_text(json.dumps([message(world.pub("friend"))]))
    out = world.run(
        *("respond", str(world.card), "--routes", "google", "--via", "telegram", "--inbox"),
        *(str(inbox), "--state", str(world.card.parent / "s.json"), "--identity", "-"),
        stdin=str(world.ids["owner"]),
    )
    assert len(json.loads(out)["replies"]) == 1


def test_second_device_then_revoke_leaves_the_contact_as_it_was(
    world: World, google: FakeGoogle
) -> None:
    before = copy.deepcopy([p["userDefined"] for p in google.people])
    seal(world)
    grant(world, "friend", "Ada")
    grant(world, "stranger", "Ada", "--another-key")
    assert opens(world, "friend") and opens(world, "stranger")
    world.run(
        *("revoke", str(world.card), "--routes", "google", "--name", "Ada", "--identity", "-"),
        stdin=str(world.ids["owner"]),
    )
    assert not opens(world, "friend") and not opens(world, "stranger")
    assert [p["userDefined"] for p in google.people] == before


@pytest.mark.parametrize(("name", "word"), [("Nobody", "no contact"), ("Twin", "2 contacts")])
def test_name_must_point_to_exactly_one_contact(
    world: World, google: FakeGoogle, name: str, word: str
) -> None:
    seal(world)
    before = world.card.read_text()
    assert word in grant(world, "friend", name, code=1)
    assert google.writes == 0 and world.card.read_text() == before


def test_field_broken_by_hand_is_an_error_that_names_the_contact(
    world: World, google: FakeGoogle
) -> None:
    google.people[1]["userDefined"].append({"key": "reachme", "value": "circle=family-friends"})
    seal_args = ("seal", str(world.card), "phones/mobile/number", "--circle", "c", "--unlock")
    out = world.run(
        *seal_args, "passkey", "--hint", "h", "--routes", "google", stdin=NUMBER, code=1
    )
    assert "Bob" in out
