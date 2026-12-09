# SOP 1: Keep the website calendar up to date

**Staff only edit Neon.** The calendar on borp.org updates by itself. Nobody pastes code, and nobody has to start anything.

(Until Dec 2026, this SOP said to rebuild the calendar in a chat and paste it into WordPress. That is no longer needed. Since Dec 8, 2026 the calendar reads Neon directly.)

## What to do when an event changes

Edit the event in Neon and save. Editing Neon is the sign-off: whoever updates the event is responsible for it.

- **New event:** create it in Neon with a Category, the date, start and end time, and the street address. It appears on its own, with Neon's details.
- **Canceled or closed for one day:** SOP 4 title formats (`Canceled! ` or `**CLOSED** ` at the start of the title).
- **Different time for one day:** change the event's time in Neon, or use the SOP 4 title format (` - 9-10am` at the end).
- **Different place:** change the event's address in Neon.
- **Hide an event from the public calendar:** set "Show on public calendar?" to No on the event sheet.
- **Who can come (Members only, Open to everyone, Spectator event):** still comes from the event sheet for programs already on it. New programs show no label until they get a sheet row.

## When it shows up

Every 30 minutes, around the clock, an update reads Neon, rebuilds, and runs every test, including the accessibility scan at desktop and phone widths. If everything passes, borp.org shows the change within about 10 minutes.

To update right away: GitHub, repo `youthsports-pixel/borp-calendar`, Actions tab, "Rebuild calendar", "Run workflow". Or use SOP 6 prompt C.

## If the update stops

Molly gets one email that says what broke and the one thing to fix. If it stops between 10 PM and 7 AM, the email waits until 7 AM (and is skipped if it fixed itself by then). The "back to normal" email also waits until 7 AM. The website keeps showing the last good calendar, so members can still use it. After the fix, the next update picks it up, and Molly gets one "back to normal" email.

For help with a stop, use SOP 6 prompt B.

## Good to know

- Neon hides place names (like "Berkeley Adult School Gym") on public pages. For programs on the event sheet, the place name comes from the sheet when its street matches Neon's. New events show the street address only.
- Do not turn on Neon's "display event location". It prints Zoom links on public pages.
- The update never reads or keeps Zoom links.
- The event sheet is now an override list. Keep its "Last checked" line current when you review it.
- An automated accessibility scan is not a screen reader test. Before the calendar replaces the site's Calendar link, someone tests it with VoiceOver or NVDA, ideally a blind or low-vision BORP member.
