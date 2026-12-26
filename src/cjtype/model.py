"""Manifest records: Cangjie metadata, identity and provenance that UFO cannot hold.

Ownership rule: contours, components (instances + their transforms), advances and
Unicode assignments live in the UFO. The manifest never duplicates them.
Instance IDs are UFO component identifiers.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from . import SCHEMA_VERSION

ROLES = {"root", "auxiliary", "custom", "compound", "local"}


def parse_scalar(text: str) -> int:
    """Accept 'U+6DFA', '6DFA' (with U+ only), or a single character."""
    text = text.strip()
    m = re.fullmatch(r"[Uu]\+([0-9A-Fa-f]{4,6})", text)
    if m:
        value = int(m.group(1), 16)
    elif len(text) == 1:
        value = ord(text)
    else:
        raise ValueError(f"Not a character or U+ scalar: {text!r}")
    if not (0 <= value <= 0x10FFFF) or 0xD800 <= value <= 0xDFFF:
        raise ValueError(f"Not a Unicode scalar value: {text!r}")
    return value


def format_scalar(value: int) -> str:
    return f"U+{value:04X}"


def glyph_name_for(scalar: int) -> str:
    return f"uni{scalar:04X}" if scalar <= 0xFFFF else f"u{scalar:05X}"


@dataclass
class UnicodeRef:
    scalar: str  # "U+6C35"
    confidence: str  # match | candidate | ids-substitute | unresolved
    source: str


@dataclass
class Form:
    id: str
    key: str  # Cangjie key letter
    role: str
    glyph: str  # glyph ID of the outline that this form owns
    char: str = ""  # display/alias character, e.g. 氵
    examples: list[str] = field(default_factory=list)
    unicode_ref: UnicodeRef | None = None
    hints: dict[str, float] = field(default_factory=dict)  # e.g. {"left_share": 0.3}
    provenance: str = ""
    name: str = ""  # letter name for roots, e.g. 斜 for H
    definition: str = ""  # the manual's definition text
    evidence: dict[str, Any] = field(default_factory=dict)  # manual row, notes, illustration link
    review: str = "pending"  # pending | reviewed | needs-redraw
    review_note: str = ""


@dataclass
class GlyphRecord:
    id: str
    name: str  # UFO glyph name
    origin: str  # drawn | composed | imported | local
    char: str = ""  # alias for compounds, e.g. 戔
    box: list[float] | None = None  # placement box when used as a component
    recipe: str | None = None
    variant_of: str | None = None  # glyph ID this local copy was made from


@dataclass
class Recipe:
    id: str
    kind: str  # character | compound
    glyph: str  # glyph ID it builds
    layout: dict[str, Any]
    target: str | None = None  # U+ scalar for character recipes
    codes: list[str] = field(default_factory=list)
    provenance: str = ""


@dataclass
class Candidate:
    char: str
    scalar: str
    recipe: str
    source: str = ""


@dataclass
class Manifest:
    default_advance: int
    face: list[float]  # default placement region for full-size forms
    schema: int = SCHEMA_VERSION
    source_font: dict[str, Any] | None = None
    forms: dict[str, Form] = field(default_factory=dict)
    glyphs: dict[str, GlyphRecord] = field(default_factory=dict)
    recipes: dict[str, Recipe] = field(default_factory=dict)
    lookup: dict[str, list[Candidate]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Manifest":
        schema = data.get("schema")
        if schema != SCHEMA_VERSION:
            raise ValueError(f"Unsupported manifest schema {schema}; this build reads {SCHEMA_VERSION}")
        forms = {}
        for k, v in data.get("forms", {}).items():
            ref = v.get("unicode_ref")
            forms[k] = Form(**{**v, "unicode_ref": UnicodeRef(**ref) if ref else None})
        return cls(
            default_advance=data["default_advance"],
            face=data["face"],
            schema=schema,
            source_font=data.get("source_font"),
            forms=forms,
            glyphs={k: GlyphRecord(**v) for k, v in data.get("glyphs", {}).items()},
            recipes={k: Recipe(**v) for k, v in data.get("recipes", {}).items()},
            lookup={k: [Candidate(**c) for c in v] for k, v in data.get("lookup", {}).items()},
        )

    def glyph_by_name(self, name: str) -> GlyphRecord | None:
        for record in self.glyphs.values():
            if record.name == name:
                return record
        return None
