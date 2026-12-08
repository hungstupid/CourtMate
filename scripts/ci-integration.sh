#!/usr/bin/env bash
set -euo pipefail
repo="$(git rev-parse --show-toplevel)"
export COURTMATE_ARTIFACT_DIR="${COURTMATE_ARTIFACT_DIR:-$repo/test-results/quality}"
if curl --silent --max-time 2 --output /dev/null http://127.0.0.1:8000/health; then
  printf '%s\n' 'Stop the running API on port 8000 before starting the isolated suite.' >&2
  exit 1
fi
export VITE_API_BASE_URL=http://localhost:8000
mkdir -p "$COURTMATE_ARTIFACT_DIR"
git rev-parse HEAD > "$COURTMATE_ARTIFACT_DIR/commit.txt"
git status --short > "$COURTMATE_ARTIFACT_DIR/working-tree.txt"
export COVERAGE_FILE="$COURTMATE_ARTIFACT_DIR/.coverage"
test_dir="$(mktemp -d)"
export COURTMATE_E2E_CLOCK_FILE="$test_dir/clock"
cleanup() {
  if [[ -n "${api_pid:-}" ]]; then kill "$api_pid" 2>/dev/null || true; fi
  rm -f "$COURTMATE_E2E_CLOCK_FILE" "$COURTMATE_E2E_CLOCK_FILE.new" \
    "$test_dir/fixture.json" "$test_dir/pytest.xml"
  rmdir "$test_dir"
}
trap cleanup EXIT
cd src/backend
# Pytest assertion diagnostics can render the Authorization header of an API call.
mask_token='s/eyJ[A-Za-z0-9_-]{8,}(\.[A-Za-z0-9_-]*){0,2}/[redacted-token]/g'
pytest_status=0
uv run coverage run --branch --source=app/services -m pytest --show-capture=no \
  --junitxml="$test_dir/pytest.xml" | sed -E "$mask_token" || pytest_status=$?
if [[ -f "$test_dir/pytest.xml" ]]; then
  sed -E "$mask_token" "$test_dir/pytest.xml" > "$COURTMATE_ARTIFACT_DIR/pytest.xml"
fi
if (( pytest_status != 0 )); then exit "$pytest_status"; fi
uv run coverage report --show-missing
uv run coverage json -o "$COURTMATE_ARTIFACT_DIR/coverage.json"
uv run coverage html -d "$COURTMATE_ARTIFACT_DIR/coverage"
uv run python ../../scripts/e2e-server.py > "$COURTMATE_ARTIFACT_DIR/api.log" 2>&1 &
api_pid=$!
for attempt in {1..30}; do
  kill -0 "$api_pid"
  if curl --fail --silent http://localhost:8000/ready > /dev/null; then break; fi
  sleep 1
done
curl --fail --silent http://localhost:8000/ready
curl --fail --silent http://localhost:8000/health
uv run python -m app.scripts.load_smoke
cd ../frontend
npm run test:e2e

if [[ "${COURTMATE_RUN_BACKUP:-false}" == 'true' ]]; then
  cd "$repo"
  uv run --project src/backend python scripts/check-backup.py "$COURTMATE_ARTIFACT_DIR/backup.json"
fi

if [[ "${COURTMATE_RUN_PERFORMANCE:-false}" == 'true' ]]; then
  cd "$repo"
  fixture="$test_dir/fixture.json"
  BENCH_API_URL=http://127.0.0.1:8000 uv run --project src/backend python scripts/nfr-seed.py --output "$fixture"
  benchmark_status=0
  if command -v k6 > /dev/null; then
    k6 version > "$COURTMATE_ARTIFACT_DIR/k6-version.txt"
    BASE_URL=http://127.0.0.1:8000 FIXTURE_PATH="$fixture" k6 run \
      --summary-export "$COURTMATE_ARTIFACT_DIR/k6-summary.json" scripts/nfr-k6.js || benchmark_status=$?
  else
    docker run --rm grafana/k6:2.3.0 version > "$COURTMATE_ARTIFACT_DIR/k6-version.txt"
    docker run --rm --network host --user "$(id -u):$(id -g)" \
      --volume "$fixture:/fixture.json:ro" \
      --volume "$repo/scripts:/scripts:ro" \
      --volume "$COURTMATE_ARTIFACT_DIR:/results" \
      --env BASE_URL=http://127.0.0.1:8000 grafana/k6:2.3.0 run \
      --summary-export /results/k6-summary.json /scripts/nfr-k6.js || benchmark_status=$?
  fi
  uv run --project src/backend python scripts/nfr-verify.py \
    "$fixture" "$COURTMATE_ARTIFACT_DIR/k6-integrity.json" || benchmark_status=$?
  marker="$(uv run --project src/backend python -c 'import json, sys; print(json.load(open(sys.argv[1]))["marker"])' "$fixture")"
  uv run --project src/backend python scripts/cleanup_e2e.py --marker "$marker"
  exit "$benchmark_status"
fi
