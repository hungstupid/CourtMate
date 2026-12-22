# CourtMate v1.0.1 · 22 December 2026

[Application source](https://github.com/hungstupid/CourtMate/commit/1e477e8175de2580dbac290350587356b06e9111) · [PR checks](https://github.com/hungstupid/CourtMate/actions/runs/50959747148) · [Deployment history](deployment.md) · [Installation](../../../development/setup.md)

The [v1.0.0 pre-release](https://github.com/hungstupid/CourtMate/releases/tag/v1.0.0) at c3fbb6d remains the video build. This patch includes the skip-link fix from PR #125 and improves the first visit to the court catalogue.

- The first Tab stop presents the skip link before page content. Enter moves focus into the main region.
- Discovery explains that the first connection can take about a minute. Public GET requests can retry after a network failure or HTTP 502, 503 or 504. Two delays of 750 ms and 1.5 seconds share the original deadline, normally 75 seconds. A visible 429 or Retry-After stops recovery. Authenticated calls and writes receive no automatic retry.
- The API business rules, database schema and access controls remain unchanged. No additional migration is required for this patch.

A provider challenge that hides its status from the browser may still interrupt access. Wait before retrying. The [screen-reader record](../screen-reader-checklist.md) explains why manual TC-065 acceptance remains open despite successful automated checks.
