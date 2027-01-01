"""The format page: its example is valid, and it explains every property that the schema allows."""

from __future__ import annotations

import html
import json
import re

from .conftest import ROOT, World

PAGE = (ROOT / "docs/index.html").read_text()
SCHEMA = json.loads((ROOT / "reachme/schema.json").read_text())


def test_example_of_the_page_is_valid(world: World) -> None:
    found = re.search(r'<pre id="example">(.*?)</pre>', PAGE, re.S)
    assert found
    world.card.write_text(html.unescape(found[1]))
    assert world.run("check", str(world.card)) == ""
    assert "1. Email: ada@example.org" in world.run("show", str(world.card))


def test_every_property_is_explained() -> None:
    terms = " ".join(re.findall(r"<dt>(.*?)</dt>", PAGE))
    channel, sealed = (SCHEMA["$defs"][k]["properties"] for k in ("channel", "sealed"))
    names = [k for k in SCHEMA["properties"] if k.startswith("monperrus.net:")]
    assert [n for n in (*names, *channel, *sealed) if n not in terms] == []


def test_page_shows_its_own_address_at_the_top() -> None:
    url = SCHEMA["properties"]["monperrus.net:protocol"]["const"]
    assert url in re.sub(r"<[^>]+>", "", PAGE.partition("<h2>")[0])
