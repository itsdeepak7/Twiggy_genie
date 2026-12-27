#!/usr/bin/env bash
# Runs the suites at the same time; each has its own database.
cd "$(dirname "$0")"
PY=${PYTHON:-python}; out=$(mktemp -d); fail=0
for s in unit api mcp agent; do
  ( $PY -m pytest "tests/$s" -q --tb=short --show-capture=no -p no:cacheprovider >"$out/$s" 2>&1; echo $? >"$out/$s.code" ) &
done; wait
for s in unit api mcp agent; do
  echo "=== $s"; tail -n 30 "$out/$s"; [ "$(cat "$out/$s.code")" = 0 ] || fail=1
done
rm -r "$out"; exit $fail
