# CourtMate PA4 verification, 21 December 2026

[PA4.csv](PA4.csv) matches all 84 unique IDs and titles in the [course plan](https://docs.google.com/document/d/1odVkJPQLldEWvBnl4Ub9XMDrSru28jhv/edit). The plan provides 20 detailed specifications plus catalog entries, rule tables and supplementary procedures. The primary planning levels follow the [team classification](https://github.com/hungstupid/CourtMate/blob/fcbb9977/docs/test/pa4-pa5/PA5-quang-test-results.docx). An ID can use several test layers. TC-038, for example, also uses database assertions for batch integrity.

| Primary level | Planned | Executed | Passed | Failed | Blocked |
|---|---:|---:|---:|---:|---:|
| Unit | 12 | 12 | 12 | 0 | 0 |
| Integration | 50 | 50 | 50 | 0 | 0 |
| System | 20 | 20 | 20 | 0 | 0 |
| Acceptance | 2 | 2 | 2 | 0 | 0 |
| Total | 84 | 84 | 84 | 0 | 0 |

**84 of 84 PA4 cases have a recorded Pass**, including all 71 required and all 13 Should cases. This meets the case execution and 64-pass thresholds. The representative user confirmed TC-065. The original NVDA log remains available, including the seven uncaptured intervals and the skip-link mismatch. The follow-up verified the fix at each width. All five F09 checks (060, 061, 074, 076 and 079) remain in the Should denominator. [User acceptance and NVDA retest](../screen-reader-checklist.md)

## Revision and execution

The [PR #125 test revision](https://github.com/hungstupid/CourtMate/commit/335c1a038ad185d98ff9d06e006138023a27e404) differs from the deployed c3fbb6d under src/ only in two demo administration scripts and one test file. Run [PR checks](https://github.com/hungstupid/CourtMate/actions/runs/50732465850) and [isolated performance and recovery](https://github.com/hungstupid/CourtMate/actions/runs/50732669715) reference 335c1a0. Local checks used PostgreSQL 17.12, Python 3.12.15, Firebase Auth Emulator, locked npm dependencies and Vite 8.3.7. Entry checks included Ruff and formatting, ESLint, TypeScript, production build, the Node contract, repeat migrations, readiness, fixtures, a controlled clock and local map access.

The [coverage report](coverage.json) measures all services with branch tracking. The isolated 114 pytest items exclude 189 using database_engine, 11 health API checks and one catalog asset check. Isolated coverage reached 273/880 statements and 64/348 branches (27.44% combined). All 315 items together reached 858/880 and 322/348 (96.09% combined). Uncovered code includes validation and conflict paths in courts and bookings and missing rows after locks in rooms. The new [service tests](../../../../src/backend/tests/test_service_boundaries.py) cover midnight, malformed listings, missing slots, cancellation deadlines, offer eligibility and inconsistent cost snapshots.

Four [supplementary checks](pa4_variants.py) passed separately. They cover TC-025 repricing at 150,000 VND, TC-026 five A+B against five B+C requests, TC-048 a 3/4 room with three contestants and a duplicate, and TC-061 a retained 80,000 VND discount plus 120,000 VND regular quote at eight hours. They are outside the 315-item coverage run. From the repository root after the [local setup](../../../development/setup.md), use a distinct disposable localhost TEST_DATABASE_URL ending in _test and the demo Firebase Auth Emulator.

```sh
cd src/backend
PYTHONPATH=.:tests uv run pytest -p conftest ../../docs/test/pa4-pa5/verification/pa4_variants.py
```

## Additional observations

- TC-019 and TC-020 used synthetic coordinates and the [live Maps provider](map.json). The embed and explicit route rendered. Search returned multiple candidates. Denied permission, whitespace and provider failure retained address and slot navigation.
- TC-064 produced 30 [Lighthouse snapshots](lighthouse.json) with scores of 100 across ten states at 375, 768 and 1280 px. [Keyboard observations](keyboard.json) show a visible 3 px outline, invalid-input alert and accessible description. Tab and Shift+Tab kept page focus within the native dialog whenever the document had focus. Browser focus could leave the page and returned inside the dialog. Escape restored the initiating control. No speech was captured.
- TC-062 uses the Ubuntu workflow with other suites stopped. The [summary](k6-summary.json) reports read/write P95 of 35.47/45.67 ms across 30 VUs with a 5 s warm-up, 60 s measurement and 1 s think time. Of 2,460 steady requests, 2,450 succeeded, nine were expected conflicts and one was an unexpected failure (0.041%, cause unconfirmed). The [database check](integrity.json) found complete snapshots and no overlapping confirmed intervals. The [local concurrent run](k6-local-contended.json) exceeded both P95 limits on macOS while pytest, backup and browser work shared the host. It recorded zero unexpected errors in 934 requests. This diagnostic run does not meet the PA4 environment precondition.
- TC-066 verified the [backup round trip](backup.json), 11 tables, 54 constraints, rollback, target guards and restored API. The [public HTTPS checks](https-smoke.json) followed an earlier 429 challenge. Health took 43.637 seconds, readiness 0.351 seconds and court search 0.322 seconds. All returned HTTP 200. The [frontend version](version.json) matched the API commit. Production was only read for these checks.

## Regression and review

[Defect evidence](defects.csv) links the 12 fixes from PR #118 and the follow-up skip-link fix from PR #125 to their regression checks. No open Critical or High defect was identified in this set. In [PR #114](https://github.com/hungstupid/CourtMate/pull/114#discussion_r4964061074), dthieu555 asked for the same lock wait limit on downgrade. [4a513ad](https://github.com/hungstupid/CourtMate/commit/4a513ad) and [b5cc8cd](https://github.com/hungstupid/CourtMate/commit/b5cc8cd) bounded waits on the Alembic connection. [7a6cf34](https://github.com/hungstupid/CourtMate/commit/7a6cf34) checks SQLSTATE 55P03, preserved data and retry. At the evidence check, PRs #115–118 and #125 had no submitted reviews. Automated regression and self-review cannot establish independent approval.

## Recording and deployment

The merged application d1db237 passed the main-branch CI run with 315 pytest items and 70 browser scenarios. Both public services reported the merge SHA. The keyboard fix passed on the public frontend at three widths. [Main-branch CI](https://github.com/hungstupid/CourtMate/actions/runs/50786960120) · [Public checks and demo inventory](deployment.md) For the [new recording](https://drive.google.com/file/d/1ZK3MyFwz6pLbFCGIpHWGE1TkYQfhP4dY/view), a local build of c3fbb6d used real Firebase and Neon after an initial public challenge. Playwright controlled separate browser sessions. The outlined pointer follows browser mouse events. The role label and 78 [Vietnamese captions](T05-PA5-Demo.srt) are burned in. The [matrix](video-matrix.csv) maps 38 unique Must requirements. Thirty have direct demonstrations and eight need supplemental tests to establish the full constraint.

Player B reviews 07:00–09:00 for VND 240,000. After an owner price change, B must review VND 250,000. A confirms 06:00–08:00 for VND 240,000. The shared hour blocks B's entire booking. Two room members then see VND 120,000 each. A third cannot join.

The 445.83 s H.264 file decoded through frame 13,375 at 1920 × 1080, 30 fps, without audio. FFmpeg freeze detection on the 1920 × 936 application area at −55 dB flagged four low-motion intervals of at least five seconds, totalling 24.67 s. The longest lasted 7.13 s. The original recording had 37 such intervals. Drive and local SHA-256 matched at upload.

`071f685b2c2ccaf7f6933e65004f32ea0355598dc19a2216a16b4ea1883a350a`
