#!/usr/bin/env python3
"""One automatic calendar run. GitHub Actions runs this on a schedule (see .github/workflows/rebuild.yml).

1. Read the Events tab of the event sheet and Neon's public calendar (this month and next).
2. Build the calendar data with the builder.
3. Test it with the loader snippet: script check, every month, keyboard, phone widths, axe accessibility scan.
4. Only if every check passes AND something changed: replace docs/calendar-data.json (what borp.org loads).
   If anything fails, nothing is replaced and the site keeps the last good version.

Writes run-result.json and run-report.txt for the workflow (it opens a GitHub issue when a run stops).
Usage: python3 -I run.py [--dry-run] [--months YYYY-MM,YYYY-MM]
"""
import datetime, json, os, shutil, subprocess, sys, tempfile, time, urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, 'config.json')))
PY = [sys.executable, '-I']
UA = {'User-Agent': 'borp-calendar-builder (public event calendar rebuild)'}
report, result = [], {'status': 'stopped', 'changed': False, 'reason': ''}

def say(x):
    print(x); report.append(x)

def stop(reason):
    result['reason'] = reason
    say('STOPPED: ' + reason)
    say('Nothing was changed. borp.org keeps showing the last good version.')
    finish(1)

def finish(code):
    json.dump(result, open(os.path.join(HERE, 'run-result.json'), 'w'), indent=1)
    open(os.path.join(HERE, 'run-report.txt'), 'w').write('\n'.join(report) + '\n')
    sys.exit(code)

def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except Exception as ex:
            err = ex; time.sleep(30 * (i + 1))
    stop('Could not read %s (%s)' % (url.split('?')[0], err))

def run(cmd, env=None):
    p = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, env=env)
    return p.returncode, (p.stdout + p.stderr).strip()

