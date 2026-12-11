#!/usr/bin/env python3
"""One automatic calendar run. GitHub Actions runs this on a schedule (see .github/workflows/rebuild.yml).

1. Read Neon's public calendar (this month and the next config "months_ahead" months) and the event sheet (override list).
2. config "source": "neon" (Dec 2026): read each session's details from its public Neon event page
   (cached by event ID), and build from Neon. "sheet": the Nov 2026 builder (sheet is the master).
3. Test the result with the loader snippet: every month, keyboard, phone widths, axe accessibility scan.
4. Only if every check passes AND something changed: replace docs/calendar-data.json (what borp.org loads).
   If anything fails, nothing is replaced and the site keeps the last good version.

Writes run-result.json (status, plain-words problem and fix, for the email alert) and run-report.txt.
Usage: python3 -I run.py [--dry-run] [--months YYYY-MM,YYYY-MM] [--out FILE]
  --out FILE  write the new data to FILE instead of the live file (implies --dry-run)
"""
import datetime, json, os, shutil, subprocess, sys, tempfile, time, urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, 'config.json')))
PY = [sys.executable, '-I']
UA = {'User-Agent': 'borp-calendar-builder (public event calendar rebuild)'}
report, result = [], {'status': 'stopped', 'changed': False, 'problem': '', 'fix': '', 'key': ''}

def say(x):
    print(x); report.append(x)

def stop(key, problem, fix):
    """key: a short stable name for the problem (one email per problem). problem and fix: plain words."""
    result.update(key=key, problem=problem, fix=fix)
    say('STOPPED: ' + problem)
    say('FIX: ' + fix)
    say('Nothing was changed. borp.org keeps showing the last good version.')
    finish(1)

def finish(code):
    json.dump(result, open(os.path.join(HERE, 'run-result.json'), 'w'), indent=1)
    open(os.path.join(HERE, 'run-report.txt'), 'w').write('\n'.join(report) + '\n')
    sys.exit(code)

def get(url, what, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except Exception as ex:
            err = ex; time.sleep(30 * (i + 1))
    stop('read-' + what.split()[-1].lower(), 'The update could not open %s (%s).' % (what, type(err).__name__),
         'Usually nothing. %s may have been down for a moment. The next update tries again. If this email repeats for a day, tell Raph.' % what[0].upper() + what[1:])

def run(cmd, env=None):
    p = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, env=env)
    return p.returncode, (p.stdout + p.stderr).strip()

def last(txt):
    return (txt.strip().splitlines() or [''])[-1]

