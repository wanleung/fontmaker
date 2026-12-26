"""Convert the Big5/CP950 reference .txt and .htm files to UTF-8, losslessly.

Big5 user-defined characters (EUDC, lead bytes 0x81–0xA0 and 0xFA–0xFE)
are the manual's own glyphs with no standard encoding. They are mapped to the
Private Use Area with the Microsoft CP950 EUDC layout (FA40 → U+E000, etc.), so
the original bytes can be recovered. Every occurrence is listed in a report with
the Cangjie code printed beside it in the manual, for later identification.

Usage: python3 tools/convert_big5.py [--report docs/big5-eudc-report.md] [--cj5 DB] [--check]
Line endings and everything else stay equivalent. In HTML the only other change is
the <meta> charset declaration, big5 → utf-8. Files already in UTF-8 are skipped.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "sources"
TRAILS = list(range(0x40, 0x7F)) + list(range(0xA1, 0xFF))  # 157 per row
# (first lead, last lead, PUA start) in Microsoft CP950 order.
EUDC_AREAS = [(0xFA, 0xFE, 0xE000), (0x8E, 0xA0, 0xE311), (0x81, 0x8D, 0xEEB8)]  # C6A1–C8FE not handled
KEY_NAMES = dict(zip("日月金木水火土斜點交叉縱橫鉤人心手口側並仰紐方重卜", "ABCDEFGHIJKLMNOPQRSTUVWXY"))
KEY_NAMES.update(dict(zip("竹戈十大中一弓尸廿山女田難", "HIJKLMNSTUVWX")))
SUFFIXES = {".txt", ".htm", ".html"}
HTML_SUFFIXES = {".htm", ".html"}
# The charset value inside a <meta ...> tag; group 1 is everything up to the value.
META_BIG5 = re.compile(r"(<meta\b[^>]*?charset=[\"']?)big5(?=[\"';\s/>])", re.I)
META_UTF8 = re.compile(r"(<meta\b[^>]*?charset=[\"']?)utf-8(?=[\"';\s/>])", re.I)
NAME_RUN = re.compile(r"[\s│|]*([" + "".join(KEY_NAMES) + "]+)")


def eudc_to_pua(lead: int, trail: int) -> str | None:
    if trail not in TRAILS:
        return None
    for first, last, start in EUDC_AREAS:
        if first <= lead <= last:
            return chr(start + (lead - first) * 157 + TRAILS.index(trail))
    return None


def pua_to_eudc(ch: str) -> bytes | None:
    cp = ord(ch)
    for first, last, start in EUDC_AREAS:
        index = cp - start
        if 0 <= index < (last - first + 1) * 157:
            return bytes([first + index // 157, TRAILS[index % 157]])
    return None


def decode(data: bytes, path: Path):
    """Decode CP950, mapping EUDC to PUA. Returns (text, occurrences)."""
    out, occurrences = [], []
    pos = 0
    while pos < len(data):
        try:
            out.append(data[pos:].decode("cp950"))
            break
        except UnicodeDecodeError as err:
            bad = pos + err.start
            out.append(data[pos:bad].decode("cp950"))
            pua = eudc_to_pua(data[bad], data[bad + 1]) if bad + 1 < len(data) else None
            if pua is None:
                raise ValueError(f"{path}: byte {bad} ({data[bad:bad + 2].hex()}) is neither CP950 nor EUDC")
            line = data[:bad].count(b"\n") + 1
            occurrences.append((path, line, data[bad:bad + 2].hex().upper(), pua, bad))
            out.append(pua)
            pos = bad + 2
    return "".join(out), occurrences


def check_lossless(text: str, data: bytes, path: Path) -> int:
    """Prove the decoded text holds everything in the original bytes.

    Re-encodes character by character and compares with the original. The only
    difference allowed is a CP950 duplicate: two Big5 codes for one character
    (e.g. F9F9 and A2A4 both mean ═ U+2550). Returns how many were found.
    """
    pos, duplicates = 0, 0
    for ch in text:
        eudc = pua_to_eudc(ch) if 0xE000 <= ord(ch) <= 0xF8FF else None
        enc = eudc if eudc else ch.encode("cp950")
        orig = data[pos:pos + len(enc)]
        if orig != enc:
            if len(orig) == 2 and orig.decode("cp950", errors="replace") == ch:
                duplicates += 1
            else:
                raise ValueError(f"{path}: byte {pos} ({orig.hex()}) does not round-trip; nothing written")
        pos += len(enc)
    if pos != len(data):
        raise ValueError(f"{path}: length mismatch after re-encoding; nothing written")
    return duplicates


TAG = re.compile(r"<[^>]*>|&nbsp;")


def manual_code(text: str, index: int) -> str:
    """Cangjie key names printed right after the glyph at text[index], as letters."""
    after = TAG.sub(" ", text[index + 1:index + 400])
    m = NAME_RUN.match(after)
    return "".join(KEY_NAMES[c] for c in m.group(1)) if m else ""


def pua_rows(path: Path, text: str):
    """One report row per Private Use Area glyph that came from Big5 EUDC."""
    for index, ch in enumerate(text):
        eudc = pua_to_eudc(ch) if 0xE000 <= ord(ch) <= 0xF8FF else None
        if eudc:
            line = text.count("\n", 0, index) + 1
            yield (path, line, eudc.hex().upper(), ch, manual_code(text, index))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", default=str(ROOT / "docs" / "big5-eudc-report.md"))
    ap.add_argument("--cj5", default="/usr/share/ibus-table/tables/cangjie5.db",
                    help="optional ibus-table Cangjie 5 database for code → character candidates")
    ap.add_argument("--check", action="store_true", help="only report, do not rewrite files")
    args = ap.parse_args(argv)

    files = sorted(p for p in SOURCES.rglob("*") if p.is_file() and p.suffix.lower() in SUFFIXES)
    rows, pending, skipped, duplicates = [], [], 0, 0
    for path in files:
        data = path.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is not None:
            # Already UTF-8: list Private Use Area glyphs a previous run produced.
            skipped += 1
            rows.extend(pua_rows(path, text))
            continue
        text, _ = decode(data, path)
        rows.extend(pua_rows(path, text))
        duplicates += check_lossless(text, data, path)
        if path.suffix.lower() in HTML_SUFFIXES:
            text, n = META_BIG5.subn(lambda m: m.group(1) + "utf-8", text)
            if n == 0:
                raise ValueError(f"{path}: no big5 <meta> charset declaration to update")
        pending.append((path, text))

    # Every file has passed its checks before any file is rewritten.
    if not args.check:
        for path, text in pending:
            path.write_bytes(text.encode("utf-8"))
    converted = len(pending)

    db = None
    if Path(args.cj5).is_file():
        db = sqlite3.connect(args.cj5)

    def candidates(code):
        if not db or not code:
            return ""
        chars = [r[0] for r in db.execute(
            "select phrase from phrases where tabkeys=? order by freq desc", (code.lower(),))]
        return " ".join(f"{c} U+{ord(c):04X}" for c in chars[:6])

    report = [
        "# Big5 user-defined characters in the reference texts",
        "",
        "Generated by `tools/convert_big5.py` when the `.txt` and `.htm` files under `sources/` were",
        "converted from Big5/CP950 to UTF-8. These byte pairs are user-defined (EUDC)",
        "glyphs of the original manual. They are stored as Private Use Area code points",
        "using the Microsoft CP950 EUDC layout, so the original bytes are recoverable.",
        "Decoding them as Big5-HKSCS gives characters whose Cangjie codes do not match",
        "the manual, so HKSCS was not used.",
        "",
        "Manual code: the key names printed after the glyph, read as Cangjie letters",
        "(blank where the line gives none). Candidates: characters with that code in the",
        "ibus-table Cangjie 5 dictionary; unverified until compared with the printed manual.",
        "Cells that were already `??` in the original files are damaged and are not listed.",
        "",
        "| File | Line | Big5 | PUA | Manual code | Cangjie 5 candidates |",
        "|---|---|---|---|---|---|",
    ]
    for p, line, hexbytes, pua, code in rows:
        rel = p.relative_to(ROOT).as_posix()
        report.append(f"| `{rel}` | {line} | {hexbytes} | U+{ord(pua):04X} | {code} | {candidates(code)} |")
    report.append("")
    if not args.check:
        Path(args.report).write_text("\n".join(report), "utf-8")
    print(f"converted {converted}, already UTF-8 {skipped}, EUDC occurrences {len(rows)}, "
          f"duplicate Big5 codes normalised {duplicates}")
    if args.check:
        print("\n".join(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
