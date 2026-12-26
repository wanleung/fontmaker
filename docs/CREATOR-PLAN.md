# Reverse Cangjie Chinese Typeface Creator

## Handoff prompt

You are building a local Chinese typeface editor. A designer draws a family of reusable vector forms, assembles them into Chinese characters, adjusts individual placements and curves, and exports an installable font. Support creating a typeface from scratch, adding an already encoded Unicode character missing from an existing font, and improving a glyph that the font already contains. Treat this document as the product plan. Inspect the repository, implement in the milestone order below, and demonstrate each milestone through its normal user entry point before reporting it complete.

The first deliverable is an editable project and a real font containing **淺 (U+6DFA)**, generated from **EII**. Implement that vertical slice before expanding the inventory or building the full interface. Report which features work, how to reproduce the result, and any unresolved source evidence. The choices of desktop toolkit and first binary font format below are proposed defaults.

## Starting materials

| Relative path | Purpose |
|---|---|
| `legacy/fontmaker.py` | Working Python CLI that renders sample Cangjie codes or explicit layout expressions to SVG. It has six drawing tokens and twelve sample recipes. Its paths include open strokes, its coordinate system is 100 units square, and placement rules live in the renderer. Keep its sample commands usable while migrating them to the new model. |
| `sources/ocj5/02.htm` and `sources/ocj5/02.TXT` | Fifth-generation manual covering the 24 letters and 90 auxiliary forms (輔助字形). The local legacy text has damaged shape cells. |
| `sources/ocj5/03.TXT` through `05.TXT`, appendices 13–16, letter tables | Rules for taking codes, exceptions, heads, bodies, and lookup candidates. The local `.TXT` and `.htm` files are UTF-8 (converted from Big5/CP950; the manual's user-defined glyphs are Private Use Area code points listed in `docs/big5-eudc-report.md`). Record damaged entries separately when ingesting it. |
| `sources/gif_cg/cg5.txt`, `cg6.txt`, `cg7.txt` | Historical generator design covering indexing, composition instructions, proportions, and exception records. Use these to inform the design. |
| `docs/cangjie5-auxiliary-unicode.md` | Inventory of 90 manual rows with project IDs, examples, Unicode mapping status, and illustration links. Some mappings are candidates, substitutes, or unresolved. |

Use the printed examples to identify a component. Keep provenance and the usage terms of reference illustrations, imported fonts, and distributed outlines. A typeface may supply its own original artwork for every component. [Illustrated manual, section 4](https://www.pascal-man.com/5cjbook/03-4.shtml)

## Product workflows

1. **Create a typeface.** Set family and style names, units per em, ascender, descender, and default advance. Draw components or import their SVG outlines. Place the forms in glyph recipes and proof them in context.
2. **Fill a coverage gap.** Open a supported static font and enter a character, a scalar such as U+6DFA, or a Cangjie code. Read coverage from that font's Unicode cmap. If the code has several matches, show every candidate and its scalar. Selecting a missing character creates an editable glyph at that scalar.
3. **Improve an existing glyph.** Open its current contours for direct editing, or start a component reconstruction with the original as a reference overlay. Keep its original advance by default and let the designer adjust it. Preserve an original snapshot for comparison and restoration.
4. **Compose manually.** When lookup has no recipe, open a blank canvas for the selected character. Search the library by key, form ID, glyph, or example. Pick actual forms, choose a layout, move them, and save the result as a reusable recipe. Allow additional designer-drawn parts and compound components.
5. **Publish.** Save the editable project, preview a proof string, and export a new font file. Reopening the project must recover the construction tree and local edits. Reopening the binary must recover the intended glyph at its Unicode scalar.

## Data and file design

Use a project directory containing a UFO 3 font source, a versioned JSON manifest, and an immutable copy of any source font used for extension. A new typeface can start at 1,000 units per em. Retain the original metrics and coordinate scale when extending a font. Store paths relative to the project so it can move between machines.

| Record | Fields and ownership |
|---|---|
| Form | Stable ID, Cangjie key, role (root, auxiliary, custom, compound, or local variant), example characters, optional Unicode reference with confidence and source, UFO glyph name, and placement box. Each typeface owns its outlines. E01 and E03 remain distinct even if a source represents two forms using the same Unicode character. |
| Glyph | Stable glyph ID, optional Unicode assignment, glyph name, advance and bearings, editable contours or component references, and original-font reference if imported. Library components can remain unencoded. |
| Instance | Stable occurrence ID, referenced glyph or form ID, and affine transform in its parent's coordinate system. Use ordered instances for nesting, overlap, and selection. |
| Recipe | Construction root, optional layout intent, Cangjie code associations, provenance, and target glyph or candidate character. Save actual placements after editing. Allow several candidates per code and several recipes per character. |
| Project | Schema version, font metrics, family/style metadata, source-font fingerprint, glyph identities, and mapping from form IDs to UFO names. |

Keep contours, component geometry and advances in UFO. Use the manifest for Cangjie metadata, identity, provenance, and editing information that UFO cannot express directly. Store each transform once. Use closed filled Bézier outlines for production artwork. Convert SVG coordinates, viewBox, groups, and transforms at import. For SVG strokes, implement stroke expansion or give an actionable import error identifying the unsupported feature. Verify that counters such as the interior of 口 survive import and export.

Validate references and reject component cycles before saving. Save edits as one recoverable project revision, including both UFO and manifest. An interrupted save must leave a readable last-good revision. Keep undo/redo for transforms, path edits, component replacement, and Unicode assignment.

## Composition engine

Build one engine that resolves a glyph into transformed contours for editor preview, SVG, proofing, and font compilation. Suggested first implementation is Python with fontTools and a UFO library, plus a local desktop canvas such as Qt. Keep geometry and persistence independent of GUI code so the CLI and editor exercise the same operations.

Start with horizontal ⿰ and vertical ⿱ splits. Add enclosure, partial enclosure, and overlay with nested children. Use placement boxes, side bearings, and optional fit anchors to seed layouts. Allow optical corrections to scale, translation, proportions, and overlap. Persist the designer's adjustments when the glyph is reopened. Enclosures need an interior placement region: the outer form keeps its dimensions while the inner form fits the opening.

**Worked construction** — Look up EII and choose 淺. Resolve E to E01 (氵) in this recipe. Resolve II to a shared 戔 compound with two separately positioned instances of 戈. Give the water component roughly 30% of the initial width as an editable starting point. Fit and overlap the two 戈 forms by eye. Save the finished glyph at U+6DFA. Create 沐 from the same E01 plus 木 to demonstrate component reuse.

### Worked example — 的 (HAPI, U+7684)

The fifth-generation manual records 的 as HAPI and 白 as HA. Its P table also lists 勾 under PI. Once the designer selects 的, load its explicit recipe ⿰白勺. Looking up HA and PI independently could select 勾 for the right side. [Manual H table](../sources/ocj5/H.htm) · [Manual P table](../sources/ocj5/P.htm)

| Component | Vector forms | Placement |
|---|---|---|
| 白 (HA) | H01 short 撇 and A 日 | Attach the lower end of 撇 to the top edge of 日. Preserve the contact when positioning 白 on the left. |
| 勺 (PI within 的) | P07 勹 and I01 丶 | Place the dot inside the opening of 勹. Position the compound on the right. |

**Acceptance test.** Enter HAPI, select 的, and inspect the two editable children 白 and 勺. Move 勺 and verify that the dot follows. Then move the dot independently and shorten the hook locally in 的. Save and reopen the project, confirm that another use of the shared 勺 retains its original outline, and render U+7684 from the exported font. Inspect the attachment in 白 and the clearance around the dot in 勺 at reading size.

### Shared-code example — 釣 and 鈎 (CPI)

Index both project candidates under CPI (金心戈). Selecting 釣 (U+91E3) loads ⿰金勺 and can reuse the 勺 from 的. Selecting 鈎 (U+920E) loads ⿰金勾. Both right sides use 勹, with 丶 inside 勺 and 厶 inside 勾. Store each recipe against its target scalar. The local C table explicitly lists 釣 at CPI; the shared lookup for 鈎 is user-specified. Preserve source-specific input codes separately from this project lookup. [Manual C table](../sources/ocj5/C.htm)

**Acceptance test.** Enter CPI, select each candidate in turn, and save both glyphs in one font. Reopen the export and render 釣鈎 side by side. Verify that each scalar retains its selected inner shape.

The designer chooses among three editing scopes:

- **Placement.** Moving a selected instance changes its transform in its owning recipe.
- **Local outline edit.** To shorten the lower 戈 in 淺 alone, copy the shared 戔 for this branch, then copy the selected 戈 outline and rebind that occurrence. Keep sibling references shared. A local edit inside a nested compound must affect only the chosen character.
- **Shared edit.** Editing E01 updates all instances linked to that definition. Show the affected characters before applying the change, then invalidate their cached previews. Local copies retain their own outlines.

## Editor and proofing

Provide a character search with coverage status, a searchable component palette, a glyph canvas, a component tree, and an inspector for the selected instance or point. The canvas needs zoom, pan, baseline and em guides, reference overlay, direct drag, keyboard nudge, control-point editing, and undo/redo. Display the editing scope and current tree path so the designer can see whether an operation affects 淺 alone or every use of 戔.

Proof individual glyphs at both drawing and reading sizes. Let the designer enter strings such as 淺淡清淨 to judge weight, spacing, and consistency. Render the project font explicitly and mark missing characters. Include a visible Unicode label for characters unavailable in the operating system's UI font.

## Font import and export

Start end-to-end with static TrueType (.ttf) output. For a new family, generate the required naming, metric, outline, and character mapping tables and a valid missing-glyph entry. Convert cubic curves to quadratic outlines at compilation if needed. Preserve source curves in the project.

For extending a static TrueType font, start the export from the original binary and apply the selected additions or replacements. Preserve existing glyph order, Unicode aliases, metrics, layout behavior, and unrelated outlines wherever the edit permits. Inspect dependencies before replacing an existing glyph used inside other composites. Show which composites inherit its new outline and let the designer preserve their former appearance when needed. Rebuild affected bounds, metrics, mappings and compilation metadata. Regenerate or remove obsolete instructions on edited outlines. Detect unsupported input features before promising a faithful export. Add static CFF/OpenType import and export as a subsequent compatibility milestone with its own fixtures.

Support supplementary-plane scalars, create a suitable full-repertoire cmap, and detect Unicode collisions before export. Write to a new file, reopen it independently, inspect its cmap and metrics, and rasterize from that specific binary. Compare a representative set of untouched glyphs and shaping results against the original. Keep the original binary and the editable source recoverable.

## Implementation sequence and acceptance

| Stage | Deliverable | Pass condition |
|---|---|---|
| 1. Real-font vertical slice | Project model, UFO persistence, E01 and 戈 vectors, nested 戔, EII lookup, CLI font export | A clean checkout can create a project, save and reopen its tree, export a TTF, locate U+6DFA in that file, and render 淺 without fallback. Existing SVG examples still run. |
| 2. Interactive editing | Canvas, component tree, scopes, numeric transforms, local Bézier edits, undo, SVG interchange | Move 氵 in 淺, shorten one nested 戈 locally, undo and redo, then reopen. The other 戈 and a second glyph using the shared compound retain their outlines. |
| 3. Full form library | 24 roots and 90 auxiliary entries with distinct IDs, original editable vectors, examples, evidence and review status | Render a labelled contact sheet of all 114. Every entry has selectable, nonempty artwork. Compare each drawing with the manual and mark any pending visual review. Uncertain Unicode mappings do not block drawing. |
| 4. Existing-font workflow | Coverage browser, missing-character creation, existing-outline editing, reference overlay, safe export | Using a redistributable fixture, add one missing supplementary-plane character and revise one existing character. Verify cmap, outlines, original file integrity, and unaffected shaping. |
| 5. Assisted composition | Fifth-generation lookup index, candidate selection, recipe library, enclosures, manual authoring | Demonstrate an ambiguous code, a known nested recipe, an enclosure, and a Unicode character with no saved recipe. The user can complete and export each selected character. |
| 6. Typeface-wide design | Shared-edit impact preview, proof strings, validation, recovery, packaging | Change E01 and inspect all linked glyphs. Local copies stay independent. Recover from an interrupted save. Open the packaged project on a second machine and reproduce the exported glyphs. |

## Delivery checklist for the implementing LLM

- Provide runnable setup and launch commands, plus a reproducible sample project for 淺.
- Record the dependency versions and supported input/output font formats actually tested.
- Test ID uniqueness, nested transforms, copy-on-write editing, missing references, cycles, save/reopen, Unicode collisions, non-BMP coverage, and true binary rendering.
- Include before/after proofs for one missing character and one redesigned existing character.
- Distinguish catalogued forms, drawn forms, visually reviewed forms, and verified Unicode identifications in progress reports. Count each separately.
- Treat automatic inference of arbitrary layouts, variable fonts, and automatic decomposition of flattened outlines as later work. The first release succeeds when a person can design, refine, save, and use the intended character in a real font.
