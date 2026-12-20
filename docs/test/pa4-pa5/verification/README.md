# CourtMate PA4 verification, 20 December 2026

[PA4.csv](PA4.csv) relates the 84 [course cases](https://docs.google.com/document/d/1odVkJPQLldEWvBnl4Ub9XMDrSru28jhv/edit) to checks on [c3fbb6d](https://github.com/hungstupid/CourtMate/commit/c3fbb6d19c2658b1f7335c6574f3f8c708ab53b0). Each ID retains its primary planning level from [the member report](https://github.com/hungstupid/CourtMate/blob/fcbb9977/docs/test/pa4-pa5/PA5-quang-test-results.docx). This gives 12 Unit, 50 Integration, 20 System and two Acceptance IDs. These labels classify logical targets. For example, TC-038 checks batch validation with database assertions and TC-019 combines browser tests with inspection of live Google Maps. The primary level does not classify individual pytest items.

Pass records the outcome of the referenced checks. Source names refer to src/backend/tests and src/frontend/e2e. The [same-revision CI archive](https://github.com/hungstupid/CourtMate/actions/runs/50433244724) supplies 69 browser scenarios and the 300 pytest items. A local repeat confirmed 300 pytest passes, the Node contract test and 69 browser passes. This browser repeat used Vite 8.3.5. The locked clean build, Maps and Lighthouse used 8.3.7. [PR #125 CI](https://github.com/hungstupid/CourtMate/actions/runs/50632227068) passed on 562d272 with the refresh command included. The isolated group of 99 excludes 189 items using the database_engine fixture, 11 health API items and one catalog asset check. See [coverage](coverage.json) for both measurement scopes.

The 70 required IDs with passing checks and 13 optional IDs include the five mandatory offer checks. These counts describe regression evidence. They do not certify each parameter combination or constitute independent user sign-off. **Exit criteria remain unmet.** TC-065 requires [recorded speech and user task observations](../screen-reader-checklist.md). Without it, the 71-case execution gate and NFR-05 remain open.

## Additional observations

- TC-019 and TC-020 used the Auth Emulator, local PostgreSQL and synthetic coordinates. [Live Maps](map.json) rendered the embed and opened search and directions. Search returned multiple candidates. The route contained the trimmed explicit origin and published destination. This verifies the integration, without asserting map accuracy.
- TC-064 used Vite 8.3.7 after npm ci and Chrome [Lighthouse snapshots](lighthouse.json) at three widths. The transparent body inherited the root canvas behind the foreground text. Preview and review returned focus to the triggering controls on Escape.
- TC-062 used the repository k6 workload on a separate local PostgreSQL database while other checks used the same host. [Summary](k6-summary.json) and [integrity](integrity.json) cover the 30-user workload and resulting claims. Local timing is specific to this host.
- TC-066 used disposable Compose data. [Backup](backup.json) records HEAD at completion (562d272). The backup test and schema were unchanged from c3fbb6d. The large recovery fixture is isolated from hosted demo records. Public [health](health.json), [readiness](ready.json) and [frontend version](version.json) were read before the demo refresh.

## Hosted demonstration

The Vercel version file and Render health header both identified c3fbb6d during filming. The registration sequence preceded confirmation of the refresh. The owner, booking and room flows used the refreshed hosted database. The [timeline](video-matrix.csv) matches all 38 Must IDs, including eight whose constraints need supplementary tests.

The 510-second H.264 recording contains 15,300 frames at 1920 × 1080, 30 fps and 68 burned-in Vietnamese captions, with no audio stream. SHA-256 is `75ad4640038af35e61eb98bd7a19f0627b134182dda50502b0dd9e5ec2afe31d`.

After removing the filming venue and its dependent records, the operator refreshed the reserved fixtures and verified 10 visible courts, 563 slots (561 future), 16 bookings, 5 rooms, 4 offers and 2 maintenance periods. These counts exclude unrelated records. The private sign-in handoff and recovery archives are excluded from Git.
