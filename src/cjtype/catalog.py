"""The 114-form Cangjie library: catalog metadata + original starter artwork.

Metadata comes from data/catalog.json (built by tools/build_catalog.py from the
manual and the Unicode reference table). Artwork comes from library.py for the
first hand-drawn forms and from artwork.py for the rest.
"""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

from . import artwork, library
from .model import Form, UnicodeRef

REVIEW_STATES = ("pending", "reviewed", "needs-redraw")
NARROW_LEFT_SHARE = 0.33


@lru_cache(maxsize=1)
def entries() -> list[dict]:
    text = resources.files("cjtype").joinpath("data/catalog.json").read_text("utf-8")
    return json.loads(text)["forms"]


def ids() -> list[str]:
    return [e["id"] for e in entries()]


def artwork_for(form_id: str):
    """(draw(pen), placement box) for a catalog form."""
    hand = {form.id: (drawer, box) for form, drawer, box in library.FORMS}
    if form_id in hand:
        drawer, box = hand[form_id]
        return drawer, list(box)
    return artwork.drawer(form_id)


def form(entry: dict) -> Form:
    ref = entry.get("unicode_ref") or {}
    hand = {f.id: f for f, _, _ in library.FORMS}
    hints = dict(hand[entry["id"]].hints) if entry["id"] in hand else {}
    kind = artwork.ART.get(entry["id"], ("F",))[0]
    if kind == "L" and not hints:
        hints = {"left_share": NARROW_LEFT_SHARE}
    evidence = {"manual": {"source": "sources/ocj5/02.TXT", **entry["manual"]}}
    if entry.get("illustration"):
        evidence["illustration"] = entry["illustration"]
    unresolved = ref.get("confidence") == "unresolved"
    return Form(
        id=entry["id"], key=entry["key"], role=entry["role"], glyph=entry["id"],
        char=entry["char"], examples=list(entry["examples"]),
        unicode_ref=UnicodeRef(ref["scalar"], ref["confidence"], ref["source"]) if ref.get("scalar") else
        (UnicodeRef("", "unresolved", ref.get("source", "")) if unresolved else None),
        hints=hints, name=entry.get("name", ""), definition=entry.get("definition", ""),
        evidence=evidence, review="pending",
        review_note=("Shape inferred from the manual's examples and definition; no Unicode identification. "
                     if unresolved else "") + "Not yet compared with the printed manual.",
        provenance="Original outline, cjtype starter artwork (brush skeleton)",
    )
