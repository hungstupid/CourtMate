# CourtMate public smoke check, 21 December 2026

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