def main():
    dry = '--dry-run' in sys.argv or '--out' in sys.argv
    out_file = os.path.abspath(sys.argv[sys.argv.index('--out') + 1]) if '--out' in sys.argv else None
    now = datetime.datetime.now(ZoneInfo('America/Los_Angeles'))
    if '--months' in sys.argv:
        ym = [tuple(int(v) for v in x.split('-')) for x in sys.argv[sys.argv.index('--months') + 1].split(',')]
    else:
        ym, y, m = [], now.year, now.month
        for _ in range(1 + CFG['months_ahead']):
            ym.append((y, m)); y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    source = CFG.get('source', 'sheet')
    say('BORP calendar run, %s (Pacific time). Source: %s' % (now.strftime('%b %d, %Y %I:%M %p'), 'Neon event pages' if source == 'neon' else 'event sheet'))
    say('Months: ' + ', '.join(datetime.date(y, m, 1).strftime('%B %Y') for y, m in ym))
    work = tempfile.mkdtemp(prefix='borp-cal-')
    data, out = os.path.join(work, 'data'), os.path.join(work, 'out')
    os.makedirs(data); os.makedirs(out)

    # 1. sheet (master list in "sheet" mode, override list in "neon" mode)
    open(os.path.join(work, 'events.csv'), 'wb').write(get(CFG['sheet_csv_url'], 'the event sheet'))
    code, txt = run(PY + ['tools/sheet_to_programs.py', os.path.join(work, 'events.csv'), os.path.join(data, 'programs.json')])
    if code:
        stop('sheet-layout', 'The event sheet could not be read: ' + last(txt),
             'Check that the Events tab still has its header row (Event, Start, End, ...) and that no column was renamed.')
    info = json.loads(last(txt))
    say('Event sheet: %d programs. %s' % (info['programs'], info['last_checked'] or 'No "Last checked" line found.'))
    if source != 'neon' and (info['last_checked_days'] == '' or info['last_checked_days'] > 31):
        say('WARNING: the sheet\'s "Last checked" line is more than a month old (or missing). Times and places may be out of date.')
        result['stale_sheet'] = True
    shutil.copy(os.path.join(HERE, 'builder/data/oneoffs.json'), data)

    # 2. Neon public calendar, slowly (Neon blocks fast page loads)
    month_files = []
    for i, (y, m) in enumerate(ym):
        if i: time.sleep(CFG['neon_pause_seconds'])
        page = os.path.join(work, 'neon-%04d-%02d.html' % (y, m))
        open(page, 'wb').write(get(CFG['neon_calendar_url'] + '?month=%d&year=%d' % (m - 1, y), 'the Neon calendar'))
        mf = os.path.join(data, 'neon-%04d-%02d.json' % (y, m)); month_files.append(mf)
        code, txt = run(PY + ['tools/neon_to_json.py', page, str(y), str(m), mf])
        if code:
            stop('neon-calendar-layout', 'The Neon public calendar for %s could not be read.' % datetime.date(y, m, 1).strftime('%B %Y'),
                 'Neon may have changed its calendar page. Tell Raph.')
        say('Neon ' + txt)

    newdata = out_file or os.path.join(work, 'calendar-data.json')
    if source == 'neon':
        # 3a. each session's details from its Neon event page (cached by event ID)
        cache = os.path.join(HERE, 'cache/neon-details.json')
        dbg = os.environ.get('BORP_DEBUG_DIR')
        if dbg:
            os.makedirs(os.path.join(HERE, dbg), exist_ok=True)
            shutil.copy(cache, os.path.join(work, 'page-cache-before.json'))
        # legacy events: Neon API v2, every run. If it fails or the secrets are missing, read pages instead.
        api_cmd = PY + ['tools/neon_api.py', cache] + ['%04d-%02d' % x for x in ym]
        if dbg: api_cmd += ['--fields-out', os.path.join(HERE, dbg, 'api-fields.json')]
        api_cmd += ['--calendar'] + month_files
        code, txt = run(api_cmd)
        try: api = json.loads(last(txt))
        except ValueError: api = {'api': 'failed', 'why': 'no answer'}
        skip = []
        if code == 0 and api.get('api') == 'ok':
            say('Neon API: %d legacy events read by search (%d event lookups for fields the search does not offer).' % (api['events'], api['extra_gets']))
            skip = ['--skip-api-run', api['run']]
        else:
            note = 'the API secrets are not set' if api.get('api') == 'no-secrets' else (api.get('why') or 'it failed')
            say('NOTE: Neon API not used this run (%s). Event pages were read instead. Edits still come through, at least once a day.' % note)
            result['api_fallback'] = note
        if dbg:
            code2, txt2 = run(PY + ['tools/compare_api_pages.py', os.path.join(work, 'page-cache-before.json'), cache] + month_files)
            open(os.path.join(HERE, dbg, 'api-vs-page.txt'), 'w').write(txt2 + '\n')
        code, txt = run(PY + ['tools/neon_details.py', cache] + month_files + ['--pause', str(CFG['neon_detail_pause_seconds'])] + skip)
        if code:
            stop('neon-details-crash', 'Reading the Neon event pages failed: ' + last(txt), 'Tell Raph. This needs a fix in the calendar code.')
        say('Neon event pages: ' + last(txt))
        code, txt = run(PY + ['tools/build_from_neon.py', 'config.json', cache, os.path.join(data, 'programs.json'),
                              os.path.join(data, 'oneoffs.json'), out, '--data', data] + ['%04d-%02d' % x for x in ym])
        say(''); say(txt)
        if code:
            msg = last(txt)
            if msg.startswith('UNREADABLE'):
                stop('neon-unreadable', msg.replace('UNREADABLE: ', ''),
                     'Nothing to fix in the events. Neon probably changed its event pages. Tell Raph.')
            stop('neon-title', 'The update stopped on a Neon event title: ' + msg,
                 'Fix that event\'s title in Neon using the SOP 4 formats (for example "Canceled! " at the start, or " - 9-10am" at the end).')
        new = json.load(open(os.path.join(out, 'calendar-data.json')))
        new['built'] = now.strftime('%b %d, %Y %I:%M %p')
    else:
        # 3b. the Nov 2026 builder: the sheet is the master list
        env = dict(os.environ, BORP_UNKNOWN=CFG['unknown_titles'])
        code, txt = run(PY + ['builder/scripts/build_multi.py', 'builder/in/demo-nov10.html', data, out, '-',
                              ','.join('%04d-%02d' % x for x in ym), now.strftime('%b %d, %Y %I:%M %p')], env)
        if code:
            stop('builder-' + last(txt)[:40], 'The update stopped: ' + last(txt),
                 'Add the event to the event sheet, or fix its title in Neon using the SOP 4 formats.')
        rep = [f for f in os.listdir(out) if f.endswith('build-report.txt')][0]
        say(''); say(open(os.path.join(out, rep)).read().strip())
        new = json.load(open(os.path.join(out, 'calendar-data.json')))
        new.pop('unknown', None)

    # 4. sanity: a month should not suddenly lose most of its sessions (sign that Neon's page changed)
    live_path = os.path.join(HERE, 'docs/calendar-data.json')
    old = json.load(open(live_path)) if os.path.exists(live_path) else None
    if old:
        before = dict(((M['y'], M['m']), len(M['s'])) for M in old['M'])
        for M in new['M']:
            b = before.get((M['y'], M['m']))
            if b and b >= CFG.get('drop_check_min_sessions', 0) and len(M['s']) < b * CFG['max_drop_ratio']:
                stop('drop-%d-%d' % (M['y'], M['m']), '%s %d dropped from %d to %d sessions. That looks like a reading problem, not a real change.' % (M['n'], M['y'], b, len(M['s'])),
                     'Check that %s\'s sessions are still on the Neon public calendar. If they are, tell Raph.' % M['n'])

    # 5. tests with the loader snippet that is on borp.org
    json.dump(new, open(newdata, 'w', encoding='ascii'), separators=(',', ':'), sort_keys=True)
    loader = os.path.join(HERE, 'wordpress/loader-snippet.html')
    code, txt = run(PY + ['tests/test_live.py', loader, newdata, CFG['axe_path']])
    say(''); say('TESTS'); say(txt)
    # warnings never stop the update; they are collected for the weekly email (tools/send_alert.py)
    lines = txt.splitlines()
    result['long_titles'] = [l.split('::', 2)[2] for l in lines if l.startswith('::warning title=Event title too long::')]
    result['warnings'] = [l.split('::', 2)[2] for l in lines if l.startswith('::warning title=Calendar warning::')]
    if code:
        stop('tests', 'A calendar test failed, so the update was not published.', 'Tell Raph. The report lists which test failed.')

    # 6. publish only if the events changed (the built time alone is not a change)
    strip = lambda d: dict((k, v) for k, v in d.items() if k != 'built') if d else None
    if old and strip(old) == strip(new):
        result.update(status='ok', changed=False); say(''); say('No changes since the last update. Nothing replaced.')
        finish(0)
    if old:
        say(''); say('WHAT CHANGED'); say(diff(old, new))
    if dry:
        result.update(status='ok', changed=True); say('DRY RUN: not replacing the live data file.'); finish(0)
    shutil.copy(newdata, live_path)
    write_preview(loader)
    open(os.path.join(HERE, 'docs/last-report.txt'), 'w').write('\n'.join(report) + '\n')
    result.update(status='ok', changed=True); say(''); say('UPDATED: borp.org will show this within about 10 minutes.')
    finish(0)

