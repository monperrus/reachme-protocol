"""Shared fixtures: a card with two sealed fields, and a key for each person."""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from pyrage import x25519
from ruamel.yaml import YAML

from reachme._cli import main

ROOT = Path(__file__).parent.parent
NUMBER = "+46700000042"  # planted: must never be readable anywhere
USERNAME = "ada.secret.77"


class World:
    """One directory with a card, a route list and everybody's keys."""

    def __init__(self, tmp: Path, capsys: pytest.CaptureFixture[str], mp: pytest.MonkeyPatch):
        self.card, self.routes = tmp / "contact.yaml", tmp / "routes.json"
        self.capsys, self.mp, self.outputs = capsys, mp, ""
        names = ("owner", "friend", "colleague", "stranger")
        self.ids = {name: x25519.Identity.generate() for name in names}
        shutil.copy(ROOT / "examples/contact.yaml", self.card)
        self.edit(lambda c: c.update({"reachme:ownerKey": self.pub("owner")}))

    def pub(self, who: str) -> str:
        return str(self.ids[who].to_public())

    def read(self) -> dict[str, Any]:
        data: dict[str, Any] = YAML(typ="safe", pure=True).load(self.card.read_text())
        return data

    def edit(self, change: Any) -> None:
        data = self.read()
        change(data)
        self.card.write_text(json.dumps(data))

    def run(self, *args: str, stdin: str = "", code: int = 0) -> str:
        self.mp.setattr("sys.stdin", io.StringIO(stdin))
        got = main(list(args))
        out = self.capsys.readouterr()
        self.outputs += out.out + out.err
        assert got == code, out.out + out.err
        return out.out + out.err

    def seal(self, path: str, value: str, *circles: str, unlock: str = "telegram") -> None:
        extra = [a for c in circles for a in ("--circle", c)]
        self.run(
            "seal",
            str(self.card),
            path,
            *extra,
            "--unlock",
            "passkey",
            "--unlock",
            unlock,
            "--hint",
            "Ask me in our chat",
            "--routes",
            str(self.routes),
            stdin=value,
        )

    def grant(self, who: str, circle: str) -> None:
        self.run(
            "grant",
            str(self.card),
            "--routes",
            str(self.routes),
            "--name",
            who,
            "--circle",
            circle,
            "--key",
            self.pub(who),
            "--identity",
            "-",
            stdin=str(self.ids["owner"]),
        )


@pytest.fixture
def world(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> World:
    return World(tmp_path, capsys, monkeypatch)


@pytest.fixture
def sealed(world: World) -> World:
    world.seal("phones/mobile/number", NUMBER, "family-friends")
    world.seal("onlineServices/signal/user", USERNAME, "family-friends", "colleagues")
    world.grant("friend", "family-friends")
    world.grant("colleague", "colleagues")
    return world
