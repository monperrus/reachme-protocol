"""The format: what `check` accepts and refuses, and what `show` prints."""

from __future__ import annotations

import json
from typing import Any

import pytest

from .conftest import World

P = "monperrus.net:"


def test_example_with_owner_key_is_valid_and_silent(world: World) -> None:
    assert world.run("check", str(world.card)) == ""


def _drop_protocol(c: dict[str, Any]) -> None:
    del c[P + "protocol"]


def _protocol_last(c: dict[str, Any]) -> None:
    c[P + "protocol"] = c.pop(P + "protocol")


def _same_rank(c: dict[str, Any]) -> None:
    c["phones"]["mobile"][P + "rank"] = 1


def _no_number(c: dict[str, Any]) -> None:
    del c["phones"]["mobile"]["number"]


def _typo(c: dict[str, Any]) -> None:
    c["phones"]["mobile"][P + "usefor"] = "x"


def _bad_owner(c: dict[str, Any]) -> None:
    c[P + "ownerKey"] = "age1nonsense"


@pytest.mark.parametrize(
    ("change", "word"),
    [
        (_drop_protocol, "protocol"),
        (_protocol_last, "first"),
        (_same_rank, "rank"),
        (_no_number, "number"),
        (_typo, "usefor"),
        (_bad_owner, "ownerKey"),
    ],
)
def test_bad_cards_are_refused(world: World, change: Any, word: str) -> None:
    world.edit(change)
    assert word in world.run("check", str(world.card), code=1)


def test_value_left_readable_next_to_its_sealed_copy_is_refused(sealed: World) -> None:
    sealed.edit(lambda c: c["phones"]["mobile"].update(number="+46700000099"))
    assert "readable" in sealed.run("check", str(sealed.card), code=1)


def test_invalid_json_is_an_error_not_a_crash(world: World) -> None:
    world.card.write_text("{")
    assert "JSON" in world.run("check", str(world.card), code=1)


def test_show_orders_channels_and_puts_avoided_ones_last(sealed: World) -> None:
    text = sealed.run("show", str(sealed.card))
    order = [text.index(w) for w in ("ada@example.org", "Signal", "Mobile", "Postal", "LinkedIn")]
    assert order == sorted(order)
    assert "https://monperrus.github.io/reachme-protocol/" in text.splitlines()[1]
    assert "Ask me in our chat" in text and "family-friends" in text


def test_show_other_formats(sealed: World) -> None:
    md = sealed.run("show", str(sealed.card), "--format", "markdown")
    assert "1. **Email**" in md and "<mailto:ada@example.org>" in md
    footer = sealed.run("show", str(sealed.card), "--format", "footer")
    assert footer.splitlines() == [
        "Best way to reach me: Email, ada@example.org",
        "All channels: https://example.org/contact",
    ]
    assert json.loads(sealed.run("show", str(sealed.card), "--json"))[0]["label"] == "Email"


def test_markdown_escapes_html(world: World) -> None:
    world.edit(lambda c: c["emails"]["main"].update(label="<script>"))
    assert "<script>" not in world.run("show", str(world.card), "--format", "markdown")
