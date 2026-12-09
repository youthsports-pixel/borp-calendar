#!/usr/bin/env python3
"""Email Molly when the automatic update stops, and once when it works again.

Usage: python3 -I tools/send_alert.py run-result.json state/alert-state.json RUN_URL
       python3 -I tools/send_alert.py --test RUN_URL
  --test sends one test email to youthsports@borp.org (not Molly) and changes nothing else.
Reads ALERT_URL and ALERT_TOKEN from the environment (GitHub Secrets). Never prints them.
One email per problem: the same problem on the next runs sends nothing more.
Quiet hours, 10 PM to 7 AM Pacific: a stop email is held, and the first run at or after 7 AM sends it
if the calendar is still stopped (if it fixed itself by then, no email). A "back to normal" email is
held the same way and sent by the first good run at or after 7 AM.
(The site keeps showing the last good calendar either way.)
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

TEST = sys.argv[1] == '--test'
url, token = os.environ.get('ALERT_URL', ''), os.environ.get('ALERT_TOKEN', '')

def send(subject, body):
    if not url or not token:
        print('Email alerts are not set up yet (no ALERT_URL or ALERT_TOKEN secret). Skipped.'); return False
    payload = json.dumps({'token': token, 'subject': subject, 'body': body, 'test': TEST}).encode()
    req = urllib.request.Request(url, data=payload, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            answer = r.read().decode('utf-8', 'replace').strip()[:40]
    except Exception as ex:
        print('Email alert could not be sent (%s).' % type(ex).__name__); return False
    print('Email alert answer: %s' % answer)
    return answer == 'sent'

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
json.dump(state, open(state_path, 'w'), indent=1)
