"""The card: reading, writing, checking, and walking over its channels and sealed fields."""

from __future__ import annotations

import io
import json
import os
import tempfile
from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path
from typing import Any

import jsonschema
from pyrage import RecipientError, x25519
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import LiteralScalarString

P = "reachme:"
SEALED = P + "sealed"
GROUPS = ("emails", "onlineServices", "phones", "addresses")
PLACEHOLDER = "encrypted: "
Json = dict[str, Any]


class Problem(Exception):
    """An error the user can act on."""


def _yaml() -> YAML:
    """YAML 1.2 that keeps the comments, the order and the quotes of the file."""
    yaml = YAML()
    yaml.width = 10_000
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def _read_card(path: Path) -> Any:
    try:
        return _yaml().load(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise Problem(f"{path}: {e.strerror}") from e
    except (YAMLError, ValueError) as e:
        raise Problem(f"{path}: invalid YAML: {e}") from e


def block(text: str) -> str:
    """A text of several lines, to be written as such."""
    literal: str = LiteralScalarString(text)
    return literal


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise Problem(f"{path}: {e.strerror}") from e
    except ValueError as e:
        raise Problem(f"{path}: invalid JSON: {e}") from e


def load_card(path: Path) -> Json:
    """The card, refused when it breaks a rule."""
    card = _read_card(path)
    if found := problems(card):
        raise Problem("\n".join(f"{path}: {p}" for p in found))
    assert isinstance(card, dict)
    return card


def save_card(path: Path, card: Json) -> None:
    out = io.StringIO()
    _yaml().dump(card, out)
    _replace(path, out.getvalue())


def save(path: Path, data: Any) -> None:
    _replace(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _replace(path: Path, text: str) -> None:
    """Replace the file in one step, so that a crash never leaves half a file."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def channels(card: Json) -> Iterator[tuple[str, str, Json]]:
    for group in GROUPS:
        for key, entry in card.get(group, {}).items():
            yield group, key, entry


def sealed_fields(card: Json) -> Iterator[tuple[str, Json]]:
    """Each encrypted field, as (`phones/mobile/number`, its sealed object)."""
    for group, key, entry in channels(card):
        for field, box in entry.get(SEALED, {}).items():
            yield f"{group}/{key}/{field}", box


def entry_at(card: Json, path: str) -> tuple[Json, str]:
    parts = path.split("/")
    if len(parts) == 3 and parts[0] in GROUPS:
        entry = card.get(parts[0], {}).get(parts[1])
        if isinstance(entry, dict):
            return entry, parts[2]
    raise Problem(f"{path}: no such channel; expected e.g. phones/mobile/number")


def is_public_key(key: str) -> bool:
    try:
        x25519.Recipient.from_str(key)
    except RecipientError:
        return False
    return True


def problems(card: Any) -> list[str]:
    """Every broken rule, one line each; empty when the card is valid."""
    schema = json.loads(files("reachme").joinpath("schema.json").read_text(encoding="utf-8"))
    errors = jsonschema.Draft202012Validator(schema).iter_errors(card)
    found = [f"{'/'.join(map(str, e.absolute_path)) or 'card'}: {e.message[:200]}" for e in errors]
    if found:
        return found
    if next(iter(card)) != P + "protocol":
        found.append(f"{P}protocol must be the first key, so that people see it")
    if (owner := card.get(P + "ownerKey")) and not is_public_key(owner):
        found.append(f"{P}ownerKey: not a valid age public key")
    ranks: dict[int, str] = {}
    for group, key, entry in channels(card):
        rank = entry.get(P + "rank")
        if rank in ranks:
            found.append(f"{group}/{key}: same rank {rank} as {ranks[rank]}")
        elif rank is not None:
            ranks[rank] = f"{group}/{key}"
    for path, _ in sealed_fields(card):
        entry, field = entry_at(card, path)
        if not str(entry.get(field, "")).startswith(PLACEHOLDER):
            found.append(f"{path}: sealed, but a readable value stands next to it")
    return found
