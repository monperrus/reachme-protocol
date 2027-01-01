"""The list of people kept in an Exchange address book (EWS, on-premises servers).

A contact holds its keys in a hidden property `reachme`, and shows a category `reachme: CIRCLE`.
"""

from __future__ import annotations

import base64
import json
import os
import tomllib
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import keyring
import keyring.errors

from ._card import Json, Problem, is_public_key

TYPES = "http://schemas.microsoft.com/exchange/services/2006/types"
MESSAGES = "http://schemas.microsoft.com/exchange/services/2006/messages"
T, M = f"{{{TYPES}}}", f"{{{MESSAGES}}}"
PREFIX = "reachme: "
PROPERTY = (
    '<t:ExtendedFieldURI DistinguishedPropertySetId="PublicStrings" PropertyName="reachme" '
    'PropertyType="String"/>'
)
CATEGORIES, NAME = '<t:FieldURI FieldURI="item:Categories"/>', "contacts:DisplayName"
SHAPE = (
    "<m:ItemShape><t:BaseShape>IdOnly</t:BaseShape><t:AdditionalProperties>"
    f'<t:FieldURI FieldURI="{NAME}"/>{CATEGORIES}{PROPERTY}'
    "</t:AdditionalProperties></m:ItemShape>"
)
EXAMPLE = """
[exchange]
url = "https://mail.example.org/EWS/Exchange.asmx"
username = ["SERVICE", "NAME"]  # where the keyring holds the user name
password = ["SERVICE", "NAME"]  # where the keyring holds the password"""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any) -> None:
        """Never follow: the password would go along."""


def _settings() -> tuple[str, str, str]:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    path = Path(base) / "reachme/config.toml"
    try:
        found = tomllib.loads(path.read_text(encoding="utf-8"))["exchange"]
        url = str(found["url"])
        places = [(str(s), str(n)) for s, n in (found["username"], found["password"])]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Problem(f"{path} needs these lines:{EXAMPLE}") from e
    if not url.startswith("https://"):
        raise Problem(f"{path}: the url must start with https://")
    try:
        user, password = (keyring.get_password(*place) for place in places)
    except keyring.errors.KeyringError as e:
        raise Problem(f"the keyring cannot be read: {e}") from e
    if not user or not password:
        raise Problem(f"the keyring does not hold what {path} names")
    return url, user, password


def _post(envelope: str) -> str:
    url, user, password = _settings()
    login = base64.b64encode(f"{user}:{password}".encode()).decode()
    headers = {"Authorization": f"Basic {login}", "Content-Type": "text/xml; charset=utf-8"}
    request = urllib.request.Request(url, envelope.encode(), headers)
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=60) as response:
            return str(response.read().decode())
    except urllib.error.HTTPError as e:
        raise Problem(f"Exchange answers HTTP {e.code}") from None
    except OSError as e:
        raise Problem(f"Exchange cannot be reached: {type(e).__name__}") from None


def call(operation: str, body: str, attributes: str = "") -> ET.Element:
    """The one answer to a request."""
    root = ET.fromstring(
        _post(
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            f'xmlns:t="{TYPES}" xmlns:m="{MESSAGES}"><s:Header>'
            '<t:RequestServerVersion Version="Exchange2013_SP1"/></s:Header>'
            f"<s:Body><m:{operation} {attributes}>{body}</m:{operation}></s:Body></s:Envelope>"
        )
    )
    answer = root.find(f".//{M}{operation}ResponseMessage")
    if answer is None or answer.get("ResponseClass") != "Success":
        code = "no answer" if answer is None else answer.findtext(f"{M}ResponseCode")
        raise Problem(f"Exchange refuses {operation}: {code}")
    return answer


def _person(item: ET.Element) -> Json:
    found = item.find(f"{T}ItemId")
    assert found is not None
    return {
        "id": found.attrib["Id"],
        "change": found.attrib["ChangeKey"],
        "name": item.findtext(f"{T}DisplayName") or "",
        "categories": [s.text or "" for s in item.iterfind(f"{T}Categories/{T}String")],
        "data": item.findtext(f"{T}ExtendedProperty/{T}Value"),
    }


