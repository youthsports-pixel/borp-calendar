#!/usr/bin/env python3
"""Email Molly when the automatic update stops, and once when it works again.

Usage: python3 -I tools/send_alert.py run-result.json state/alert-state.json RUN_URL
       python3 -I tools/send_alert.py --test RUN_URL
  --test sends one test email to youthsports@borp.org (not Molly) and changes nothing else.
  python3 -I tools/send_alert.py --test-weekly RUN_URL
  --test-weekly sends one test of the weekly warnings email (a made-up week with one long title)
  to the test address only (not Molly). Changes nothing else.
Reads ALERT_URL and ALERT_TOKEN from the environment (GitHub Secrets). Never prints them.
One email per problem: the same problem on the next runs sends nothing more.
Quiet hours, 10 PM to 7 AM Pacific: a stop email is held, and the first run at or after 7 AM sends it
if the calendar is still stopped (if it fixed itself by then, no email). A "back to normal" email is
held the same way and sent by the first good run at or after 7 AM.
(The site keeps showing the last good calendar either way.)
Weekly warnings email: warnings never stop an update. Each run remembers them in the state file, and the
first run on Monday at or after 9 AM Pacific emails Molly a list of what was seen in the last 7 days
(event titles to shorten in Neon, plus notes for Raph). No warnings that week, no email.
Robot health problems (run-result.json "health", from tools/health.py) are added to those notes for Raph,
so the Monday email mentions them. They never send an email of their own from here.
If the secrets are not set, it does nothing and says so.
"""
import datetime, json, os, sys, urllib.request
from zoneinfo import ZoneInfo

QUIET_FROM, QUIET_TO = 22, 7  # 10 PM to 7 AM Pacific

def quiet_hours(now=None):
    """True between 10 PM and 7 AM Pacific. BORP_ALERT_NOW (ISO time) overrides the clock, for tests only."""
    if now is None:
        fake = os.environ.get('BORP_ALERT_NOW')
        now = datetime.datetime.fromisoformat(fake) if fake else datetime.datetime.now(datetime.timezone.utc)
    h = now.astimezone(ZoneInfo('America/Los_Angeles')).hour
    return h >= QUIET_FROM or h < QUIET_TO

TEST = sys.argv[1] in ('--test', '--test-weekly')
url, token = os.environ.get('ALERT_URL', ''), os.environ.get('ALERT_TOKEN', '')

