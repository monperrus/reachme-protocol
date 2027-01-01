"""The list of people kept in Google Contacts, in custom fields named `reachme`.

One field is one key of one person: `circle=family-friends; key=age1...; account=telegram:12345`.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import keyring
import keyring.errors

from ._card import Json, Problem, is_public_key

FIELD = "reachme"
PARTS = ("circle", "key", "account", "verified")
SCOPE = "https://www.googleapis.com/auth/contacts"
TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
API = "https://people.googleapis.com/v1/"
STORE = ("reachme", "google-contacts")


def _open(request: urllib.request.Request) -> Any:
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        try:
            error = json.load(e)
        except ValueError:
            error = {}
        about = error.get("error_description") or error.get("error") or e.reason
        about = about.get("message", about) if isinstance(about, dict) else about
        raise Problem(f"Google answers {e.code}: {about}") from e
    except OSError as e:
        raise Problem(f"Google cannot be reached: {e}") from e


def _request(method: str, url: str, body: Any, token: str) -> Any:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    data = None if body is None else json.dumps(body).encode()
    return _open(urllib.request.Request(url, data, headers, method=method))


def _post_form(**form: str) -> Any:
    return _open(urllib.request.Request(TOKEN_URL, urllib.parse.urlencode(form).encode()))


def _access_token() -> str:
    try:
        saved = keyring.get_password(*STORE)
    except keyring.errors.KeyringError as e:
        raise Problem(f"the keyring cannot be read: {e}") from e
    if not saved:
        raise Problem("no access to Google Contacts: run `reachme google-login` first")
    return str(_post_form(grant_type="refresh_token", **json.loads(saved))["access_token"])


def login(client_file: str) -> None:
    """Ask for consent in the browser, then keep the access in the keyring."""
    try:
        client = json.loads(client_file)["installed"]
        known = {"client_id": client["client_id"], "client_secret": client["client_secret"]}
    except (ValueError, KeyError, TypeError) as e:
        raise Problem("expected the JSON file of an OAuth client of type `Desktop app`") from e
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    answer: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if query.get("state") == [state]:
                answer.update({k: v[0] for k, v in query.items()})
            self.send_response(200 if answer else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"You can close this page." if answer else b"Not expected.")

        def log_message(self, *args: Any) -> None:
            """Nothing: the address holds the code."""

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        back = f"http://127.0.0.1:{server.server_port}"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        query = {
            "client_id": known["client_id"],
            "redirect_uri": back,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge.decode().rstrip("="),
            "code_challenge_method": "S256",
        }
        url = f"{AUTH_URL}?{urllib.parse.urlencode(query)}"
        print(f"Allow access in your browser. If it does not open:\n{url}", flush=True)
        webbrowser.open(url)
        while not answer:
            server.handle_request()
    if "code" not in answer:
        raise Problem(f"no access given: {answer.get('error')}")
    got = _post_form(
        grant_type="authorization_code",
        code=answer["code"],
        redirect_uri=back,
        code_verifier=verifier,
        **known,
    )
    if "refresh_token" not in got:
        raise Problem("Google gave no lasting access")
    try:
        keyring.set_password(*STORE, json.dumps({**known, "refresh_token": got["refresh_token"]}))
    except keyring.errors.KeyringError as e:
        raise Problem(f"the keyring cannot be used: {e}") from e


def _name(person: Json) -> str:
    return str(next((n.get("displayName") for n in person.get("names", [])), ""))


def _contacts(token: str) -> list[Json]:
    found: list[Json] = []
    query = {"personFields": "names,userDefined,metadata", "pageSize": "1000"}
    while True:
        url = f"{API}people/me/connections?{urllib.parse.urlencode(query)}"
        page = _request("GET", url, None, token)
        found += page.get("connections", [])
        if not page.get("nextPageToken"):
            return found
        query["pageToken"] = page["nextPageToken"]


def _parse(person: Json, text: str) -> Json:
    parts = [p.partition("=") for p in text.split(";") if p.strip()]
    route: Json = {k.strip(): v.strip() for k, _, v in parts}
    if not route.get("circle") or not is_public_key(route.get("key", "")):
        raise Problem(f"Google contact {_name(person)}: its `{FIELD}` field is not valid: {text}")
    return {"name": _name(person), **route}


def _format(route: Json) -> str:
    return "; ".join(f"{k}={route[k]}" for k in PARTS if route.get(k))


def _routes_of(person: Json) -> list[Json]:
    fields = person.get("userDefined", [])
    return [_parse(person, f.get("value", "")) for f in fields if f.get("key") == FIELD]


def load() -> list[Json]:
    return [route for person in _contacts(_access_token()) for route in _routes_of(person)]


def save(routes: list[Json]) -> None:
    """Make the contacts say what `routes` says, and write only those that change."""
    for value in (str(r[k]) for r in routes for k in PARTS if r.get(k)):
        if ";" in value or "=" in value:
            raise Problem(f"{value}: `;` and `=` are not possible here")
    token = _access_token()
    people = _contacts(token)
    for name in {r["name"] for r in routes}:
        if (n := sum(_name(p) == name for p in people)) != 1:
            raise Problem(f"{name}: {n or 'no'} contact{'s' * (n > 1)} with exactly this name")
    for person in people:
        wanted = [r for r in routes if r["name"] == _name(person)]
        if wanted == _routes_of(person):
            continue
        others = [f for f in person.get("userDefined", []) if f.get("key") != FIELD]
        body = {
            **{k: person[k] for k in ("resourceName", "etag", "metadata")},
            "userDefined": [*others, *({"key": FIELD, "value": _format(r)} for r in wanted)],
        }
        url = f"{API}{person['resourceName']}:updateContact?updatePersonFields=userDefined"
        _request("PATCH", url, body, token)
