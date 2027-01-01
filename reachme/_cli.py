"""The `reachme` command."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

import keyring
import keyring.errors
import pyrage
from pyrage import x25519

from . import _exchange, _google, _render, _respond, _seal
from ._card import Problem, load, load_card, save, save_card

ADDRESS_BOOKS = {"google": _google, "exchange": _exchange}
SERVICE, ACCOUNT = "reachme", "owner-identity"
MEANS = ("passkey", "signal", "whatsapp", "telegram", "native-messages")


def _keyring_bus() -> None:
    """A cron job has no D-Bus address: give it the user's."""
    run = f"/run/user/{os.getuid()}"
    os.environ.setdefault("XDG_RUNTIME_DIR", run)
    os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={run}/bus")


def _identity(source: str | None) -> x25519.Identity:
    if source == "-":
        secret: str | None = sys.stdin.read().strip()
    else:
        _keyring_bus()
        try:
            secret = keyring.get_password(SERVICE, ACCOUNT)
        except keyring.errors.KeyringError as e:
            raise Problem(f"the keyring cannot be read: {e}") from e
    if not secret:
        raise Problem("no secret key: run `reachme init-key`, or pipe one with `--identity -`")
    try:
        return x25519.Identity.from_str(secret)
    except pyrage.IdentityError as e:
        raise Problem("the secret key is not a valid age key") from e


def _routes(path: Path) -> _seal.Routes:
    if book := ADDRESS_BOOKS.get(str(path)):
        _keyring_bus()
        people: _seal.Routes = book.load()
        return people
    found = load(path) if path.exists() else []
    need = ("name", "circle", "key")
    if not isinstance(found, list) or not all(
        isinstance(r, dict) and all(isinstance(r.get(k), str) for k in need) for r in found
    ):
        raise Problem(f"{path}: expected a list of objects with name, circle and key")
    return found


def _save_routes(path: Path, routes: _seal.Routes) -> None:
    if book := ADDRESS_BOOKS.get(str(path)):
        book.save(routes)
    else:
        save(path, routes)


def _google_login(a: argparse.Namespace) -> None:
    _keyring_bus()
    _google.login(sys.stdin.read())


def _print_fields(found: dict[str, str], as_json: bool) -> None:
    if as_json:
        print(json.dumps(found, ensure_ascii=False))
    else:
        for path, value in found.items():
            print(f"{path}: {value}")


def _init_key(a: argparse.Namespace) -> None:
    _keyring_bus()
    try:
        if keyring.get_password(SERVICE, ACCOUNT):
            raise Problem("the keyring already holds an owner key; it is never overwritten")
        identity = x25519.Identity.generate()
        keyring.set_password(SERVICE, ACCOUNT, str(identity))
    except keyring.errors.KeyringError as e:
        raise Problem(f"the keyring cannot be used: {e}") from e
    print(identity.to_public())


def _check(a: argparse.Namespace) -> None:
    load_card(a.card)


def _show(a: argparse.Namespace) -> None:
    card = load_card(a.card)
    as_json = json.dumps(_render.rows(card), ensure_ascii=False) if a.json else None
    print(as_json or _render.FORMATS[a.format](card))


def _do_seal(a: argparse.Namespace) -> None:
    card = load_card(a.card)
    box = {"hint": a.hint, "circles": a.circle, "unlock": a.unlock}
    _seal.seal(card, a.path, sys.stdin.read().strip(), box, _routes(a.routes))
    save_card(a.card, card)


def _unseal(a: argparse.Namespace) -> None:
    _print_fields(_seal.unseal(load_card(a.card), _identity(a.identity)), a.json)


def _grant(a: argparse.Namespace) -> None:
    card, routes = load_card(a.card), _routes(a.routes)
    _seal.recipient(a.key)
    if not a.another_key and any(r["name"] == a.name and r["key"] != a.key for r in routes):
        raise Problem(
            f"{a.name} has another key: add --another-key for a second device, or revoke first"
        )
    new: dict[str, Any] = {"name": a.name, "circle": a.circle, "key": a.key}
    if a.account:
        new["account"] = a.account
    if not any(all(r.get(k) == new[k] for k in new) for r in routes):
        routes.append({**new, "verified": date.today().isoformat()})
    _seal.reseal(card, routes, _identity(a.identity), new_keys=False)
    _save_routes(a.routes, routes)
    save_card(a.card, card)


def _revoke(a: argparse.Namespace) -> None:
    card, routes = load_card(a.card), _routes(a.routes)
    left = [r for r in routes if r["name"] != a.name]
    if left == routes:
        raise Problem(f"{a.name}: not in {a.routes}")
    _seal.reseal(card, left, _identity(a.identity), new_keys=True)
    _save_routes(a.routes, left)
    save_card(a.card, card)


