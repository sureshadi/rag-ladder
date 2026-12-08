#!/usr/bin/env bash
# Run every app's tests, each with its own virtual environment, and print a summary.
# Usage: ./run_tests.sh        (from the repository root; exits 1 if any app fails)
# No API keys or network are needed: the tests use fakes and mocks.

cd "$(dirname "$0")" || exit 1

APPS=(
  vector-database/embeddings-app
  vector-database/rag-app
  vector-database/pinecone-rag
  SQLite
)

failed=0
summary=()
for app in "${APPS[@]}"; do
  # Apps with a virtual environment use it; SQLite needs only the standard library.
  if [[ -x "$app/.venv/bin/python" ]]; then
    python=".venv/bin/python"
  elif [[ -f "$app/requirements.txt" ]]; then
    summary+=("SKIPPED  $app (no .venv: see its README to set one up)")
    failed=1
    continue
  else
    python="python3"
  fi

  echo "=== $app"
  if output=$(cd "$app" && "$python" -m unittest 2>&1); then
    status="OK     "
  else
    status="FAILED "
    failed=1
    echo "$output"
  fi
  ran=$(grep -E '^Ran [0-9]+ tests?' <<<"$output" | tail -1)
  summary+=("$status  $app (${ran:-no test count})")
done

echo
echo "Summary:"
printf '  %s\n' "${summary[@]}"
exit $failed
