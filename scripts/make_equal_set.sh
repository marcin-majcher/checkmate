#!/bin/bash
# Builds the equal set from the lichess eval database: 1000 equal positions that
# look like the puzzles, each with a real position one move earlier.
# Takes about 50 minutes; intermediate files go to out/.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="scripts/.venv/bin/python -I"
EVAL=lichess_db_eval.jsonl.zst
PUZZLES=puzzles_1800-2300_top1000.csv
mkdir -p out

$PY scripts/select_dynamic.py scan "$EVAL" out/pool.csv --puzzles "$PUZZLES"
# not every position has a predecessor in the database, so they are looked up
# for several look-alikes of each puzzle and the final choice is made afterwards
$PY scripts/select_dynamic.py pick out/pool.csv out/shortlist.csv --puzzles "$PUZZLES" --rounds 6
$PY scripts/find_predecessors.py "$EVAL" out/shortlist.csv out/shortlist_predecessors.csv
$PY scripts/select_dynamic.py pick out/pool.csv equal_decoys_1000.csv --puzzles "$PUZZLES" \
    --predecessors out/shortlist_predecessors.csv --predecessors-out equal_predecessors.csv
