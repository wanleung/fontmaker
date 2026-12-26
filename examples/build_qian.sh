#!/usr/bin/env bash
# Reproducible stage-1 sample: project with 淺 (EII) and 沐 (ED), exported and proofed.
# Usage: examples/build_qian.sh [OUTDIR]   (default: build/qian)
set -euo pipefail
OUT="${1:-build/qian}"
CJ="${CJTYPE:-cjtype}"
rm -rf "$OUT"
mkdir -p "$OUT"
"$CJ" new "$OUT/project" --family "Qian Sample"
"$CJ" lookup "$OUT/project" EII
"$CJ" compose "$OUT/project" EII
"$CJ" compose "$OUT/project" ED
"$CJ" export "$OUT/project" -o "$OUT/QianSample-Regular.ttf" > "$OUT/inspect.json"
"$CJ" render "$OUT/QianSample-Regular.ttf" 淺沐 -o "$OUT/proof.svg"
"$CJ" render "$OUT/QianSample-Regular.ttf" 淺沐 -o "$OUT/proof.png" --size 160
"$CJ" svg "$OUT/project" 淺 -o "$OUT/qian-preview.svg"
echo "Done: $OUT/QianSample-Regular.ttf (see $OUT/inspect.json, $OUT/proof.png)"
