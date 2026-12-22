# NFR-05 manual screen-reader check

## TC-065 user feedback

A CourtMate user tested the screen reader on their own computer on 21 December 2026. They found the experience satisfactory and reported no problem with the interactions they tried.

The tester subsequently confirmed a Pass for TC-065. The PA4 evidence review on 22 December marked TC-065 Blocked. The team has no session log identifying the tester, build, platform versions, roles, viewport coverage or speech per task. The positive feedback remains on record. The following observations come from separate NVDA runs.

## Automated checks, 22 December 2026

[Windows run 50959538505](https://github.com/hungstupid/CourtMate/actions/runs/50959538505) at 49727d4 reached its 660 s browser timeout after [90 observations](verification/TC-065-NVDA-retest.csv). It recorded 32 at 375 px, 32 at 768 px and 26 at 1280 px. Speech accompanied 87 intervals. First Tab announced the skip link at every width. The menu return and search intervals missing from the previous mobile and tablet captures now included speech. The three Open Play listings had no keyboard speech after direct navigation. Four final desktop observations were absent. This incomplete run cannot establish full acceptance.

[Follow-up run 50962180621](https://github.com/hungstupid/CourtMate/actions/runs/50962180621) uses the same frontend and backend application trees as 1e477e8, a longer capture budget and a [keyboard step](https://github.com/hungstupid/CourtMate/blob/02d214e/src/frontend/e2e/nvda.spec.ts) to focus the room search button. Its logs distinguish keyboard output from explicit focus queries. Neither automated run fills the manual record.

## NVDA task log, 21 December 2026

[Download the 94 observations](verification/TC-065-NVDA.csv) · [Windows run](https://github.com/hungstupid/CourtMate/actions/runs/50755524137) · [Test source](https://github.com/hungstupid/CourtMate/blob/e9a6b43eb705648031590e0b8588f9aa207c3be7/src/frontend/e2e/nvda.spec.ts)

The GitHub Windows Server 2025 runner used Chrome 159.0.8154.59, NVDA 2026.3.2 (Guidepup build 0.2.1), Guidepup 0.41.0 and Playwright. The runner served the CourtMate application locally at e9a6b43 with the same frontend application code as c3fbb6d. It used an isolated PostgreSQL database, Firebase Auth Emulator and separate accounts for the organizing Player, joining Player and Owner. Browser actions used keyboard events. The test opened some pages by URL and created fixtures through the API. It does not establish independent, unassisted completion.

The CSV separates the focused DOM element, phrases captured during keyboard input and NVDA's reply to an explicit focus query. Each observation can include several Tab stops. Empty cells mean no speech was captured during that interval. They do not establish that the page was silent. Generated fixture identifiers and test email addresses are masked. Times are UTC.

| CSS viewport | Observations | With keyboard speech | Missing keyboard speech |
|---|---:|---:|---|
| 375 × 900 | 32 | 29 | Menu return, search, Open Play listing |
| 768 × 900 | 32 | 29 | Menu return, search, Open Play listing |
| 1280 × 900 | 30 | 29 | Open Play listing |

### Findings

- At 375 px the first Tab reached Tên sân. At 768 and 1280 px it reached Xem ưu đãi giờ gần. All three differed from the expected skip link. The application focuses main on route entry.
- At both mobile menu widths, Escape restored DOM focus to Menu. Explicit NVDA queries returned `unknown, defunct` on opening the menu, returning from it and searching. The browser found the matching court. The run did not confirm spoken focus at those six checkpoints.
- The invalid date field exposed guidance. Each booking review announced the 240,000 VND total. Escape returned focus to Xem lại đặt sân. After reload the confirmed booking retained the total.
- The joining Player joined, kept membership once, then left. The organizer closed the room and the booking remained confirmed. Cancellation released both slots. The test checked state in the UI. A spoken final status was not established for every asynchronous update.
- In the Owner batch editor, Escape alone left the edited price field active. The test invoked Hủy nháp, không công bố and chose Giữ nguyên / Quay lại. The price remained 95,000 VND. Escape from the blocked slot editor returned focus to Sửa.
- The automated test passed its functional assertions. This baseline run identified the skip-link defect and left seven speech intervals uncaptured.

## Skip-link retest

The patch at `b93034d` preserves the first Tab stop on a direct page load and moves focus to main on subsequent route changes. On the isolated Windows runner, the first Tab reached the skip link at each width. Enter moved focus to the main landmark. [NVDA retest](https://github.com/hungstupid/CourtMate/actions/runs/50785219284)

| CSS viewport | Spoken output |
|---|---|
| 375 × 900 | Chuyển đến nội dung, same page, link |
| 768 × 900 | Chuyển đến nội dung, same page, link |
| 1280 × 900 | Chuyển đến nội dung, same page, link |

The browser regression also checks menu focus after Escape and focus on main when navigating to Open Play. This closes DEF-013. Manual verification of the full task set remains open.

## PA4 procedure

Use the [isolated demo](../../development/demo-catalog.md), one Player and one Owner account. On macOS use VoiceOver with Safari; on Windows use NVDA with Chrome. Record OS, browser, screen reader and versions, viewport, build SHA, spoken result, and Pass/Fail for each task. Use test credentials and mask sensitive content in any recording.

| Task | Expected announcement and action |
|---|---|
| Browse at 375 px | The first Tab reaches Skip to content. Main, navigation, headings, search fields and Find courts have meaningful names. Open and close the mobile menu and verify focus returns to its trigger. |
| Search and recover | Find an existing demo venue. Clear the filters and search with no matches. Confirm the result state and retry are discoverable. After an invalid datetime range, confirm the field’s label and error are announced together. |
| Slot list and review | Open the court and tab to available slots. Available, booked and blocked are spoken as text. Select two adjacent slots. Confirm the review dialog announces its title and price. Use Escape and confirm the focus returns to the review button. |
| Booking and Open Play | Confirm a future booking and verify status and total on reload. Open an eligible Room and check capacity, places and Join/Leave buttons. Use a confirmation dialog and exercise Keep and Confirm. |
| Owner schedule | In Lịch sân select a court and date. Open the batch editor, change a field, activate the discard button with the keyboard and choose Keep. Check that values and usable focus return. Open a blocked or maintenance row and confirm the state is understandable. |
| Organize | Open the organizing Player’s room, close it manually, verify the announced status and confirm the linked booking stays valid. |
| Cancel | Cancel an eligible booking and check the announced result and released slots. |
| Wide layout | Repeat all tasks at 768 and 1280 CSS px. Record any clipped control, skipped meaningful content, repeated live announcement or loss of focus. |

Axe, Lighthouse and keyboard-only runs provide automated evidence. Record observed speech from the manual run before closing TC-065 and NFR-05.

Record each task at 375, 768 and 1280 CSS px with separate Player and Owner identities. Use VoiceOver with Safari or NVDA with Chrome for PA4. Retain the exact words heard and record any correction or workaround needed.

| Tester and date | Build SHA | OS, browser, reader versions | Role and task | Width | Observed speech and focus | Result / defect |
|---|---|---|---|---|---|---|
| | | | | | | |
