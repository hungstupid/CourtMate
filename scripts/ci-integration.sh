#!/usr/bin/env bash
set -euo pipefail
repo="$(git rev-parse --show-toplevel)"
export COURTMATE_ARTIFACT_DIR="${COURTMATE_ARTIFACT_DIR:-$repo/test-results/quality}"
mkdir -p "$COURTMATE_ARTIFACT_DIR"
git rev-parse HEAD > "$COURTMATE_ARTIFACT_DIR/commit.txt"
git status --short > "$COURTMATE_ARTIFACT_DIR/working-tree.txt"
export COVERAGE_FILE="$COURTMATE_ARTIFACT_DIR/.coverage"
cd src/backend
uv run coverage run --branch --source=app/services -m pytest --junitxml="$COURTMATE_ARTIFACT_DIR/pytest.xml"
uv run coverage report --show-missing
uv run coverage json -o "$COURTMATE_ARTIFACT_DIR/coverage.json"
uv run coverage html -d "$COURTMATE_ARTIFACT_DIR/coverage"
uv run python -c 'import os; from app.scripts.reset_test import ensure_test_database; from app.core.settings import get_settings; url=ensure_test_database(); os.environ["DATABASE_URL"]=url; os.environ["MIGRATION_DATABASE_URL"]=url; get_settings.cache_clear(); import uvicorn; uvicorn.run("app.main:app", host="127.0.0.1", port=8000)' > "$COURTMATE_ARTIFACT_DIR/api.log" 2>&1 &
api_pid=$!
fixture_dir=''
cleanup() {
  kill "$api_pid" 2>/dev/null || true
  if [[ -n "$fixture_dir" ]]; then
    rm -f "$fixture_dir/fixture.json"
    rmdir "$fixture_dir"
  fi
}
trap cleanup EXIT
for attempt in {1..30}; do
  if curl --fail --silent http://localhost:8000/ready > /dev/null; then break; fi
  sleep 1
done
curl --fail --silent http://localhost:8000/ready
curl --fail --silent http://localhost:8000/health
uv run python -m app.scripts.load_smoke
cd ../frontend
npm run test:e2e

if [[ "${COURTMATE_RUN_PERFORMANCE:-false}" == 'true' ]]; then
  cd "$repo"
  fixture_dir="$(mktemp -d)"
  fixture="$fixture_dir/fixture.json"
  BENCH_API_URL=http://127.0.0.1:8000 uv run --project src/backend python scripts/nfr-seed.py --output "$fixture"
  benchmark_status=0
  if command -v k6 > /dev/null; then
    BASE_URL=http://127.0.0.1:8000 FIXTURE_PATH="$fixture" k6 run \
      --summary-export "$COURTMATE_ARTIFACT_DIR/k6-summary.json" scripts/nfr-k6.js || benchmark_status=$?
  else
    docker run --rm --network host --user "$(id -u):$(id -g)" \
      --volume "$fixture:/fixture.json:ro" \
      --volume "$repo/scripts:/scripts:ro" \
      --volume "$COURTMATE_ARTIFACT_DIR:/results" \
      --env BASE_URL=http://127.0.0.1:8000 grafana/k6:2.3.0 run \
      --summary-export /results/k6-summary.json /scripts/nfr-k6.js || benchmark_status=$?
  fi
  marker="$(uv run --project src/backend python -c 'import json, sys; print(json.load(open(sys.argv[1]))["marker"])' "$fixture")"
  uv run --project src/backend python scripts/cleanup_e2e.py --marker "$marker"
  exit "$benchmark_status"
fi
