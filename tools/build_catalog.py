"""Build src/cjtype/data/catalog.json: the 24 letter roots and 90 auxiliary forms.

Sources, both local:
  * sources/ocj5/02.TXT section 4: each row's manual glyph cell, definition,
    examples and note number, plus the numbered notes that follow the tables.
  * docs/cangjie5-auxiliary-unicode.md: project IDs, curated examples, Unicode
    mapping and status, illustration links (rows in the same order as the manual).

Run: python3 tools/build_catalog.py   (rerun after editing either source)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "sources" / "ocj5" / "02.TXT"
TABLE = ROOT / "docs" / "cangjie5-auxiliary-unicode.md"
OUT = ROOT / "src" / "cjtype" / "data" / "catalog.json"

ROOT_KEYS = "ABCDEFGHIJKLMNOPQRSTUVWY"  # X (難) has no shape of its own
CONFIDENCE = {"對應": "match", "候選": "candidate", "IDS 代寫": "ids-substitute", "待核": "unresolved"}
FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")
# The manual's font drew some auxiliary forms in Big5 kana slots.
KANA_STANDINS = set("たださなづでばそぞぢっち")


def real_examples(text: str) -> list[str]:
    """Manual example characters, minus damaged (??) and kana stand-in cells."""
    return [e for e in text.split("、") if e and "?" not in e and not re.search("[\u3040-\u309f]", e)]


def manual_rows():
    lines = MANUAL.read_text("utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("第四節"))
    rows, notes, note_no = [], {}, None
    for no, raw in enumerate(lines[start:], start + 1):
        line = raw.rstrip()
        if line.startswith(" │") and "字  母" not in line:
            cells = [c.strip() for c in line.strip().strip("│").split("│")]
            if len(cells) == 5:
                rows.append({"line": no, "letter": cells[0], "glyph": cells[1], "definition": cells[2],
                             "examples": cells[3], "note": cells[4].translate(FULLWIDTH).strip()})
            continue
        m = re.match(r"\s*([０-９]+)．(.*)", line)
        if m and rows:
            note_no = m.group(1).translate(FULLWIDTH)
            notes[note_no] = m.group(2).strip()
        elif note_no and line.strip() and not line.startswith("練"):
            if line.strip().startswith("上面所舉"):
                note_no = None
            else:
                notes[note_no] += " " + line.strip()
        if line.startswith("練"):
            break
    return rows, notes


def table_rows():
    out = []
    for line in TABLE.read_text("utf-8").splitlines():
        m = re.match(r"\| ([A-Z]\d\d) \| ([^|]*) \| ([^|]*) \| ([^|]*) \| ([^|]*) \| \[圖例\]\(([^)]*)\) \|", line)
        if m:
            fid, examples, glyph, scalar, status, link = (s.strip() for s in m.groups())
            out.append({"id": fid, "examples": [e for e in examples.split("、") if e],
                        "char": "" if glyph == "—" else glyph,
                        "scalar": None if scalar == "—" else scalar, "status": status, "illustration": link})
    return out


def main():
    rows, notes = manual_rows()
    roots = [r for r in rows if r["letter"]]
    aux = [r for r in rows if not r["letter"]]
    table = table_rows()
    if len(roots) != 24 or len(aux) != 90 or len(table) != 90:
        sys.exit(f"expected 24 roots and 90 auxiliary rows, got {len(roots)}, {len(aux)} and table {len(table)}")

    forms = []
    for key, r in zip(ROOT_KEYS, roots):
        m = re.match(r"(.+?)\((.+)\)", r["letter"].replace(" ", ""))
        name, char = (m.group(1), m.group(2)) if m else ("", r["letter"].replace(" ", ""))
        forms.append({
            "id": f"{key}00", "key": key, "role": "root", "char": char, "name": name,
            "examples": real_examples(r["examples"]),
            "unicode_ref": {"scalar": f"U+{ord(char):04X}", "confidence": "match",
                            "source": f"sources/ocj5/02.TXT line {r['line']}"},
            "definition": r["definition"], "manual": _manual(r, notes),
        })
    mismatches = []
    for r, t in zip(aux, table):
        manual_examples = real_examples(r["examples"])
        if manual_examples and t["examples"] and manual_examples[0] not in t["examples"]:
            mismatches.append(f"{t['id']}: manual {manual_examples} vs table {t['examples']}")
        forms.append({
            "id": t["id"], "key": t["id"][0], "role": "auxiliary", "char": t["char"], "name": "",
            "examples": t["examples"],
            "unicode_ref": {"scalar": t["scalar"], "confidence": CONFIDENCE[t["status"]],
                            "source": "docs/cangjie5-auxiliary-unicode.md"},
            "definition": r["definition"], "illustration": t["illustration"], "manual": _manual(r, notes),
        })
    if mismatches:
        sys.exit("manual and table rows are out of step:\n  " + "\n  ".join(mismatches))
    ids = [f["id"] for f in forms]
    assert len(set(ids)) == len(ids) == 114
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"source": [str(MANUAL.relative_to(ROOT)), str(TABLE.relative_to(ROOT))],
                               "forms": forms}, ensure_ascii=False, indent=1) + "\n", "utf-8")
    kana = sum(1 for f in forms if f["manual"]["glyph_cell"] in KANA_STANDINS)
    print(f"wrote {OUT.relative_to(ROOT)}: {len(forms)} forms ({len(roots)} roots, {len(aux)} auxiliary); "
          f"{kana} manual cells use kana stand-ins")


def _manual(r, notes):
    out = {"line": r["line"], "glyph_cell": r["glyph"], "examples": r["examples"]}
    if r["glyph"] in KANA_STANDINS:
        out["glyph_cell_note"] = "kana code point used by the manual's font as a stand-in for this form"
    elif "?" in r["glyph"]:
        out["glyph_cell_note"] = "damaged in the local text (?? cell)"
    if r["note"]:
        out["note"] = {"number": int(r["note"]), "text": notes.get(r["note"], "")}
    return out


if __name__ == "__main__":
    main()
