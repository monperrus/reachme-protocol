"""An Exchange address book as the list of people, against a fake EWS server."""

from __future__ import annotations

import copy
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from reachme import _exchange
from reachme._exchange import M, T

from .conftest import NUMBER, World
from .test_respond import message


class FakeExchange:
    """Like Exchange, it cuts long values in lists and refuses an old change key."""

    def __init__(self) -> None:
        names = ("Ada", "Bob", "Twin", "Twin")
        self.people: list[dict[str, Any]] = [
            {"id": f"i{n}", "change": 0, "name": name, "categories": ["Friends"], "data": None}
            for n, name in enumerate(names)
        ]
        self.writes = 0

    def _item(self, p: dict[str, Any], cut: bool) -> str:
        cats = "".join(f"<t:String>{c}</t:String>" for c in p["categories"])
        data = p["data"]
        value = (data[:255] if cut else data) if data else ""
        value = value.replace("&", "&amp;").replace("<", "&lt;")
        prop = '<t:ExtendedFieldURI PropertyName="reachme" PropertyType="String"/>'
        return (
            f'<t:Contact><t:ItemId Id="{p["id"]}" ChangeKey="{p["change"]}"/>'
            + (f"<t:Categories>{cats}</t:Categories>" if cats else "")
            + (f"<t:ExtendedProperty>{prop}<t:Value>{value}</t:Value></t:ExtendedProperty>")
            * bool(data)
            + f"<t:DisplayName>{p['name']}</t:DisplayName></t:Contact>"
        )

    def post(self, envelope: str) -> str:
        root = ET.fromstring(envelope)
        if (find := root.find(f".//{M}FindItem")) is not None:
            constant = find.find(f".//{T}Constant")
            got = [
                p
                for p in self.people
                if (
                    p["data"]
                    if constant is None
                    else p["name"].lower() == constant.attrib["Value"].lower()
                )
            ]
            items = "".join(self._item(p, cut=True) for p in got)
            start = '<m:RootFolder IncludesLastItemInRange="true">'
            inner = f"{start}<t:Items>{items}</t:Items></m:RootFolder>"
            return self._answer("FindItem", inner)
        asked = root.find(f".//{T}ItemId")
        assert asked is not None
        [item] = [p for p in self.people if p["id"] == asked.attrib["Id"]]
        if root.find(f".//{M}GetItem") is not None:
            return self._answer("GetItem", f"<m:Items>{self._item(item, cut=False)}</m:Items>")
        update = root.find(f".//{M}UpdateItem")
        assert update is not None
        if asked.attrib["ChangeKey"] != str(item["change"]):
            return self._answer("UpdateItem", "", "ErrorIrresolvableConflict")
        for change in update.iter(f"{T}SetItemField"):
            if (value := change.find(f".//{T}Value")) is not None:
                item["data"] = value.text
            else:
                item["categories"] = [s.text for s in change.iter(f"{T}String")]
        for change in update.iter(f"{T}DeleteItemField"):
            if change.find(f"{T}ExtendedFieldURI") is not None:
                item["data"] = None
            else:
                item["categories"] = []
        item["change"] += 1
        self.writes += 1
        return self._answer("UpdateItem", "")

    @staticmethod
    def _answer(operation: str, inner: str, error: str = "") -> str:
        return (
            f'<r xmlns:m="{M[1:-1]}" xmlns:t="{T[1:-1]}"><m:{operation}ResponseMessage '
            f'ResponseClass="{"Error" if error else "Success"}">'
            f"<m:ResponseCode>{error or 'NoError'}</m:ResponseCode>{inner}"
            f"</m:{operation}ResponseMessage></r>"
        )


@pytest.fixture
def exchange(monkeypatch: pytest.MonkeyPatch) -> FakeExchange:
    fake = FakeExchange()
    monkeypatch.setattr(_exchange, "_post", fake.post)
    return fake


