#!/usr/bin/env python3
"""Robot health: notice when the calendar robot still "works" but has quietly got worse.

Why (Dec 15, 2026): for four days every run passed, so no alert fired. But the Neon API answers had
become unusable, every run re-read all 240 Neon event pages (about 3,500 page loads a day instead of
about 50), runs took 31 minutes instead of 5, and three events lost their time and place.
A stop alert cannot see that. These checks can.

Usage: python3 -I tools/health.py --budget STATE.json CONFIG.json
         before the page reads: prints {"max_reads": n, "used_24h": n, "day_limit": n}
       python3 -I tools/health.py FACTS.json STATE.json CONFIG.json
         at the end of every run: adds the run to STATE (state/health.json, the last 8 days of runs),
         works out which problems are open, and prints {"open": [...], "new": [...], "closed": [...], ...}

What a run reports (FACTS, written by run.py):
  at, secs, status, api ("ok", "partial", "unusable", "suspect", "failed", "no-secrets" or null),
  page_reads, page_left, no_details [{id, label, day}], last_good [{id, label, day}]

The checks. A problem opens only after config health "runs_in_a_row" runs in a row (default 4, about
half a day), so one odd run or a short Neon outage stays quiet. It closes after as many good runs.
  api        the Neon API data was not usable
  slow       runs took longer than "slow_run_minutes" (default 15; normal is about 5)
  blank      the same upcoming events have no details from Neon (they show "See the event page")
  last-good  upcoming events are on their last good details because Neon could not be re-read
  pages      more than "page_reads_per_day_warn" Neon pages (default 300) were loaded in 24 hours
  gap        no run for more than "max_gap_hours" (default 6) before this one
"pages" and "gap" open and close on a single run.

Page budget: at most "max_page_reads_per_run" pages a run (default 100, about 10 minutes) and
"max_page_reads_per_day" in any 24 hours (default 400). A normal day needs about 50; a day with the
API down needs about 280 (every page once). Whatever does not fit waits; the calendar keeps the
last good details meanwhile.

Nobody is emailed from here. Config health "notify": "issue" = open problems go to one GitHub issue for
Raph (tools/health_issue.py); "weekly" = no issue. Config health "weekly_note": true = they are also
listed in the Monday email's "Notes for Raph" (tools/send_alert.py), which Molly and Raph both get.
"""
import datetime, json, sys
from zoneinfo import ZoneInfo

DEFAULTS = {'notify': 'issue', 'weekly_note': True, 'runs_in_a_row': 4, 'slow_run_minutes': 15,
            'max_page_reads_per_run': 100, 'max_page_reads_per_day': 400, 'page_reads_per_day_warn': 300,
            'max_gap_hours': 6}
KEEP_DAYS = 8
API_BAD = ('partial', 'unusable', 'suspect', 'failed', 'no-secrets')

def settings(cfg):
    h = dict(DEFAULTS); h.update(cfg.get('health') or {}); return h

def when(v):
    try: at = datetime.datetime.fromisoformat((v or '').replace('Z', '+00:00'))
    except (ValueError, AttributeError): return None
    return at if at.tzinfo else at.replace(tzinfo=datetime.timezone.utc)

def reads_24h(runs, now):
    day = datetime.timedelta(hours=24)
    return sum(int(r.get('reads') or 0) for r in runs if when(r.get('at')) and datetime.timedelta(0) <= now - when(r['at']) < day)

def budget(state, h, now):
    used = reads_24h(state.get('runs', []), now)
    return {'max_reads': max(0, min(int(h['max_page_reads_per_run']), int(h['max_page_reads_per_day']) - used)),
            'used_24h': used, 'day_limit': int(h['max_page_reads_per_day'])}

def pacific(at):
    return at.astimezone(ZoneInfo('America/Los_Angeles'))

def nice(at):
    return pacific(at).strftime('%a %b %d, %I:%M %p').replace(' 0', ' ')

def names(items, limit=5):
    seen, out = set(), []
    for it in items:
        if it['id'] in seen: continue
        seen.add(it['id']); out.append(it['label'])
    more = len(out) - limit
    return '; '.join(out[:limit]) + ('; and %d more' % more if more > 0 else '')