def _link(a: argparse.Namespace) -> None:
    card, routes = load_card(a.card), _routes(a.routes)
    print(_seal.make_link(card, routes, a.key, a.via, _identity(a.identity)))


def _open_link(a: argparse.Namespace) -> None:
    _print_fields(_seal.open_link(load_card(a.card), a.url, _identity(a.identity)), a.json)


def _do_respond(a: argparse.Namespace) -> None:
    card, routes = load_card(a.card), _routes(a.routes)
    messages, done = load(a.inbox), load(a.state) if a.state.exists() else []
    if not isinstance(messages, list) or not isinstance(done, list):
        raise Problem("the inbox and the state are both JSON lists")
    asked = [m for m in messages if _respond.request_key(m) and _respond.name_of(m) not in done]
    if not asked:
        return
    replies, pending = _respond.answers(card, routes, asked, a.via, _identity(a.identity))
    for reply in replies if a.send else []:
        _respond.send(a.send, reply)
        done.append(f"{reply['to']}/{reply['message_id']}")
        save(a.state, done)
    shown = [] if a.send else replies
    if shown or pending:
        print(json.dumps({"replies": shown, "pending": pending}, ensure_ascii=False))
    save(a.state, sorted({*done, *map(_respond.name_of, asked)}))


def _code(a: argparse.Namespace) -> None:
    print(_seal.code(a.key))


def _parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog="reachme",
        description="Say how to reach you, in one "
        "machine-readable file with single encrypted fields.",
    )
    sub = top.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name: str, run: Any, about: str, *, card: bool = True) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=about, description=about)
        p.set_defaults(run=run)
        if card:
            p.add_argument("card", type=Path, metavar="CARD", help="the contact.yaml file")
        return p

    def routes(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--routes",
            type=Path,
            required=True,
            metavar="FILE",
            help="who may unlock fields: `exchange`, `google`, or a private file",
        )

    def identity(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--identity",
            choices=["-"],
            help="read the secret age key on standard input (default: the keyring)",
        )

    add(
        "init-key",
        _init_key,
        "create the owner's key in the keyring, print the public one",
        card=False,
    )
    add(
        "google-login",
        _google_login,
        "allow access to Google Contacts; the OAuth client's JSON comes on standard input",
        card=False,
    )
    add("check", _check, "silent when the card is valid; exit 1 and say why when not")
    p = add("show", _show, "print the readable version")
    p.add_argument("--format", choices=list(_render.FORMATS), default="text")
    p.add_argument("--json", action="store_true", help="the ordered channels, as JSON")
    p = add("seal", _do_seal, "encrypt one field; the value comes on standard input")
    p.add_argument("path", metavar="FIELD", help="e.g. phones/mobile/number")
    p.add_argument("--circle", action="append", required=True)
    p.add_argument("--unlock", action="append", required=True, choices=MEANS)
    p.add_argument("--hint", required=True, help="tells people how to get access")
    routes(p)
    p = add("unseal", _unseal, "print the fields that a key opens")
    identity(p)
    p.add_argument("--json", action="store_true")
    p = add("grant", _grant, "let a person open the fields of a circle, after comparing the code")
    p.add_argument("--name", required=True)
    p.add_argument("--circle", required=True)
    p.add_argument("--key", required=True, help="their public key, age1...")
    p.add_argument(
        "--another-key", action="store_true", help="add a second device of a known person"
    )
    p.add_argument("--account", help="the account they write from, e.g. telegram:12345")
    routes(p)
    identity(p)
    p = add("revoke", _revoke, "lock a person out of the next version; old copies stay readable")
    p.add_argument("--name", required=True)
    routes(p)
    identity(p)
    p = add("link", _link, "print the link that answers an `unlock` message")
    p.add_argument("--key", required=True, help="the public key in the message")
    p.add_argument("--via", required=True, choices=MEANS[1:], help="where the message came from")
    routes(p)
    identity(p)
    p = add(
        "respond", _do_respond, "answer the `unlock` messages of known people, report the others"
    )
    p.add_argument("--via", required=True, choices=MEANS[1:])
    p.add_argument("--inbox", type=Path, required=True, help="messages, as `tg.py --json inbox`")
    p.add_argument("--state", type=Path, required=True, help="remembers what was handled")
    routes(p)
    identity(p)
    p.add_argument(
        "--send",
        nargs=argparse.REMAINDER,
        help="last: the command that sends a reply, with {to} and {message_id}; text on stdin "
        "(default: print the replies)",
    )
    p = add("open-link", _open_link, "print what a link opens, without a browser")
    p.add_argument("url", metavar="URL")
    identity(p)
    p.add_argument("--json", action="store_true")
    p = add(
        "code", _code, "print the code to compare with the person, for a public key", card=False
    )
    p.add_argument("key", metavar="KEY")
    return top


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        args.run(args)
    except Problem as e:
        print(f"reachme: {e}", file=sys.stderr)
        return 1
    return 0
