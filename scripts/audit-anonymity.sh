#!/usr/bin/env bash
set -euo pipefail

ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd -P)}"
fail=0
mapfile_cmd=(find "$ROOT" -type d -name .git -prune -o -type f
  ! -name MANIFEST.sha256
  ! -name '*.joblib'
  ! -path "$ROOT/scripts/audit-anonymity.sh" -print0)
files=()
while IFS= read -r -d '' file; do files+=("$file"); done < <("${mapfile_cmd[@]}")
if [[ "${#files[@]}" -eq 0 ]]; then
  echo 'anonymity audit failed: no release files found' >&2
  exit 1
fi
patterns=(
  "/Users/" "/home/" "sk-[A-Za-z0-9_-]{12,}"
  "api[_-]?key[\"' ]*[:=][\"' ]*[A-Za-z0-9_-]{12,}"
  "mango@|yywoww|MangodeMacBook"
)
for pattern in "${patterns[@]}"; do
  if rg -n -I -e "$pattern" "${files[@]}"; then
    printf 'anonymity audit failed for pattern: %s\n' "$pattern" >&2
    fail=1
  fi
done
if rg -n -I '[一-鿿]' "${files[@]}"; then
  echo 'anonymity audit failed: CJK text remains' >&2
  fail=1
fi
if [[ "$fail" -ne 0 ]]; then exit 1; fi
echo 'Anonymity audit passed.'
