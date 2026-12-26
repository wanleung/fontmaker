# fontmaker / cjtype — Reverse Cangjie typeface creator

Compose Chinese glyphs from reusable vector forms selected by Cangjie code, refine them,
and export a real font. The product plan is in [docs/CREATOR-PLAN.md](docs/CREATOR-PLAN.md); this
repository currently implements **stage 1, the real-font vertical slice**.

## Setup

Python 3.10+ (tested with 3.12.3).

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest            # 34 tests
```

Tested dependency versions: fontTools 4.69.1, ufoLib2 0.19.1, skia-pathops 0.9.2,
Pillow 13.0.0 (optional, PNG proofs), pytest 9.2.0.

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
cjtype compose build/p 口 --layout R00         # manual composition (also ⿰E01D00, ⿰氵木 …)
cjtype export build/p -o build/Qian.ttf        # TTF, reopened and reported as JSON
cjtype render build/Qian.ttf 淺沐淡 -o build/proof.png   # from this binary; 淡 reported missing
```

The legacy prototype still works unchanged: `python3 legacy/fontmaker.py EII > eii.svg`.

## Layout

| Path | Role |
|---|---|
| `src/cjtype/model.py` | Manifest records: Form, GlyphRecord, Recipe, Candidate |
| `src/cjtype/project.py` | Project directory, atomic revisions, validation, lookup, composition, placement |
| `src/cjtype/engine.py` | One resolver for preview, proof and export; cycle detection |
| `src/cjtype/geometry.py` | Placement box → slot transforms, ⿰/⿱ splits |
| `src/cjtype/brush.py` | Skeleton → closed filled Bézier contours (authoring aid for starter art) |
| `src/cjtype/library.py` | Starter forms, 戔 compound, seed recipes and lookup entries |
| `src/cjtype/export.py` | TTF compilation (cu2qu, overlap removal) and independent re-inspection |
| `src/cjtype/proof.py` | SVG/PNG proofs from a binary, missing characters labelled U+XXXX |
| `legacy/fontmaker.py` | Original monoline SVG prototype, kept for its sample commands |
| `docs/` | Product plan and the auxiliary-form Unicode table |
| `sources/ocj5/` | Fifth-generation Cangjie manual (`.TXT` UTF-8, `.htm` Big5) |
| `sources/gif_cg/` | Historical character-shape generator design notes (`.txt` UTF-8, `.htm` Big5) |
| `tools/convert_big5.py` | Lossless Big5/CP950 → UTF-8 conversion of the reference `.txt` files |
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

## Stage 1 status

Works and tested: project create/save/reopen, nested 戔 shared compound, EII and ED
lookup (codes checked against `sources/ocj5/E.TXT` lines 104 and 55, `sources/ocj5/I.TXT` line 95),
manual prefix expressions, numeric placement edits that persist, validation of
missing references, duplicate instance IDs, cycles and Unicode collisions, TTF export
with `.notdef`, format 4 and format 12 cmaps (supplementary plane), counters (口),
rendering from the exported binary without fallback.

Formats: output static TrueType `.ttf` only. No font import yet (stage 4).

Not yet: interactive editor, undo/redo, local copy-on-write outline edits and shared
edit scopes (stage 2); SVG import; full 114-form library (stage 3); extending existing
fonts (stage 4); enclosures and the full manual index (stage 5).

Known limitations: starter artwork is rough and mechanically generated from brush
skeletons. Non-uniform scaling thins the horizontal strokes of the squashed 戈 in 戔;
local variants and fitting by eye are meant to fix that in stage 2.
