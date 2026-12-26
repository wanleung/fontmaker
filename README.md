# fontmaker / cjtype — Reverse Cangjie typeface creator

Compose Chinese glyphs from reusable vector forms selected by Cangjie code, refine them,
and export a real font. The product plan is in [docs/CREATOR-PLAN.md](docs/CREATOR-PLAN.md); this
repository implements **stage 1** (real-font vertical slice), **stage 2** (interactive editing)
and **stage 3** (the full 114-form library).

## Setup

Python 3.10+ (tested with 3.12.3).

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest            # 60 tests (editor tests run offscreen)
```

Tested dependency versions: fontTools 4.69.1, ufoLib2 0.19.1, skia-pathops 0.9.2,
PySide6-Essentials 6.12.1 (optional `gui` extra, the editor), Pillow 13.0.0 (optional,
PNG proofs), pytest 9.2.0.

## Build the 淺 sample

```sh
CJTYPE=.venv/bin/cjtype examples/build_qian.sh      # writes build/qian/
```

or step by step:

```sh
cjtype new build/p --family "Qian Sample"     # project + starter forms E01 氵, I00 戈, D00 木, R00 口
cjtype lookup build/p EII                      # 淺 U+6DFA
cjtype compose build/p EII                     # builds shared 戔 (cmp.6214), then 淺
cjtype tree build/p 淺                         # construction tree, instance IDs, transforms
cjtype place build/p 淺 uni6DFA.1 --dx -10     # move 氵 within 淺
cjtype compose build/p ED                      # 沐 reuses E01
cjtype compose build/p DII                     # 棧 shares the same 戔
cjtype compose build/p 口 --layout R00         # manual composition (also ⿰E01D00, ⿰氵木 …)
cjtype export build/p -o build/Qian.ttf        # TTF, reopened and reported as JSON
cjtype render build/Qian.ttf 淺沐淡 -o build/proof.png   # from this binary; 淡 reported missing
```

## Edit interactively (stage 2)

```sh
cjtype edit build/p 淺
```

- **Left:** character search by character, U+ scalar or Cangjie code, with coverage
  (in project / recipe / missing), and a component palette filtered by key, form ID,
  glyph or example. Double-click a code result to compose it; "Replace selected
  instance" rebinds the selection.
- **Canvas:** em box, baseline and face guides, optional reference overlay (system
  font). Wheel zooms, middle-drag or Space+drag pans, F fits.
  - **Move (V):** click selects the deepest form, drag moves it, Esc selects the parent,
    arrows nudge (Shift ×10).
  - **Points (P):** click, Shift-click or drag a rectangle to select points; drag or nudge
    them. Handles follow on-curve points.
- **Right:** component tree (instances, glyphs, user counts) and inspector: tree path,
  scope and the characters it affects, numeric transform, Unicode, advance.
- **Bottom:** proof string at 16, 24, 36 and 72 px; missing characters show as U+ boxes.
- **Scope:** **Local** (this character only) copies each shared part on the path
  (copy-on-write) before editing and keeps siblings shared; **Shared** edits the
  definition, after a confirmation that lists every affected character.
- **Undo/redo:** covers drags, nudges, transforms, point edits, component replacement,
  SVG import, Unicode and advance changes. Ctrl+S saves a revision.

The same operations are available from the command line:

```sh
cjtype paths build/p 淺                                   # instance paths
cjtype impact build/p 淺 uni6DFA.2/cmp.6214.2 --outline  # who an edit affects
cjtype points build/p 淺 uni6DFA.2/cmp.6214.2            # outline points
cjtype move-points build/p 淺 uni6DFA.2/cmp.6214.2 --points 2:0 --dy 40   # local by default
cjtype localize / replace / unicode …
cjtype form-export build/p R00 -o kou.svg                # viewBox = placement box
cjtype form-import build/p R00 kou.svg                   # filled shapes; strokes refused
```

## Form library (stage 3)

Every new project contains all 24 letter roots (`A00`–`Y00`, no X) and the 90 auxiliary
forms (`A01`–`Y04`) with original, editable starter outlines.

```sh
cjtype forms build/p                 # ID, character, Unicode + confidence, review status, counts
cjtype forms build/p 戈              # filter by ID, key, character, letter name or example
cjtype contact-sheet build/p -o sheet.png      # labelled sheet of all 114 (.svg without Qt)
cjtype review build/p F02 reviewed --note "matches manual section 4 print"
cjtype library build/p --install     # add missing forms to a project made before stage 3
```

- **Catalog:** `src/cjtype/data/catalog.json`, built by `tools/build_catalog.py` from the
  manual (`sources/ocj5/02.TXT` section 4) and `docs/cangjie5-auxiliary-unicode.md`.
- **Per-form evidence:** the manual's line, its glyph cell, definition, examples and
  numbered note, plus the illustration link. Ten manual cells hold kana code points
  (た, だ, な, づ, で, ば, そ, ぞ, ぢ, っ) that the manual's own font used to draw these
  forms; they are recorded as stand-ins, not as the forms' characters.
- **Artwork:** `src/cjtype/artwork.py`, brush skeletons on a 0–100 grid inside each
  form's placement box. The box kinds are full, narrow left, narrow centre, flat top, flat
  bottom, wide and small; they also seed layouts (narrow-left forms take a third of ⿰).
- **Unicode:** forms keep distinct IDs even when they share a character: E02 and E03 are
  both 氺, and 人 is both O00 and O02. A character used as an alias in a layout
  expression is refused if ambiguous; use the ID. Unresolved Unicode never blocks drawing.
- **Review:** every form starts as `pending`; `reviewed` and `needs-redraw` are recorded
  per form with a note. Reports count catalogued, drawn, visually reviewed and
  Unicode-matched forms separately.

The legacy prototype still works unchanged: `python3 legacy/fontmaker.py EII > eii.svg`.

## Layout

| Path | Role |
|---|---|
| `src/cjtype/model.py` | Manifest records: Form, GlyphRecord, Recipe, Candidate |
| `src/cjtype/project.py` | Project directory, atomic revisions, validation, lookup, composition |
| `src/cjtype/engine.py` | One resolver for preview, proof and export; cycle detection; preview cache |
| `src/cjtype/edits.py` | Undoable transactions, instance paths, Local/Shared scopes, copy-on-write |
| `src/cjtype/svgio.py` | SVG import (viewBox, groups, transforms, fill rules) and export |
| `src/cjtype/editor.py` | PySide6 editor; every change goes through `edits` |
| `src/cjtype/geometry.py` | Placement box → slot transforms, ⿰/⿱ splits |
| `src/cjtype/brush.py` | Skeleton → closed filled Bézier contours (authoring aid for starter art) |
| `src/cjtype/library.py` | Starter forms, 戔 compound, seed recipes and lookup entries |
| `src/cjtype/export.py` | TTF compilation (cu2qu, overlap removal) and independent re-inspection |
| `src/cjtype/proof.py` | SVG/PNG proofs from a binary, missing characters labelled U+XXXX |
| `legacy/fontmaker.py` | Original monoline SVG prototype, kept for its sample commands |
| `docs/` | Product plan and the auxiliary-form Unicode table |
| `sources/ocj5/` | Fifth-generation Cangjie manual (UTF-8) |
| `sources/gif_cg/` | Historical character-shape generator design notes (UTF-8) |
| `tools/convert_big5.py` | Lossless Big5/CP950 → UTF-8 conversion of the reference `.txt` and `.htm` files |
| `sources/data_src/` | Background books: 組合語言之藝術, 中文電腦漫談, 漢字基因 (see `sources/README.md`) |

### Project format

```
PROJECT/CURRENT                         live revision name, replaced atomically
PROJECT/revisions/r000003/font.ufo      UFO 3: contours, components, advances, Unicode
PROJECT/revisions/r000003/manifest.json Cangjie metadata, identity, recipes, provenance
PROJECT/revisions/r000003/COMPLETE      written last
```

The UFO owns geometry. Each instance is a UFO component; its `identifier` is the
instance ID and its transform is stored only there. The manifest holds form IDs,
roles, examples, Unicode references with confidence and source, placement boxes,
layout intent and lookup candidates. A save validates first, writes a new revision
and then moves `CURRENT`; an interrupted save leaves the previous revision live.
The last 5 revisions are kept.

## Status

**Stage 1 (tested):** project create/save/reopen, nested 戔 shared compound, EII, ED
and DII lookup (codes checked against `sources/ocj5/E.TXT` lines 104 and 55,
`sources/ocj5/I.TXT` line 95, `sources/ocj5/D.TXT` line 122), manual prefix expressions,
validation of missing references, duplicate instance IDs, cycles and Unicode collisions,
TTF export with `.notdef`, format 4 and 12 cmaps (supplementary plane), counters (口),
rendering from the exported binary without fallback.

**Stage 3 (tested):** catalogued 114 · drawn 114 · visually reviewed against the
printed manual 0 · Unicode match 79, candidate 18, IDS substitute 1, unresolved 16. All 114
render on the contact sheet with nonempty, closed artwork inside the em, are listed and
openable in the editor's palette, and can be used in compositions by ID, including the
16 forms with no Unicode identification.

**Stage 2 (tested, including through the editor UI with simulated input):** move 氵 in
淺; shorten the lower 戈 locally, which copies 戔 and that 戈 for 淺 only; undo and redo;
save and reopen. The upper 戈, the shared 戔, 棧 and 沐 keep their outlines. Shared
edits ask first, list affected characters and invalidate only their cached previews.
Local copies stay independent of later shared edits. SVG export → import is the
identity and keeps counters; stroked SVGs, text and images are refused with guidance.

Formats: output static TrueType `.ttf` only; SVG for form outlines. No font import yet
(stage 4).

Not yet: visual review of the 114 drawings against the printed manual (a human step);
extending existing fonts and overlaying their
glyphs (stage 4); enclosures and the full manual index (stage 5); typeface-wide impact
review and packaging (stage 6). Undo history lasts for the editing session; saved
revisions are the long-term record.

Known limitations:
- The starter artwork is rough and mechanically generated from brush skeletons. It was
  checked by eye against system-font glyphs for the Unicode identifications, not against
  the printed manual. The 16 unresolved forms are drawn from the manual's examples and
  definitions and are the least certain.
- Non-uniform scaling thins the horizontal strokes of the squashed 戈 in 戔; fix it by
  hand with local edits.
- Points moved by dragging get fractional coordinates; export rounds them.
- The reference overlay uses the system UI font.
