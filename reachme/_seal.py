"""Encryption of single fields, with age.

Each field has a key pair of its own. The value is encrypted to the field's key, to the owner and,
when the field allows `passkey`, to every member of its circles: each of them opens it in one step
with any age tool. The field's
secret key is stored beside it, encrypted to the owner: a link sends it to one reader. The link
carries this key and not the value, so that a forged link cannot show a false value: the value
always comes from the published card.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from typing import Any

import pyrage
from pyrage import x25519

from ._card import (
    PLACEHOLDER,
    SEALED,
    Json,
    P,
    Problem,
    block,
    entry_at,
    is_public_key,
    sealed_fields,
)

Routes = list[dict[str, Any]]


class NothingToOpen(Problem):
    """The person is known, but no field of theirs allows this means."""


def recipient(key: str) -> x25519.Recipient:
    if not is_public_key(key):
        raise Problem(f"not a valid age public key: {key[:80]}")
    return x25519.Recipient.from_str(key)


def _open(armored: str, identity: x25519.Identity) -> str | None:
    try:
        return bytes(pyrage.decrypt(armored.encode(), [identity])).decode()
    except pyrage.DecryptError:
        return None


def _armor(text: str, recipients: list[x25519.Recipient]) -> str:
    return block(bytes(pyrage.encrypt(text.encode(), recipients, armored=True)).decode())


def _members(routes: Routes, circles: list[str]) -> list[str]:
    return sorted({r["key"] for r in routes if r["circle"] in circles})


def _fill(card: Json, box: Json, value: str, field: x25519.Identity, routes: Routes) -> None:
    owner = recipient(card[P + "ownerKey"])
    keys = _members(routes, box["circles"]) if "passkey" in box["unlock"] else []
    members = [recipient(k) for k in keys]
    box["age"] = _armor(value, [field.to_public(), owner, *members])
    box["key"] = _armor(str(field), [owner])


def seal(card: Json, path: str, value: str, box: Json, routes: Routes) -> None:
    """Replace the value at `path` by its encrypted form."""
    if not value:
        raise Problem("nothing to seal: give the value on standard input")
    if P + "ownerKey" not in card:
        raise Problem(f"the card has no {P}ownerKey: run `reachme init-key` and add what it prints")
    entry, field = entry_at(card, path)
    group, key = path.split("/")[:2]
    where = f'.{group}["{key}"]["{SEALED}"]["{field}"].age'
    box = {**box, "decrypt": f"yq -r '{where}' contact.yaml | age --decrypt --identity KEY.txt"}
    _fill(card, box, value, x25519.Identity.generate(), routes)
    where = card.get(P + "unlockPage") or card.get(P + "page") or card[P + "protocol"]
    entry[field] = f"{PLACEHOLDER}see {where}"
    entry.setdefault(SEALED, {})[field] = box


def unseal(card: Json, identity: x25519.Identity) -> dict[str, str]:
    """Every field that this identity opens."""
    found = ((path, _open(box["age"], identity)) for path, box in sealed_fields(card))
    return {path: value for path, value in found if value is not None}


def _field_key(path: str, box: Json, owner: x25519.Identity) -> x25519.Identity:
    secret = _open(box["key"], owner)
    if secret is None:
        raise Problem(f"{path}: this is not the owner's key")
    return x25519.Identity.from_str(secret)


def reseal(card: Json, routes: Routes, owner: x25519.Identity, *, new_keys: bool) -> None:
    """Encrypt every field again for the current members. New keys make earlier links useless."""
    for path, box in sealed_fields(card):
        old = _field_key(path, box, owner)
        value = _open(box["age"], old)
        if value is None:
            raise Problem(f"{path}: its stored key does not open it")
        _fill(card, box, value, x25519.Identity.generate() if new_keys else old, routes)


def make_link(card: Json, routes: Routes, key: str, via: str, owner: x25519.Identity) -> str:
    """A link that opens, for the holder of `key` only, their fields that allow `via`."""
    circles = {r["circle"] for r in routes if r["key"] == key}
    if not circles:
        raise Problem("unknown key: compare the code with the person, then run `reachme grant`")
    if P + "unlockPage" not in card:
        raise Problem(f"the card has no {P}unlockPage")
    keys = {
        path: str(_field_key(path, box, owner))
        for path, box in sealed_fields(card)
        if circles & set(box["circles"]) and via in box["unlock"]
    }
    if not keys:
        raise NothingToOpen(f"no field of this person's circles can be unlocked through {via}")
    blob = pyrage.encrypt(json.dumps(keys).encode(), [recipient(key)])
    return f"{card[P + 'unlockPage']}#r={base64.urlsafe_b64encode(blob).decode().rstrip('=')}"


def open_link(card: Json, url: str, identity: x25519.Identity) -> dict[str, str]:
    """What a link shows to its reader; a field whose key has changed since is left out."""
    part = url.partition("#r=")[2]
    try:
        blob = base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
        keys = json.loads(pyrage.decrypt(blob, [identity]))
    except (binascii.Error, pyrage.DecryptError, ValueError) as e:
        raise Problem("this link was not made for this key, or is incomplete") from e
    boxes = dict(sealed_fields(card))
    found = {
        path: _open(boxes[path]["age"], x25519.Identity.from_str(secret))
        for path, secret in keys.items()
        if path in boxes
    }
    return {path: value for path, value in found.items() if value is not None}


def code(key: str) -> str:
    """Twenty digits that two people compare by voice, to check a public key."""
    recipient(key)
    digits = f"{int.from_bytes(hashlib.sha256(key.encode()).digest()) % 10**20:020d}"
    return " ".join(digits[i : i + 5] for i in range(0, 20, 5))
