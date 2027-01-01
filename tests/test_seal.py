"""Encryption: who can open a field, who cannot, and that nothing private is ever readable."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pyrage
import pytest

from .conftest import NUMBER, USERNAME, World

PHONE, SIGNAL = "phones/mobile/number", "onlineServices/signal/user"
S = "monperrus.net:sealed"


def opened(w: World, who: str) -> dict[str, str]:
    out = w.run("unseal", str(w.card), "--json", "--identity", "-", stdin=str(w.ids[who]))
    found: dict[str, str] = json.loads(out)
    return found


def test_each_person_opens_only_the_fields_of_their_circle(sealed: World) -> None:
    both = {PHONE: NUMBER, SIGNAL: USERNAME}
    assert opened(sealed, "owner") == both
    assert opened(sealed, "friend") == both
    assert opened(sealed, "colleague") == {SIGNAL: USERNAME}
    assert opened(sealed, "stranger") == {}


def test_nothing_private_is_readable_and_the_rest_stays_readable(sealed: World) -> None:
    sealed.run("check", str(sealed.card))
    for fmt in ("text", "markdown", "footer"):
        sealed.run("show", str(sealed.card), "--format", fmt)
    everything = sealed.card.read_text() + sealed.routes.read_text() + sealed.outputs
    assert NUMBER not in everything and USERNAME not in everything
    assert "AGE-SECRET-KEY" not in everything
    assert sealed.read()["phones"]["mobile"]["monperrus.net:useFor"] == "Short and time-critical"


@pytest.mark.skipif(not shutil.which("age"), reason="needs the stock age command")
def test_stock_age_opens_a_field(sealed: World, tmp_path: Path) -> None:
    armored = sealed.read()["phones"]["mobile"][S]["number"]["age"]
    for who, code in (("friend", 0), ("colleague", 1)):
        key = tmp_path / who
        key.write_text(str(sealed.ids[who]))
        got = subprocess.run(
            ["age", "-d", "-i", str(key)], input=armored, text=True, capture_output=True
        )
        assert got.returncode == code
        assert (got.stdout == NUMBER) == (code == 0)


def test_revoke_locks_the_new_file(sealed: World) -> None:
    sealed.run(
        "revoke",
        str(sealed.card),
        "--routes",
        str(sealed.routes),
        "--name",
        "friend",
        "--identity",
        "-",
        stdin=str(sealed.ids["owner"]),
    )
    assert opened(sealed, "friend") == {}
    assert opened(sealed, "colleague") == {SIGNAL: USERNAME}


def link(w: World, who: str, via: str = "telegram", code: int = 0) -> str:
    return w.run(
        "link",
        str(w.card),
        "--routes",
        str(w.routes),
        "--key",
        w.pub(who),
        "--via",
        via,
        "--identity",
        "-",
        stdin=str(w.ids["owner"]),
        code=code,
    ).strip()


def test_link_opens_only_for_its_reader_and_survives_a_later_grant(sealed: World) -> None:
    url = link(sealed, "friend")
    sealed.grant("stranger", "colleagues")
    assert url.startswith("https://example.org/unlock.html#r=")
    assert NUMBER not in url
    args = ("open-link", str(sealed.card), url, "--json", "--identity", "-")
    assert json.loads(sealed.run(*args, stdin=str(sealed.ids["friend"])))[PHONE] == NUMBER
    sealed.run(*args, stdin=str(sealed.ids["stranger"]), code=1)


def test_link_is_dead_after_revoke(sealed: World) -> None:
    url = link(sealed, "friend")
    sealed.run(
        "revoke",
        str(sealed.card),
        "--routes",
        str(sealed.routes),
        "--name",
        "friend",
        "--identity",
        "-",
        stdin=str(sealed.ids["owner"]),
    )
    out = sealed.run(
        "open-link",
        str(sealed.card),
        url,
        "--json",
        "--identity",
        "-",
        stdin=str(sealed.ids["friend"]),
    )
    assert json.loads(out) == {}


def test_link_refuses_unknown_keys_and_means_the_field_does_not_allow(sealed: World) -> None:
    assert "unknown key" in link(sealed, "stranger", code=1)
    assert "no field" in link(sealed, "friend", via="signal", code=1)


def test_seal_refuses_bad_input_and_leaves_the_file_alone(world: World) -> None:
    before = world.card.read_text()
    base = ("seal", str(world.card))
    tail = ("--circle", "c", "--unlock", "passkey", "--hint", "h", "--routes", str(world.routes))
    world.run(*base, "phones/nope/number", *tail, stdin="x", code=1)
    world.run(*base, PHONE, *tail, stdin="", code=1)
    assert world.card.read_text() == before


def test_grant_refuses_a_second_key_for_a_name_and_a_bad_key(sealed: World) -> None:
    args = (
        "grant",
        str(sealed.card),
        "--routes",
        str(sealed.routes),
        "--name",
        "friend",
        "--circle",
        "family-friends",
        "--identity",
        "-",
    )
    owner = str(sealed.ids["owner"])
    sealed.run(*args, "--key", sealed.pub("stranger"), stdin=owner, code=1)
    sealed.run(*args, "--key", "age1nonsense", stdin=owner, code=1)
    assert opened(sealed, "stranger") == {}


def test_wrong_owner_key_changes_nothing(sealed: World) -> None:
    before = sealed.card.read_text(), sealed.routes.read_text()
    sealed.run(
        "grant",
        str(sealed.card),
        "--routes",
        str(sealed.routes),
        "--name",
        "x",
        "--circle",
        "colleagues",
        "--key",
        sealed.pub("stranger"),
        "--identity",
        "-",
        stdin=str(sealed.ids["stranger"]),
        code=1,
    )
    assert (sealed.card.read_text(), sealed.routes.read_text()) == before


def test_field_ciphertext_is_standard_age(sealed: World) -> None:
    box = sealed.read()["phones"]["mobile"][S]["number"]
    assert pyrage.decrypt(box["age"].encode(), [sealed.ids["friend"]]) == NUMBER.encode()


def test_code_is_short_and_depends_on_the_key(world: World) -> None:
    a, b = (world.run("code", world.pub(w)).strip() for w in ("friend", "stranger"))
    assert a != b and len(a.split()) == 4 and a.replace(" ", "").isdigit()


def test_second_device_needs_a_flag_and_revoke_drops_both(sealed: World) -> None:
    owner = str(sealed.ids["owner"])
    sealed.run("grant", str(sealed.card), "--routes", str(sealed.routes), "--name", "friend",
               "--circle", "family-friends", "--key", sealed.pub("stranger"), "--another-key",
               "--identity", "-", stdin=owner)  # fmt: skip
    assert PHONE in opened(sealed, "friend") and PHONE in opened(sealed, "stranger")
    sealed.run("revoke", str(sealed.card), "--routes", str(sealed.routes), "--name", "friend",
               "--identity", "-", stdin=owner)  # fmt: skip
    assert opened(sealed, "friend") == opened(sealed, "stranger") == {}


def test_field_without_passkey_opens_through_a_link_only(world: World) -> None:
    world.grant("friend", "family-friends")
    world.run("seal", str(world.card), PHONE, "--circle", "family-friends", "--unlock", "signal",
              "--hint", "h", "--routes", str(world.routes), stdin=NUMBER)  # fmt: skip
    assert opened(world, "friend") == {}
    url = link(world, "friend", via="signal")
    out = world.run("open-link", str(world.card), url, "--json", "--identity", "-",
                    stdin=str(world.ids["friend"]))  # fmt: skip
    assert json.loads(out) == {PHONE: NUMBER}
