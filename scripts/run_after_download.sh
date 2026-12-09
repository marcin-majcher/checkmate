#!/bin/bash
# Waits for the wget download to finish, then builds the 1000-position set.
cd "$(dirname "$0")"
SRC=../lichess_db_eval.jsonl.zst
EXPECTED=22553228074
tail --pid="$1" -f /dev/null
SIZE=$(stat -c %s "$SRC")
if [ "$SIZE" != "$EXPECTED" ]; then
  echo "FAILED: size $SIZE != $EXPECTED" > ../out/run.status; exit 1
fi
echo "RUNNING since $(date)" > ../out/run.status
if .venv/bin/python -I select_dynamic.py "$SRC" ../equal_decoys_1000.csv --puzzles ../puzzles_1800-2300_top1000.csv > ../out/run.log 2>&1; then
  echo "DONE $(date)" > ../out/run.status
else
  echo "FAILED: selector error, see run.log" > ../out/run.status
fi
