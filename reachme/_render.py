"""The readable versions of a card: text, Markdown, an email footer."""

from __future__ import annotations

import html
import re
from typing import Any

from ._card import SEALED, Json, P, channels

_VALUE = {
    "emails": ("address",),
    "phones": ("number",),
    "onlineServices": ("uri", "user"),
    "addresses": ("full",),
}
_NAME = {"emails": "Email", "phones": "Phone", "addresses": "Address"}


def rows(card: Json) -> list[dict[str, Any]]:
    """The channels in order of preference, those to avoid last."""
    found = []
    for group, key, entry in channels(card):
        boxes = entry.get(SEALED, {})
        value = next((entry[f] for f in _VALUE[group] if f in entry and f not in boxes), None)
        box = next(iter(boxes.values()), None)
        found.append(
            {
                "label": entry.get("label") or entry.get("service") or _NAME.get(group, key),
                "kind": group,
                "value": value,
                "rank": entry.get(P + "rank"),
                "useFor": entry.get(P + "useFor"),
                "avoidFor": entry.get(P + "avoidFor"),
                "replyWithin": entry.get(P + "replyWithin"),
                "avoid": entry.get(P + "avoid", False),
                "sealed": box and {k: box[k] for k in ("circles", "unlock", "hint")},
            }
        )
    return sorted(found, key=lambda r: (r["avoid"], r["rank"] is None, r["rank"] or 0))


def _notes(row: dict[str, Any]) -> list[str]:
    notes = [row["useFor"]] if row["useFor"] else []
    if row["avoidFor"]:
        notes.append(f"not for: {row['avoidFor']}")
    if row["replyWithin"]:
        notes.append(f"reply within {row['replyWithin']}")
    if box := row["sealed"]:
        notes.append(f"🔒 for {', '.join(box['circles'])}. {box['hint']}")
    return notes


def _name(card: Json) -> str:
    return str(card.get("name", {}).get("full", "this person"))


def text(card: Json) -> str:
    lines = [f"How to reach {_name(card)}", f"Format: {card[P + 'protocol']}", ""]
    for n, row in enumerate(rows(card), 1):
        mark = "🚫 please avoid" if row["avoid"] else f"{n}."
        lines.append(f"{mark} {row['label']}: {row['value'] or 'encrypted'}")
        lines += [f"   {note}" for note in _notes(row)]
    if policy := card.get(P + "agentPolicy"):
        lines += ["", f"🤖 {policy}"]
    return "\n".join(lines)


def _md(value: str) -> str:
    return re.sub(r"([\\`*_\[\]])", r"\\\1", html.escape(value, quote=False))


def _md_value(row: dict[str, Any]) -> str:
    value = row["value"]
    if value is None:
        return "encrypted"
    if row["kind"] == "emails" and re.fullmatch(r"[\w.+-]+@[\w.-]+", value):
        return f"<mailto:{value}>"
    return f"<{value}>" if re.fullmatch(r"https://[^\s<>]+", value) else _md(value)


def markdown(card: Json) -> str:
    lines = [
        f"*Machine-readable version: this page follows the "
        f"[reachme protocol]({card[P + 'protocol']}).*",
        "",
    ]
    everything = rows(card)
    for n, row in enumerate((r for r in everything if not r["avoid"]), 1):
        notes = "; ".join(_md(note) for note in _notes(row))
        line = f"{n}. **{_md(row['label'])}**: {_md_value(row)}"
        lines.append(f"{line} ({notes})" if notes else line)
    if unlock := card.get(P + "unlockPage"):
        lines += ["", f"[🔓 Unlock the encrypted ones]({unlock})"]
    if avoided := [_md(r["label"]) for r in everything if r["avoid"]]:
        lines += ["", f"🚫 Please avoid: {', '.join(avoided)}."]
    if policy := card.get(P + "agentPolicy"):
        lines += ["", f"🤖 {_md(policy)}"]
    return "\n".join(lines)


def footer(card: Json) -> str:
    lines = []
    best = next((r for r in rows(card) if r["value"] and not r["avoid"]), None)
    if best:
        lines.append(f"Best way to reach me: {best['label']}, {best['value']}")
    if page := card.get(P + "page"):
        lines.append(f"All channels: {page}")
    return "\n".join(lines)


FORMATS = {"text": text, "markdown": markdown, "footer": footer}
