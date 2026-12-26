"""Starter library: original outlines for a few forms, plus seed recipes and lookups.

All artwork here is original to this project (drawn from brush skeletons in
font units on a 1000 UPM em, y up). Coordinates are placement-box relative to
the face box FACE unless a form declares its own narrower box.
"""
from __future__ import annotations

from .brush import Stroke, draw_rect, draw_stroke
from .model import Candidate, Form, GlyphRecord, Recipe, UnicodeRef

UPM = 1000
ASCENDER = 880
DESCENDER = -120
DEFAULT_ADVANCE = 1000
FACE = [50.0, -70.0, 950.0, 830.0]

REF_TABLE = "docs/cangjie5-auxiliary-unicode.md"
MANUAL = "sources/ocj5/02.htm"


def _strokes_drawer(strokes):
    def draw(pen):
        for s in strokes:
            draw_stroke(pen, s)
    return draw


def _draw_kou(pen):
    draw_rect(pen, 160, 60, 840, 720)
    draw_rect(pen, 240, 140, 760, 640, counter=True)


# 氵 (E01): three strokes in a narrow box.
WATER_BOX = [50.0, -70.0, 330.0, 830.0]
WATER = [
    Stroke(((105, 745), (175, 715), (235, 660)), (46, 86, 62)),
    Stroke(((75, 520), (145, 492), (200, 440)), (46, 86, 62)),
    Stroke(((85, 20), (180, 150), (300, 330)), (92, 64, 26)),
]

# 戈 (I root): horizontal, curved hook, sweep, dot.
GE = [
    Stroke(((90, 470), (905, 525)), (70, 70)),
    Stroke(((420, 800), (445, 420), (600, 120), (845, -35)), (80, 76, 60)),
    Stroke(((840, -30), (880, 50), (900, 160)), (60, 36, 18)),
    Stroke(((775, 335), (590, 100), (120, -45)), (80, 58, 26)),
    Stroke(((690, 780), (745, 750), (800, 690)), (42, 80, 64)),
]

# 木 (D root).
MU = [
    Stroke(((85, 545), (915, 545)), (70, 70)),
    Stroke(((500, 815), (500, -60)), (80, 80)),
    Stroke(((480, 520), (330, 230), (80, 40)), (74, 54, 24)),
    Stroke(((520, 520), (680, 240), (925, 60)), (34, 60, 92)),
]

# (form, drawer). Glyph IDs equal UFO names for drawn forms.
FORMS = [
    (Form(id="E01", key="E", role="auxiliary", glyph="E01", char="氵",
          examples=["潮", "染", "蕩"],
          unicode_ref=UnicodeRef("U+6C35", "match", REF_TABLE),
          hints={"left_share": 0.3},
          provenance=f"Original outline; identification from {MANUAL} section 4 row E01"),
     _strokes_drawer(WATER), WATER_BOX),
    (Form(id="I00", key="I", role="root", glyph="I00", char="戈",
          examples=["戈", "我", "戔"],
          unicode_ref=UnicodeRef("U+6208", "match", MANUAL),
          provenance="Original outline of the I letter root 戈"),
     _strokes_drawer(GE), FACE),
    (Form(id="D00", key="D", role="root", glyph="D00", char="木",
          examples=["木", "沐", "林"],
          unicode_ref=UnicodeRef("U+6728", "match", MANUAL),
          provenance="Original outline of the D letter root 木"),
     _strokes_drawer(MU), FACE),
    (Form(id="R00", key="R", role="root", glyph="R00", char="口",
          examples=["口", "品", "回"],
          unicode_ref=UnicodeRef("U+53E3", "match", MANUAL),
          provenance="Original outline of the R letter root 口 (has a counter)"),
     _draw_kou, FACE),
]

# 戔: shared compound, two separately placed 戈. Slots fitted by eye.
JIAN = GlyphRecord(id="cmp.6214", name="cmp.6214", origin="composed", char="戔",
                   box=list(FACE), recipe="r.cmp.6214")

RECIPES = [
    Recipe(id="r.cmp.6214", kind="compound", glyph="cmp.6214", codes=["II"],
           layout={"op": "⿱", "share": 0.5, "children": [
               {"ref": "I00", "slot": [150, 400, 880, 830]},
               {"ref": "I00", "slot": [50, -70, 950, 420]},
           ]},
           provenance="Project recipe: 戔 = ⿱戈戈; code II per sources/ocj5/I.TXT line 95"),
    Recipe(id="r.6DFA.EII", kind="character", glyph="uni6DFA", target="U+6DFA", codes=["EII"],
           layout={"op": "⿰", "share": 0.3, "overlap": 0.02, "children": [
               {"ref": "E01"}, {"ref": "cmp.6214"}]},
           provenance="Project recipe: 淺 = ⿰氵戔 (EII), plan worked construction"),
    Recipe(id="r.68E7.DII", kind="character", glyph="uni68E7", target="U+68E7", codes=["DII"],
           layout={"op": "⿰", "share": 0.42, "overlap": 0.02, "children": [
               {"ref": "D00"}, {"ref": "cmp.6214"}]},
           provenance="Project recipe: 棧 = ⿰木戔 (DII), second user of the shared 戔"),
    Recipe(id="r.6C90.ED", kind="character", glyph="uni6C90", target="U+6C90", codes=["ED"],
           layout={"op": "⿰", "share": 0.3, "overlap": 0.02, "children": [
               {"ref": "E01"}, {"ref": "D00"}]},
           provenance="Project recipe: 沐 = ⿰氵木 (ED), demonstrates E01 reuse"),
]

LOOKUP = {
    "EII": [Candidate("淺", "U+6DFA", "r.6DFA.EII", "sources/ocj5/E.TXT line 104")],
    "ED": [Candidate("沐", "U+6C90", "r.6C90.ED", "sources/ocj5/E.TXT line 55")],
    "DII": [Candidate("棧", "U+68E7", "r.68E7.DII", "sources/ocj5/D.TXT line 122")],
}