def main():
    dry = '--dry-run' in sys.argv
    now = datetime.datetime.now(ZoneInfo('America/Los_Angeles'))
    if '--months' in sys.argv:
        ym = [tuple(int(v) for v in x.split('-')) for x in sys.argv[sys.argv.index('--months') + 1].split(',')]
    else:
        ym, y, m = [], now.year, now.month
        for _ in range(1 + CFG['months_ahead']):
            ym.append((y, m)); y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    say('BORP calendar run, %s (Pacific time)' % now.strftime('%b %d, %Y %I:%M %p'))
    say('Months: ' + ', '.join(datetime.date(y, m, 1).strftime('%B %Y') for y, m in ym))
    work = tempfile.mkdtemp(prefix='borp-cal-')
    data, out = os.path.join(work, 'data'), os.path.join(work, 'out')
    os.makedirs(data); os.makedirs(out)

    # 1. sheet
    open(os.path.join(work, 'events.csv'), 'wb').write(get(CFG['sheet_csv_url']))
    code, txt = run(PY + ['tools/sheet_to_programs.py', os.path.join(work, 'events.csv'), os.path.join(data, 'programs.json')])
    if code: stop('Event sheet problem: ' + txt.splitlines()[-1])
    info = json.loads(txt.splitlines()[-1])
    say('Event sheet: %d programs. %s' % (info['programs'], info['last_checked'] or 'No "Last checked" line found.'))
    if info['last_checked_days'] == '' or info['last_checked_days'] > 31:
        say('WARNING: the sheet\'s "Last checked" line is more than a month old (or missing). Times and places may be out of date.')
        result['stale_sheet'] = True
    shutil.copy(os.path.join(HERE, 'builder/data/oneoffs.json'), data)

    # 2. Neon, slowly (Neon blocks fast page loads)
    for i, (y, m) in enumerate(ym):
        if i: time.sleep(CFG['neon_pause_seconds'])
        page = os.path.join(work, 'neon-%04d-%02d.html' % (y, m))
        open(page, 'wb').write(get(CFG['neon_calendar_url'] + '?month=%d&year=%d' % (m - 1, y)))
        code, txt = run(PY + ['tools/neon_to_json.py', page, str(y), str(m), os.path.join(data, 'neon-%04d-%02d.json' % (y, m))])
        if code: stop('Could not read Neon for %d-%02d: %s' % (y, m, txt.splitlines()[-1]))
        say('Neon ' + txt)

    # 3. build
    env = dict(os.environ, BORP_UNKNOWN=CFG['unknown_titles'])
    code, txt = run(PY + ['builder/scripts/build_multi.py', 'builder/in/demo-nov10.html', data, out, '-',
                          ','.join('%04d-%02d' % x for x in ym), now.strftime('%b %d, %Y %I:%M %p')], env)
    if code:
        stop('The builder stopped: ' + txt.splitlines()[-1] + '\nFix: add the event to the sheet (or fix its title in Neon using the SOP 4 formats), then the next run picks it up.')
    rep = [f for f in os.listdir(out) if f.endswith('build-report.txt')][0]
    say(''); say(open(os.path.join(out, rep)).read().strip())
    new = json.load(open(os.path.join(out, 'calendar-data.json')))
    unknown = new.pop('unknown', [])
    if unknown:
        say(''); say('NOT ON THE SHEET (setting: %s)' % CFG['unknown_titles'])
        for u in unknown: say('  ' + u)
        result['unknown'] = unknown

    # 4. sanity: a month should not suddenly lose most of its sessions (sign that Neon's page changed)
    live_path = os.path.join(HERE, 'docs/calendar-data.json')
    old = json.load(open(live_path)) if os.path.exists(live_path) else None
    if old:
        before = dict(((M['y'], M['m']), len(M['s'])) for M in old['M'])
        for M in new['M']:
            b = before.get((M['y'], M['m']))
            if b and len(M['s']) < b * CFG['max_drop_ratio']:
                stop('%s %d dropped from %d to %d sessions. That looks like a reading problem, not a real change. A person should check Neon.' % (M['n'], M['y'], b, len(M['s'])))

    # 5. loader snippet + tests
    newdata = os.path.join(work, 'calendar-data.json')
    json.dump(new, open(newdata, 'w', encoding='ascii'), separators=(',', ':'), sort_keys=True)
    snip = [f for f in os.listdir(out) if f.endswith('wordpress-snippet.html')][0]
    loader = os.path.join(work, 'loader-snippet.html')
    code, txt = run(PY + ['tools/make_loader.py', os.path.join(out, snip), CFG['data_url'], loader])
    if code: stop('Loader snippet check failed: ' + txt.splitlines()[-1])
    code, txt = run(PY + ['tests/test_live.py', loader, newdata, CFG['axe_path']])
    say(''); say('TESTS'); say(txt)
    if code: stop('A test failed (see TESTS above).')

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
    shutil.copy(loader, os.path.join(HERE, 'wordpress/loader-snippet.html'))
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
    out = ['  Months no longer shown: ' + ', '.join('%s %d' % (M['n'], M['y']) for M in old['M'] if (M['y'], M['m']) not in both) if any((M['y'], M['m']) not in both for M in old['M']) else '',
           '  Months added: ' + ', '.join('%s %d' % (M['n'], M['y']) for M in new['M'] if (M['y'], M['m']) not in both) if any((M['y'], M['m']) not in both for M in new['M']) else '']
    out = [x for x in out if x]
    a = dict((k, v) for k, v in a.items() if k[:2] in both); b = dict((k, v) for k, v in b.items() if k[:2] in both)
    for k in sorted(set(a) | set(b)):
        if k not in a: out.append('  NEW      ' + b[k])
        elif k not in b: out.append('  REMOVED  ' + a[k])
        elif a[k] != b[k]: out.append('  CHANGED  ' + a[k] + '\n        now ' + b[k])
    return '\n'.join(out) or '  (only months rolled over)'

if __name__ == '__main__':
    main()