def send(subject, body, kind='alert'):
    if not url or not token:
        print('Email alerts are not set up yet (no ALERT_URL or ALERT_TOKEN secret). Skipped. This email would have been:')
        print('Subject: ' + subject); print(body); return False
    payload = json.dumps({'token': token, 'subject': subject, 'body': body, 'test': TEST, 'kind': kind}).encode()
    req = urllib.request.Request(url, data=payload, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            answer = r.read().decode('utf-8', 'replace').strip()[:40]
    except Exception as ex:
        print('Email alert could not be sent (%s).' % type(ex).__name__); return False
    print('Email alert answer: %s' % answer)
    return answer == 'sent'

def weekly_body(titles, notes, run_url):
    """titles: list of (title, last seen date). notes: list of text for Raph."""
    body = ['Hi,', '', 'The borp.org programs calendar kept updating this week. Nothing is broken, and members can see every event.', '']
    if titles:
        body += ['These event titles have a word too long to fit in a day box of the full calendar grid:']
        body += ['- %s (last seen %s)' % (t, d.strftime('%a %b %d')) for t, d in titles]
        body += ['', 'What to do: in Neon, shorten the long word or split it into two words. The next update picks it up.',
                 'Until then, some browsers show the full calendar as a day-by-day list instead of the grid.', '']
    if notes:
        body += ['Notes for Raph (nothing for Molly to do):'] + ['- ' + n for n in notes] + ['']
    body += ['Details for Raph: ' + run_url]
    return '\n'.join(body)

WEEKLY_SUBJECT = 'Website calendar: titles to check this week'

if sys.argv[1] == '--test-weekly':
    fake = [('MicroMobilityXYZ Demo (Oakland) at Grassroots Open Assistive Tech (GOAT)', datetime.date(2026, 12, 12))]
    ok = send(WEEKLY_SUBJECT, 'This is a test with a made-up week. Nothing needs fixing.\n\n' + weekly_body(fake, [], sys.argv[2]), 'weekly')
    sys.exit(0 if ok else 1)

if TEST:
    body = '\n'.join(['Hi,', '', 'This is a test of the borp.org programs calendar alerts.',
                      'If you can read this, alerts work. Molly gets real alerts. Test emails come only to this address.', '',
                      'Details for Raph: ' + sys.argv[2]])
    ok = send('Website calendar alert test', body)
    sys.exit(0 if ok else 1)

result_path, state_path, run_url = sys.argv[1], sys.argv[2], sys.argv[3]
result = json.load(open(result_path))
try: state = json.load(open(state_path))
except FileNotFoundError: state = {'open_problem': ''}

if result.get('status') == 'stopped':
    key = result.get('key') or 'unknown'
    if state.get('open_problem') == key:
        print('Same problem as before (%s). Molly already has an email about it.' % key)
    elif quiet_hours():
        # Not marked as sent, so the first run at or after 7 AM that is still stopped sends it.
        print('Quiet hours (10 PM to 7 AM Pacific): email held. The first run at or after 7 AM sends it if still stopped.')
    else:
        body = '\n'.join([
            'Hi Molly,', '',
            'The automatic update of the borp.org programs calendar stopped.', '',
            'What happened:', result.get('problem', ''), '',
            'The website still shows the last good calendar, so members can still use it.', '',
            'What to do:', result.get('fix', ''), '',
            'After the fix, the next update picks it up (every 30 minutes).',
            'You will get one more email when it is back to normal.', '',
            'Details for Raph: ' + run_url])
        if send('Website calendar stopped updating', body):
            state['open_problem'] = key
elif result.get('status') == 'ok' and state.get('open_problem') and quiet_hours():
    # Still marked open, so the first good run at or after 7 AM sends the "back to normal" email.
    print('Quiet hours (10 PM to 7 AM Pacific): "back to normal" email held until 7 AM.')
elif result.get('status') == 'ok' and state.get('open_problem'):
    body = '\n'.join(['Hi Molly,', '', 'The borp.org programs calendar is updating again. Nothing else to do.', '',
                      'Details for Raph: ' + run_url])
    if send('Website calendar is back to normal', body):
        state['open_problem'] = ''

# Weekly warnings email
WEEKLY_DAY, WEEKLY_HOUR = 0, 9  # Monday, 9 AM Pacific
fake = os.environ.get('BORP_ALERT_NOW')
now = (datetime.datetime.fromisoformat(fake) if fake else datetime.datetime.now(datetime.timezone.utc)).astimezone(ZoneInfo('America/Los_Angeles'))
today = now.date()
seen = state.get('warnings_seen', {})
for t in result.get('long_titles', []):
    seen['title:' + t] = today.isoformat()
for w in result.get('warnings', []):
    if w.startswith('Event title too long') or 'grid switched to the day list' in w:
        continue  # covered by the named titles
    seen['note:' + w] = today.isoformat()
for p in ((result.get('health') or {}).get('open', []) if (result.get('health') or {}).get('weekly_note') else []):
    if p.get('weekly'): seen['note:Robot health: ' + p['weekly']] = today.isoformat()
week_ago = (today - datetime.timedelta(days=7)).isoformat()
if now.weekday() == WEEKLY_DAY and now.hour >= WEEKLY_HOUR and not quiet_hours(now) and state.get('weekly_sent') != today.isoformat():
    titles = sorted(k[6:] for k, d in seen.items() if k.startswith('title:') and d >= week_ago)
    notes = sorted(k[5:] for k, d in seen.items() if k.startswith('note:') and d >= week_ago)
    if not titles and not notes:
        state['weekly_sent'] = today.isoformat()
        print('Weekly warnings email: nothing to report this week. No email.')
    else:
        body = weekly_body([(t, datetime.date.fromisoformat(seen['title:' + t])) for t in titles], notes, run_url)
        if send(WEEKLY_SUBJECT, body, 'weekly'):
            state['weekly_sent'] = today.isoformat()
old = (today - datetime.timedelta(days=14)).isoformat()
state['warnings_seen'] = dict((k, d) for k, d in seen.items() if d >= old)
json.dump(state, open(state_path, 'w'), indent=1)