def evaluate(state, facts, h):
    """Add this run to the state, then open and close problems. Returns the summary run.py prints."""
    now = when(facts.get('at')) or datetime.datetime.now(datetime.timezone.utc)
    runs = [r for r in state.get('runs', []) if when(r.get('at')) and now - when(r['at']) < datetime.timedelta(days=KEEP_DAYS)]
    prev = when(runs[-1]['at']) if runs else None
    today = pacific(now).date().isoformat()
    upcoming = lambda items: [it for it in (items or []) if it.get('day', '') >= today]
    blank, last_good = upcoming(facts.get('no_details')), upcoming(facts.get('last_good'))
    built = facts.get('no_details') is not None  # False when the run stopped before the build
    used = reads_24h(runs, now) + int(facts.get('page_reads') or 0)
    gap_hours = (now - prev).total_seconds() / 3600 - (facts.get('secs') or 0) / 3600 if prev else None
    raw = {  # True = bad on this run, False = fine, None = this run cannot tell
        'api': None if facts.get('api') is None else facts['api'] in API_BAD,
        'slow': None if facts.get('secs') is None or facts.get('status') != 'ok' else facts['secs'] > h['slow_run_minutes'] * 60,
        'blank': bool(blank) if built else None,
        'last-good': bool(last_good) if built else None,
        'pages': used >= h['page_reads_per_day_warn'],
        'gap': None if gap_hours is None else gap_hours > h['max_gap_hours'],
    }
    run = {'at': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'secs': facts.get('secs'), 'status': facts.get('status'),
           'api': facts.get('api'), 'reads': int(facts.get('page_reads') or 0), 'left': int(facts.get('page_left') or 0),
           'blank': sorted(set(it['id'] for it in blank)), 'last_good': sorted(set(it['id'] for it in last_good)), 'raw': raw}
    runs.append(run)

    n = max(1, int(h['runs_in_a_row']))
    def streak(key, want, need):
        """True if the last `need` runs that could tell all have raw[key] == want."""
        told = [r['raw'].get(key) for r in runs if (r.get('raw') or {}).get(key) is not None][-need:]
        return len(told) == need and all(v is want for v in told)
    def since(key):
        """Start of the current unbroken bad stretch for this check."""
        at = run['at']
        for r in reversed(runs):
            v = (r.get('raw') or {}).get(key)
            if v is False: break
            if v is True: at = r['at']
        return at

    slow_secs = [r['secs'] for r in runs if (r.get('raw') or {}).get('slow') is not None][-n:]
    # the upcoming events that had no details on every one of the last n runs that got as far as the build
    stuck = set(run['blank'])
    for r in [r for r in runs if (r.get('raw') or {}).get('blank') is not None][-n:]:
        stuck &= set(r.get('blank') or [])
    stuck_items = [it for it in blank if it['id'] in stuck] or blank
    note = ' (%s)' % facts['api_note'] if facts.get('api_note') else ''
    texts = {  # key: (for the GitHub issue, with numbers and names; for the Monday email, always the same words)
        'api': ('The Neon API data has not been usable since %s%s. Event details are being read from Neon event pages instead (slower, and limited to %d page loads a day).'
                % (nice(when(since('api'))), note, h['max_page_reads_per_day']),
                'The Neon API data was not usable, so event pages were read instead.'),
        'slow': ('The last %d updates took about %d minutes each (normal is about 5).' % (len(slow_secs), round(sum(slow_secs) / max(1, len(slow_secs)) / 60)),
                 'Updates were taking much longer than normal.'),
        'blank': ('These upcoming events show no time or place on the calendar ("See the event page") because their Neon details could not be read: %s.' % names(stuck_items),
                  'Some upcoming events showed no time or place because Neon could not be read for them.'),
        'last-good': ('These upcoming events are showing their last good details because Neon could not be re-read (they go blank after config max_stale_days): %s.' % names(last_good),
                      'Some events were shown with their last good details because Neon could not be re-read.'),
        'pages': ('The robot loaded %d Neon event pages in the last 24 hours (a normal day is about 50). It stops at %d a day%s.'
                  % (used, h['max_page_reads_per_day'], ', and %d pages are waiting for a later run' % run['left'] if run['left'] else ''),
                  'The robot loaded far more Neon event pages than normal.'),
        'gap': ('No update ran for %d hours before this one (GitHub normally starts one every 1 to 2 hours).' % round(gap_hours or 0),
                'There was a long gap with no calendar updates.'),
    }
    was = dict(state.get('open') or {})
    now_open, new, closed = {}, [], []
    for key in ('api', 'slow', 'blank', 'last-good', 'pages', 'gap'):
        need = 1 if key in ('pages', 'gap') else n
        if key in was:
            if streak(key, False, need):
                closed.append(key); continue
            now_open[key] = dict(was[key])
            if raw.get(key): now_open[key]['text'] = texts[key][0]  # keep the numbers and names current
            now_open[key]['recovering'] = raw.get(key) is False
        elif streak(key, True, need):
            now_open[key] = {'since': since(key), 'text': texts[key][0], 'weekly': texts[key][1]}; new.append(key)
    state['runs'], state['open'] = runs, now_open
    return {'notify': h['notify'], 'weekly_note': bool(h['weekly_note']), 'runs_in_a_row': n, 'new': new, 'closed': closed, 'page_reads_24h': used,
            'open': [dict(v, key=k) for k, v in now_open.items()]}

def save(state, path):
    """One line per run, so the file stays small and its history is easy to read."""
    runs = ',\n'.join('  ' + json.dumps(r, sort_keys=True, separators=(',', ':')) for r in state.get('runs', []))
    open(path, 'w').write('{\n "open": %s,\n "runs": [\n%s\n ]\n}\n' % (json.dumps(state.get('open') or {}, sort_keys=True), runs))

def main():
    a = sys.argv[1:]
    if a and a[0] == '--budget':
        try: state = json.load(open(a[1]))
        except (FileNotFoundError, ValueError): state = {}
        print(json.dumps(budget(state, settings(json.load(open(a[2]))), datetime.datetime.now(datetime.timezone.utc)))); return
    facts = json.load(open(a[0]))
    try: state = json.load(open(a[1]))
    except (FileNotFoundError, ValueError): state = {}
    out = evaluate(state, facts, settings(json.load(open(a[2]))))
    save(state, a[1])
    print(json.dumps(out))

if __name__ == '__main__':
    main()
