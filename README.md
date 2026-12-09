# BORP programs calendar

This keeps the calendar on borp.org up to date by itself. **Staff only ever edit Neon.**

Public event information only. No member names, no Zoom links, no keys or passwords.

## For staff: how to change the calendar

Edit the event in Neon and save. That's it. Editing Neon is the sign-off.

The next update (every 30 minutes, around the clock) reads the change, tests the calendar, and borp.org shows it within about 10 minutes.

- **New event:** create it in Neon with a Category, date, start and end time, and address. It shows up on its own.
- **Canceled or closed for one day:** use the SOP 4 title formats (`Canceled! ` or `**CLOSED** ` at the start).
- **Different time for one day:** change the time in Neon, or add ` - 9-10am` at the end of the title (SOP 4).
- **Different place:** change the address in Neon.
- **Hide an event from the public calendar:** set "Show on public calendar?" to No on the event sheet.

## Where each detail comes from

| Detail | From |
| --- | --- |
| Date, Canceled, Closed | Neon public calendar |
| Start and end time | A one-day time in the Neon title, else Neon (API search, or the event page), else the event sheet |
| Sport group (filter) | The Neon Category, mapped in `config.json` (`category_groups`). Unknown goes to Clinics and Special Events |
| Street, city, ZIP | Neon (API search, or the event page), else the event sheet |
| Place name (like "Berkeley Adult School Gym") | The event sheet, when its street matches Neon's. Else the Neon API location name |
| Online | Neon Category "Virtual Fitness", "virtual" in the title, or the sheet |
| Who can come | The event sheet for programs it knows. New programs get no label. See `who_source` |
| Hidden | Event sheet "Show on public calendar?" = No |

The event sheet is now an override list. It is not needed for new events.

**Why place names come from the sheet:** Neon shows an event's place name on its public page only when "display event location" is on, and that also prints Zoom links on public pages. So that setting stays off, and the street address is read from the event page's "Add to Google Calendar" link instead.

## How a run works

1. Read Neon's public calendar for this month and next.
2. Older (legacy) events: one Neon API v2 search (`POST /events/search`) for the months shown. It reads name, date, time, category, location, publish and archive fields. Only events on the public calendar are kept, so unpublished events never appear or get saved.
   - The API user has Read Event plus Reports > View Report and Include Event Reports (needed for search).
   - Secrets `NEON_ORG_ID` and `NEON_API_KEY` reach the run as environment variables only. The key is never printed, logged or saved.
   - If the API fails or the secrets are missing, the run reads the event pages instead, says so in the report, and keeps going.
3. Any event on the public calendar that this run's API search did not return (next-gen events, new ones too, or all of them if the API failed): read the public Neon event page (no login). There is no fixed list of IDs. Results are kept in `cache/neon-details.json` by event ID. Each page is read again at least once a day, or right away if its title changes, with a pause between pages. A page that could not be read is tried again every 3 hours, not every run.
   - Older Neon events hold their details in the page.
   - Newer events open in the Neon Events app. Those are opened in Chrome (Playwright) and read from the page.
   - The reader never keeps the summary, the description, the Virtual Meeting URL, or any link.
4. Build the calendar data and run every test: every month, month tabs, list and month view, keyboard, phone widths 380 and 320, axe accessibility scan (0 issues allowed), tap targets at least 44 pixels.
5. Only if every test passes and something changed, replace `docs/calendar-data.json`. borp.org loads that file.

## Safety stops

If any of these happen, nothing is replaced. borp.org keeps the last good version.

- More than 20% of sessions cannot be read from Neon (`max_unreadable_share`). That usually means Neon changed its pages.
- A month suddenly loses more than half its sessions (`max_drop_ratio`).
- A Neon title has a one-day time that cannot be read, or ends before it starts.
- The event sheet's header row changed.
- Any test fails.

## Alerts

When a run stops, Molly gets one plain-text email: what broke, that the website still shows the last good calendar, and the one fix. Same problem on the next runs: no new email. Quiet hours, 10 PM to 7 AM Pacific: a stop email is held, and the first run at or after 7 AM sends it only if the calendar is still stopped. A "back to normal" email is held until 7 AM too. When runs work again: one "back to normal" email. A GitHub issue is opened and closed too.

Emails go through a small Google Apps Script web app in the youthsports@borp.org account (`alerts/apps-script.gs`). Setup steps: `alerts/SETUP.md`.

To test alerts without emailing Molly: Actions tab, "Send test alert", "Run workflow". One email goes to youthsports@borp.org.

## Settings (`config.json`)

- `source`: `neon` (read details from Neon event pages) or `sheet` (the Nov 2026 way: the sheet is the master list).
- `category_groups`: Neon Category to calendar sport group. Add a line when Neon gets a new Category.
- `online_categories`: Neon Categories that are always online.
- `who_source`: `sheet` (now) or `neon`. Neon's public event pages do not show who can come yet. If that changes, the reader can fill `who` in the cache and this setting switches to it.
- `title_aliases`: Neon title to the event sheet's name, when they differ.
- `max_unreadable_share`: default 0.2. `max_drop_ratio`: default 0.5. `months_ahead`: default 1.
- `neon_detail_pause_seconds`: pause between Neon event pages. Default 6. Neon blocks fast page loads.

## Run it now

GitHub, Actions tab, "Rebuild calendar", "Run workflow".

## Setup, once

**For Dora (borp.org):** open the calendar page in Elementor (page ID 18930), click the HTML widget, replace everything in it with `wordpress/loader-snippet.html`, and save. Do not edit the snippet by hand. After this, WordPress never needs to change for event updates.

**GitHub Pages:** Settings, Pages, "Deploy from a branch", branch `main`, folder `/docs`.

**Email alerts:** see `alerts/SETUP.md`.

Preview without WordPress: https://youthsports-pixel.github.io/borp-calendar/

## What is in here

- `run.py`: one automatic run
- `tools/neon_to_json.py`: reads Neon's public calendar page
- `tools/neon_api.py`: Neon API v2 search for legacy events
- `tools/neon_details.py`: reads Neon event pages (next-gen events, and the fallback), with the cache
- `tools/compare_api_pages.py`: branch test check, API values vs page values
- `tools/build_from_neon.py`: builds the calendar data from Neon plus the sheet overrides
- `tools/sheet_to_programs.py`: reads the Events tab
- `tools/send_alert.py`: the email alert (one per problem)
- `tools/make_loader.py`: makes the WordPress snippet that loads the data file
- `builder/`: the Nov 2026 builder (used when `source` is `sheet`, and for the fixture test)
- `tests/test_live.py`: the tests every run must pass
- `tests/test_fixture.py`: proves the loader version matches the Nov 23 calendar exactly
- `alerts/`: the Apps Script and its setup steps
- `sop/`: SOP 1 for staff (also in the Website calendar project)

## Rules this follows

- Calendar design rules and SOPs 1, 4, 5 and 6 from the Website calendar project. SOP 1: `sop/sop-1-keep-the-calendar-up-to-date.md`.
- Times and places are never guessed. If Neon and the sheet have nothing, the event shows "See the event page".
- An automated scan is not a screen reader test. Test with VoiceOver or NVDA before this replaces the site's Calendar link.
