#!/usr/bin/env bash
# Run the PostgreSQL suites of the named modules against a real PostgreSQL server: forced row-level security of every
# table, tenant isolation and row locks, which SQLite cannot show. Each suite is skipped when its URL variable is unset,
# so without this script those tests silently skip everywhere (module standard rule 11).
#
#   PG_SERVER_URL=postgresql+psycopg://eos:eos@localhost:5432/eos tools/scripts/test-module-postgres.sh examinations timetable-attendance
#
# PG_SERVER_URL must be a superuser on a throwaway server (CI's postgres service): each suite creates its own
# database and a probe role, and drops both. Every file that names a `*_TEST_POSTGRES_URL` variable is run on its own,
# with every such variable it names set, so one failing suite does not hide the others. The summary lists each suite
# with how many tests passed, failed or were SKIPPED: a suite that skipped everything is reported as a failure, because
# a skipped test proves nothing. Exits non-zero if any suite failed or skipped.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT"
: "${PG_SERVER_URL:?set PG_SERVER_URL to a superuser URL of a throwaway PostgreSQL server}"
[ "$#" -gt 0 ] || { echo "usage: $0 <module> [<module> ...]   (a folder name under modules/*/)"; exit 2; }

PY=""
for p in .venv/bin/python .venv/Scripts/python.exe; do [ -x "$p" ] && PY="$p" && break; done
[ -n "$PY" ] || { echo "run tools/scripts/py-setup.sh first"; exit 1; }

failed=(); summary=()
for module in "$@"; do
  dir="$(ls -d modules/*/"$module"/backend/tests 2>/dev/null | head -1)"
  if [ -z "$dir" ]; then echo "no tests folder for module '$module'"; failed+=("$module (not found)"); continue; fi
  files="$(grep -rl "_TEST_POSTGRES_URL" --include='test_*.py' "$dir" 2>/dev/null | sort)"
  if [ -z "$files" ]; then
    echo "module '$module' has no PostgreSQL suite"; failed+=("$module (no PostgreSQL suite)"); continue
  fi
  for f in $files; do
    # every URL variable the file reads, for example PORTFOLIO_TEST_POSTGRES_URL and the shared EOS_TEST_POSTGRES_URL
    vars="$(grep -ho '[A-Z][A-Z0-9_]*_TEST_POSTGRES_URL' "$f" | sort -u)"
    envargs=(); for v in $vars; do envargs+=("$v=$PG_SERVER_URL"); done
    echo "::group::$f ($(echo $vars | tr '\n' ' '))"
    out="$(env "${envargs[@]}" "$PY" -m pytest "$f" -q -rs -p no:cacheprovider 2>&1)"; code=$?
    echo "$out"; echo "::endgroup::"
    line="$(echo "$out" | tail -1)"
    summary+=("$f: $line")
    if [ "$code" -ne 0 ]; then failed+=("$f (pytest exit $code)"); continue; fi
    # exit 0 with nothing passed means everything skipped
    if ! echo "$line" | grep -Eq '[0-9]+ passed'; then failed+=("$f (nothing passed: $line)"); fi
    if echo "$line" | grep -Eq '[0-9]+ skipped'; then failed+=("$f (some tests skipped: $line)"); fi
  done
done

echo "== PostgreSQL suites"; printf '%s\n' "${summary[@]}"
if [ "${#failed[@]}" -gt 0 ]; then echo "FAILED:"; printf '  %s\n' "${failed[@]}"; exit 1; fi
echo "all PostgreSQL suites passed"
