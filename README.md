# BORP programs calendar

This keeps the calendar on borp.org up to date by itself. Nobody pastes code after setup.

Public event information only. No member names, no Zoom links, no keys or passwords.

## How it works

1. A program manager changes an event in Neon. Editing Neon is the sign-off.
2. Every 2 hours from 6 AM to 10 PM Pacific, GitHub runs `run.py`. It reads:
   - the Events tab of the event sheet (times, places, who can come), and
   - Neon's public calendar for this month and next (dates, Canceled, Closed).
3. It builds the calendar data with the builder and runs every test:
   - script check (no ampersand, no backslash, plain ASCII)
   - every month, month tabs, list and month view
   - keyboard, and phone widths 380 and 320
   - axe accessibility scan with 0 issues allowed
   - tap targets at least 44 pixels tall
4. Only if every test passes and something changed, it replaces `docs/calendar-data.json`.
   borp.org loads that file, so the calendar updates within about 10 minutes.
5. If anything fails, nothing is replaced. borp.org keeps the last good version.
   GitHub opens an issue called "The calendar stopped updating" with the reason.
   The issue closes by itself once a run works again.

## Run it now

GitHub, Actions tab, "Rebuild calendar", "Run workflow".

## When it stops

The report in the issue says why. Most common:

- **No match for Neon title.** An event in Neon has no row on the event sheet. Add a row to the sheet, or fix the title in Neon using the SOP 4 formats.
- **Could not read.** Neon or Google was down. The next run tries again.
- **A month dropped from X to Y sessions.** That usually means Neon's page changed. A person should check.

## Settings (`config.json`)

- `unknown_titles`: what to do with a Neon event that is not on the sheet.
  - `stop` (default): the whole update waits until someone adds a sheet row.
  - `leave_off`: update everything else and leave that event off.
  - `details_only`: show it with no time or place, and a Details link to its Neon page.
- `months_ahead`: how many months after this one to show. Default 1.
- `max_drop_ratio`: stop if a month loses more than this share of its sessions. Default 0.5.

## Setup, once

**For Dora (borp.org):**

1. Open the calendar page in Elementor (page ID 18930) and click the HTML widget.
2. Replace everything in it with the contents of `wordpress/loader-snippet.html`.
3. Save. Do not edit the snippet by hand.

After this, WordPress never needs to change for event updates.

**GitHub Pages:** Settings, Pages, "Deploy from a branch", branch `main`, folder `/docs`.

Preview without WordPress: https://youthsports-pixel.github.io/borp-calendar/

## What is in here

- `run.py`: one automatic run
- `builder/`: the calendar builder (Nov 23, 2026, plus months across a new year and the data file)
- `tools/neon_to_json.py`: reads Neon's public calendar page
- `tools/sheet_to_programs.py`: reads the Events tab
- `tools/make_loader.py`: makes the WordPress snippet that loads the data file
- `tests/test_live.py`: the tests every run must pass
- `tests/test_fixture.py`: proves the loader version matches the Nov 23 calendar exactly
- `builder/data/oneoffs.json`: one-time events that are in Neon but not on the sheet

## Rules this follows

- Calendar design rules and SOP 1, 4 and 5 from the Website calendar project.
- The builder stops instead of guessing times or places.
- An automated scan is not a screen reader test. Test with VoiceOver or NVDA before this replaces the site's Calendar link.
