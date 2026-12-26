# Reference sources

Local copies of the reference material behind the project. The `.txt`/`.TXT`
files are UTF-8, converted from Big5/CP950 by `tools/convert_big5.py` with line
endings and line numbers unchanged. The manual's own user-defined glyphs (Big5
EUDC) have no standard encoding; they are Private Use Area code points (U+E000…),
listed with their Cangjie codes in [../docs/big5-eudc-report.md](../docs/big5-eudc-report.md).
Cells shown as `??` were already damaged in the originals. The `.htm` pages are
still Big5 and declare it in their `<meta charset>`.

These are third-party works: check their usage terms before redistributing them
outside this repository.

| Folder | Contents | Origin |
|---|---|---|
| `ocj5/` | 第五代倉頡輸入法手冊: letters, 90 auxiliary forms, coding rules, appendices, letter tables (`.htm` and `.TXT`) | 朱邦復工作室 |
| `gif_cg/` | 倉頡輸入法與中文字形產生器: historical character-shape generator design (indexing, composition, proportions, exceptions) | 朱邦復工作室 |
| `data_src/asm/` | 組合語言之藝術 (不二老人): assembly-language book, includes Chinese system implementation background | 開放文學, open-lit.com |
| `data_src/lit_507/` | 中文電腦漫談: background on Chinese computing and Cangjie | 開放文學, open-lit.com (lit 507) |
| `data_src/lit_642/` | 漢字基因: how characters are structured from components | 開放文學, open-lit.com (lit 642) |

The project's own reference table is in [../docs/cangjie5-auxiliary-unicode.md](../docs/cangjie5-auxiliary-unicode.md).