def grant(w: World, who: str, name: str, *extra: str, code: int = 0) -> str:
    return w.run(
        *("grant", str(w.card), "--routes", "exchange", "--name", name),
        *("--circle", "family-friends", "--key", w.pub(who), "--identity", "-", *extra),
        stdin=str(w.ids["owner"]),
        code=code,
    )


def seal(w: World) -> None:
    w.run(
        *("seal", str(w.card), "phones/mobile/number", "--circle", "family-friends"),
        *("--unlock", "passkey", "--unlock", "telegram", "--hint", "h", "--routes", "exchange"),
        stdin=NUMBER,
    )


def opens(w: World, who: str) -> bool:
    out = w.run("unseal", str(w.card), "--json", "--identity", "-", stdin=str(w.ids[who]))
    return NUMBER in out


def test_grant_changes_one_contact_and_keeps_its_categories(
    world: World, exchange: FakeExchange
) -> None:
    others = copy.deepcopy(exchange.people[1:])
    seal(world)
    grant(world, "friend", "Ada", "--account", "telegram:1001")
    assert opens(world, "friend")
    assert exchange.writes == 1 and exchange.people[1:] == others
    ada = exchange.people[0]
    assert ada["categories"] == ["Friends", "reachme: family-friends"]
    assert world.pub("friend") in ada["data"] and "telegram:1001" in ada["data"]
    assert NUMBER not in json.dumps(exchange.people)


def test_two_devices_longer_than_a_list_shows_then_revoke(
    world: World, exchange: FakeExchange
) -> None:
    before = [(p["categories"], p["data"]) for p in copy.deepcopy(exchange.people)]
    seal(world)
    grant(world, "friend", "Ada", "--account", "telegram:1001")
    grant(world, "stranger", "Ada", "--another-key")
    assert len(exchange.people[0]["data"]) > 255
    assert opens(world, "friend") and opens(world, "stranger")
    world.run(
        *("revoke", str(world.card), "--routes", "exchange", "--name", "Ada", "--identity", "-"),
        stdin=str(world.ids["owner"]),
    )
    assert not opens(world, "friend") and not opens(world, "stranger")
    assert [(p["categories"], p["data"]) for p in exchange.people] == before


def test_responder_reads_people_from_exchange(world: World, exchange: FakeExchange) -> None:
    seal(world)
    grant(world, "friend", "Ada", "--account", "telegram:1001")
    inbox = world.card.parent / "inbox.json"
    inbox.write_text(json.dumps([message(world.pub("friend"))]))
    out = world.run(
        *("respond", str(world.card), "--routes", "exchange", "--via", "telegram", "--inbox"),
        *(str(inbox), "--state", str(world.card.parent / "s.json"), "--identity", "-"),
        stdin=str(world.ids["owner"]),
    )
    assert len(json.loads(out)["replies"]) == 1


@pytest.mark.parametrize(
    ("name", "word"),
    [
        ("Nobody", "no contact"),
        ("ada", "no contact"),
        ("Twin", "2 contacts"),
        ("<&>", "no contact"),
    ],
)
def test_name_must_point_to_exactly_one_contact(
    world: World, exchange: FakeExchange, name: str, word: str
) -> None:
    seal(world)
    before = world.card.read_text()
    assert word in grant(world, "friend", name, code=1)
    assert exchange.writes == 0 and world.card.read_text() == before


def test_contact_changed_meanwhile_is_an_error(
    world: World, exchange: FakeExchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    seal(world)

    def racing(envelope: str) -> str:
        if "UpdateItem" in envelope:
            exchange.people[0]["change"] += 1
        return exchange.post(envelope)

    monkeypatch.setattr(_exchange, "_post", racing)
    assert "ErrorIrresolvableConflict" in grant(world, "friend", "Ada", code=1)
    assert not opens(world, "friend")


def test_missing_settings_say_what_to_write(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    seal_args = ("seal", str(world.card), "phones/mobile/number", "--circle", "c", "--unlock")
    args = (*seal_args, "passkey", "--hint", "h", "--routes", "exchange")
    assert "[exchange]" in world.run(*args, stdin=NUMBER, code=1)
