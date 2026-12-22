# CourtMate public smoke checks, 21–22 December 2026

## 22 December, 10:14–10:15 ICT · public read recovery rollout

[PR #128 checks](https://github.com/hungstupid/CourtMate/actions/runs/50959747148) passed for [1e477e8](https://github.com/hungstupid/CourtMate/commit/1e477e8175de2580dbac290350587356b06e9111). The operator exported the frontend from that commit, supplied its SHA to the production build and checked the candidate version before [Vercel promotion](https://vercel.com/court-mate/courtmate/4KZi8gtmFzzjk4iaNtkBjhKGcpnh). Public `version.json` then reported `1e477e8`. Render still served `d1db237`. The backend difference was confined to tests.

The operator repeated all 24 read-only browser checks described below on the production domain after promotion. All passed, including direct detail reloads and the schedule at each width. The ten-court listing narrowed to one result. No console errors, unexpected request failures, horizontal overflow or HTTP errors occurred. Readiness returned HTTP 200 in 306 ms with database OK and health returned HTTP 200 in 88 ms. These warm checks do not establish availability during future provider challenges.

## 22 December, 10:01–10:04 ICT · incident on the public route

The Vercel version file and Render's live deployment record still identified `d1db237`. Render listed `main`, checks after CI, the Vercel origin in CORS and a pooled Neon connection. The repository's blueprint and Vercel automatic deployment rule still named the bootstrap branch. [PR #123](https://github.com/hungstupid/CourtMate/pull/123) addresses deployment automation. It does not change how the browser connects to the API.

- From the operator's network, HTTPS requests to health and readiness returned 429 without a CORS allow-origin header. One readiness response contained `cf-mitigated: challenge`. The first 429 arrived in 354 ms. The latest application readiness entry available in the Render log sample was HTTP 200 at 05:10 ICT. The failed probes produced no corresponding application entries in that sample.
- At 375, 768 and 1280 CSS px, Chromium loaded the home, filtered search, Open Play, deals and login HTML routes with HTTP 200. Five API fetches failed at each width and the console reported ten errors per width. No court link appeared, so this run could not test detail, reload or slots. The immediate provider response differs from the 43.64 s cold start below. A successful HTML route alone does not establish API availability.
- The separate read-only `make demo-verify` check confirmed that Neon matched the migration heads and reported no catalogue violations. It found ten demo courts, 563 published slots including 460 in the future, 16 bookings, five rooms including three open, six offers including one active, and four maintenance periods. This check did not use the public Render route.

At 10:05:46 ICT Render logged application startup. The first successful readiness log followed at 10:05:51. The operator received HTTP 200 for readiness (301 ms, database OK) and health (170 ms), both with the expected CORS origin. Recovery preceded the client update. The logs support a startup delay and an intermittent provider challenge, with no evidence of a schema mismatch.

At 10:06 ICT the operator and a [GitHub-hosted Chromium run](https://github.com/hungstupid/CourtMate/actions/runs/50959934088/attempts/1) independently checked both services at `d1db237`. Each completed 24 checks across 375, 768 and 1280 px. The listing showed ten courts and the name filter reduced it to one. Detail, direct reload, the schedule date picker, Open Play, deals and login rendered at each width with no horizontal overflow, console errors or unexpected network failures. The [read-only script](https://github.com/hungstupid/CourtMate/blob/f9f5920/src/frontend/smoke.cjs) did not submit forms.

The [client regression](../../../../src/frontend/e2e/client.spec.ts) injects a network failure followed by HTTP 503 and then success. It also verifies a three-attempt limit on persistent 503, a shared deadline, and one attempt each for a visible 429 and a failed POST. The client waits 750 ms and 1.5 seconds before retrying public GET requests within the original timeout. Browsers can expose a cross-origin challenge as a generic network failure. Retries cannot resolve a persistent provider challenge.

## 21 December · PA5 release candidate

At 18:52 ICT both public endpoints reported `d1db2373f2bb026783b5f6ba1ea45459dbd86875`, the merge of PR #125. Its main-branch CI passed 315 pytest items, 70 Playwright scenarios and the Node contract. [CI and test archive](https://github.com/hungstupid/CourtMate/actions/runs/50786960120/artifacts/17432685119)

Render deployed through the `new_commit` trigger after CI. The live deploy ID was `dep-dckgk3cs728c73ctbvo0`. The operator built the checked commit on Vercel using production project settings and verified the candidate's `version.json` before promoting `dpl_98YPDjsFdS5ZzWzDbKrXRoYTPkPe`. The CLI upload required the checked-out Git SHA as a build input because the uploaded bundle excludes the Git directory. The earlier Vercel build remains available as the previous deployment. [Render deployment](https://dashboard.render.com/web/srv-dbg8tmu7bikc73fdlb7g/deploys/dep-dckgk3cs728c73ctbvo0) · [Vercel deployment](https://vercel.com/court-mate/courtmate/98YPDjsFdS5ZzWzDbKrXRoYTPkPe)

| Production check | Observed outcome |
|---|---|
| Build identity | [Public version file](https://courtmate-court-mate.vercel.app/version.json) and [API health header](https://courtmate-api-cs7b.onrender.com/health) returned d1db237. |
| Database readiness and CORS | [Readiness](https://courtmate-api-cs7b.onrender.com/ready) returned HTTP 200 with database OK and the Vercel origin. |
| Desktop and mobile browsing | At 1280 and 375 px, Chrome rendered ten courts and reloaded a court's detail page with HTTP 200. Both viewports had zero horizontal overflow and zero captured console errors. |
| Keyboard access on the public frontend | At 375, 768 and 1280 px, first Tab focused Chuyển đến nội dung. Enter moved focus to main. The isolated NVDA run recorded the corresponding spoken link. |
| Hosted authentication | Existing demo Player and Owner accounts signed in through Firebase and returned the expected profile role. |

The video remains a recording of the original c3fbb6d business flows. The public smoke and NVDA retest verify the later keyboard fix. Vercel promotion was manual. Repository changes for future automatic deployments are tracked separately. [PR #123](https://github.com/hungstupid/CourtMate/pull/123)

## Baseline smoke at c3fbb6d

The [Vercel build](https://courtmate-court-mate.vercel.app/version.json) and the `X-CourtMate-Commit` header on [Render health](https://courtmate-api-cs7b.onrender.com/health) both identified `c3fbb6d19c2658b1f7335c6574f3f8c708ab53b0`. The browser bundle used the HTTPS Render API. No local API endpoint, private key block or PostgreSQL URL was found in the downloaded entry script.

## First load

At 12:03 ICT, Cloudflare returned a 429 challenge without an allow-origin header. Chrome could not display the courts. The check was repeated later through the same public endpoints. At 12:09 ICT, Render logged application startup at 05:09:06 UTC, followed by HTTP 200 on health at 05:09:11 UTC. The initial health request took 43.64 seconds. Once running, readiness returned `database: ok` in 351 ms and the court listing took 322 ms. All three responses allowed the Vercel origin. See [HTTPS observations](https-smoke.json).

A separate read-only check from the operator machine measured about 1.24 seconds to connect and start a transaction. The ten-court listing used one SELECT and took 45 ms, then 36 ms on repeat. A name search took 33 ms. These timings exclude the browser and Render network path. They provide no evidence that the list query caused the initial HTTP challenge. The current discovery page shows a loading state and offers a retry on failure. Before presenting, open the site and check the listing and readiness. A challenge or sleeping service can delay the first visit.

## Browser observations

- Headless Chrome rendered the public listing in 755 ms at 1280 px and 787 ms at 375 px after startup. Court detail reloads returned HTTP 200. Neither viewport had horizontal overflow or console errors in these checks.
- Separate Player and Owner sessions exercised hosted Firebase sign-in, a profile reload, court search, booking history, Open Play and sign-out across desktop and mobile. Both roles retained the correct profile and returned to login on sign-out.
- The listing included one temporary venue during recording. The recording used local servers built from the application tag with real Firebase and Neon. Requests in that session do not establish public Render latency. The video matrix describes the actions performed there. Database concurrency evidence comes from isolated tests.

## Reserved demo catalogue

After a private recovery rehearsal, the operator added two offers and two maintenance periods, then removed the temporary filming court and dependent records after a second backup. At 12:15 ICT on 21 December, `make demo-verify` checked ten courts across four sports, 563 slots (530 future), 16 bookings, five rooms (three open, one full, one closed), six offers (two active, one scheduled, three expired) and four maintenance periods (two future). The registration example has no booking. Counts refer to reserved fixtures and depend on the clock. Recheck before presenting. If the catalogue expires, an authorized operator can use the [refresh procedure](../../../development/demo-catalog.md). Backups and the private account handoff stay outside Git.