def write_preview(loader):
    """docs/index.html: the calendar as a plain page, for checking before or without WordPress."""
    page = ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>BORP programs calendar (preview)</title></head>\n<body><main>\n'
            + open(loader, encoding='ascii').read() + '\n</main></body></html>\n')
    open(os.path.join(HERE, 'docs/index.html'), 'w', encoding='ascii').write(page)

def diff(old, new):
    def rows(d):
        r = {}
        for M in d['M']:
            for s in M['s']:
                p = d['P'][s[1]]
                st = ['', ' (CLOSED)', ' (CANCELED)'][s[3]]
                r[(M['y'], M['m'], s[0], s[2])] = '%s %d: %s, %s to %s, %s%s' % (M['n'], s[0], p[0], s[4] or p[2] or '?', s[5] or p[3] or '?', p[4] or 'no place', st)
        return r
    a, b = rows(old), rows(new)
    both = set((M['y'], M['m']) for M in old['M']) & set((M['y'], M['m']) for M in new['M'])
    out = []
    gone = [M for M in old['M'] if (M['y'], M['m']) not in both]; added = [M for M in new['M'] if (M['y'], M['m']) not in both]
    if gone: out.append('  Months no longer shown: ' + ', '.join('%s %d' % (M['n'], M['y']) for M in gone))
    if added: out.append('  Months added: ' + ', '.join('%s %d' % (M['n'], M['y']) for M in added))
    a = dict((k, v) for k, v in a.items() if k[:2] in both); b = dict((k, v) for k, v in b.items() if k[:2] in both)
    for k in sorted(set(a) | set(b)):
        if k not in a: out.append('  NEW      ' + b[k])
        elif k not in b: out.append('  REMOVED  ' + a[k])
        elif a[k] != b[k]: out.append('  CHANGED  ' + a[k] + '\n        now ' + b[k])
    return '\n'.join(out) or '  (no session changes)'

if __name__ == '__main__':
    main()