def _find(restriction: str) -> list[Json]:
    """The contacts that match, each read in full: a list cuts long values."""
    answer = call(
        "FindItem",
        f'{SHAPE}<m:IndexedPageItemView MaxEntriesReturned="1000" Offset="0" '
        f'BasePoint="Beginning"/><m:Restriction>{restriction}</m:Restriction>'
        '<m:ParentFolderIds><t:DistinguishedFolderId Id="contacts"/></m:ParentFolderIds>',
        'Traversal="Shallow"',
    )
    folder = answer.find(f"{M}RootFolder")
    if folder is None or folder.get("IncludesLastItemInRange") != "true":
        raise Problem("Exchange holds more than 1000 matching contacts")
    people = []
    for found in folder.iterfind(f"{T}Items/*"):
        one = quoteattr(_person(found)["id"])
        full = call("GetItem", f"{SHAPE}<m:ItemIds><t:ItemId Id={one}/></m:ItemIds>")
        people += [_person(item) for item in full.iterfind(f"{M}Items/*")]
    return people


def _named(name: str) -> Json:
    value = f"<t:FieldURIOrConstant><t:Constant Value={quoteattr(name)}/></t:FieldURIOrConstant>"
    found = _find(f'<t:IsEqualTo><t:FieldURI FieldURI="{NAME}"/>{value}</t:IsEqualTo>')
    same = [p for p in found if p["name"] == name]  # Exchange ignores the case
    if (n := len(same)) != 1:
        raise Problem(f"{name}: {n or 'no'} contact{'s' * (n > 1)} with exactly this name")
    return same[0]


def _routes_of(person: Json) -> list[Json]:
    try:
        found = [{"name": person["name"], **route} for route in json.loads(person["data"] or "[]")]
        valid = all(r["circle"] and is_public_key(r["key"]) for r in found)
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise Problem(f"Exchange contact {person['name']}: its `reachme` property is not valid")
    return found


def _holders() -> list[Json]:
    return _find(f"<t:Exists>{PROPERTY}</t:Exists>")


def load() -> list[Json]:
    return [route for person in _holders() for route in _routes_of(person)]


def _write(person: Json, routes: list[Json]) -> None:
    kept = [c for c in person["categories"] if not c.startswith(PREFIX)]
    categories = [*kept, *sorted({PREFIX + r["circle"] for r in routes})]
    if routes:
        data = json.dumps([{k: v for k, v in r.items() if k != "name"} for r in routes])
        changes = (
            f"<t:SetItemField>{PROPERTY}<t:Contact><t:ExtendedProperty>{PROPERTY}"
            f"<t:Value>{escape(data)}</t:Value></t:ExtendedProperty></t:Contact></t:SetItemField>"
        )
    else:
        changes = f"<t:DeleteItemField>{PROPERTY}</t:DeleteItemField>"
    if categories:
        strings = "".join(f"<t:String>{escape(c)}</t:String>" for c in categories)
        changes += (
            f"<t:SetItemField>{CATEGORIES}<t:Contact><t:Categories>{strings}</t:Categories>"
            "</t:Contact></t:SetItemField>"
        )
    elif person["categories"]:
        changes += f"<t:DeleteItemField>{CATEGORIES}</t:DeleteItemField>"
    which = f"Id={quoteattr(person['id'])} ChangeKey={quoteattr(person['change'])}"
    call(
        "UpdateItem",
        f"<m:ItemChanges><t:ItemChange><t:ItemId {which}/><t:Updates>{changes}</t:Updates>"
        "</t:ItemChange></m:ItemChanges>",
        'ConflictResolution="NeverOverwrite"',
    )


def save(routes: list[Json]) -> None:
    """Make the contacts say what `routes` says, and write only those that change."""
    holders = _holders()
    known = {p["name"] for p in holders}
    people = holders + [_named(name) for name in sorted({r["name"] for r in routes} - known)]
    for person in people:
        wanted = [r for r in routes if r["name"] == person["name"]]
        if wanted != _routes_of(person):
            _write(person, wanted)
